"""Pure-stdlib asyncio HTTP/HTTPS (CONNECT) allowlist egress proxy with post-DNS SSRF blocking.

Bridges an internal Docker network (``executor-net``) to an egress network while:
1. Allowing only explicitly allowlisted hostnames and ports (default 443, 80).
2. Resolving DNS before connecting and rejecting any target that resolves to
   private, loopback, link-local (including cloud metadata 169.254.169.254),
   CGNAT, multicast, reserved, unspecified, IPv6 ULA, or IPv4-mapped private IPs.
3. Connecting directly to the validated resolved IP address (preventing DNS rebinding).
4. Exposing ``GET /health`` (origin-form) for container healthchecks.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import socket
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Iterable

_logger = logging.getLogger("omics.egress_proxy")

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 3128
DEFAULT_ALLOWLIST_PATH = "/etc/omics-egress/allowlist.conf"
DEFAULT_ALLOWED_PORTS: frozenset[int] = frozenset({443, 80})
MAX_HEADER_BYTES = 16 * 1024
HEADER_READ_TIMEOUT_SECONDS = 15.0
CONNECT_TIMEOUT_SECONDS = 15.0
RELAY_BUFFER_BYTES = 65_536
DEFAULT_MAX_CONNECTIONS = 128

_IPV4_THIS_NETWORK = ipaddress.IPv4Network("0.0.0.0/8")

_HOP_BY_HOP_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)


def parse_allowlist_lines(lines: Iterable[str]) -> tuple[frozenset[str], tuple[str, ...]]:
    """Parse allowlist entries into exact hosts and leading-dot domain suffixes."""
    exact: set[str] = set()
    suffixes: set[str] = set()
    for raw in lines:
        cleaned = raw.split("#", 1)[0].strip().lower().rstrip(".")
        if not cleaned:
            continue
        if cleaned.startswith("*."):
            suffix = cleaned[1:]
            if len(suffix) > 1:
                suffixes.add(suffix)
        elif cleaned.startswith("."):
            if len(cleaned) > 1:
                suffixes.add(cleaned)
        else:
            exact.add(cleaned)
    return frozenset(exact), tuple(sorted(suffixes))


def load_allowlist(
    path: str | Path | None = None,
    *,
    extra_domains: Iterable[str] = (),
) -> tuple[frozenset[str], tuple[str, ...]]:
    """Load allowlist from file (if present) and optional extra domain entries."""
    lines: list[str] = []
    if path is not None:
        config_path = Path(path)
        if config_path.is_file():
            lines.extend(config_path.read_text(encoding="utf-8").splitlines())
    lines.extend(extra_domains)
    return parse_allowlist_lines(lines)


def _is_ip_literal(host: str) -> bool:
    candidate = host.strip("[]")
    try:
        ipaddress.ip_address(candidate)
        return True
    except ValueError:
        return False


def is_host_allowed(
    host: str,
    allowlist: tuple[frozenset[str], tuple[str, ...]],
) -> bool:
    """Return True iff normalized hostname matches the configured allowlist (never raw IPs)."""
    if not host or any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in host):
        return False
    normalized = host.lower().rstrip(".")
    if (
        not normalized
        or normalized.startswith(".")
        or ".." in normalized
        or "/" in normalized
        or "\\" in normalized
        or "@" in normalized
        or "%" in normalized
    ):
        return False
    if _is_ip_literal(normalized):
        return False
    exact, suffixes = allowlist
    if normalized in exact:
        return True
    return any(normalized.endswith(suffix) and len(normalized) > len(suffix) for suffix in suffixes)


def parse_allowed_cidrs(
    raw: str | Iterable[str] | None,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    """Parse opt-in allowed CIDR ranges (e.g. TUN fake-ip 198.18.0.0/15)."""
    if raw is None:
        return ()
    tokens = raw.split(",") if isinstance(raw, str) else raw
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for item in tokens:
        cleaned = str(item).strip()
        if not cleaned:
            continue
        networks.append(ipaddress.ip_network(cleaned, strict=False))
    return tuple(networks)


def is_ip_blocked(
    ip_str: str,
    *,
    allowed_cidrs: Iterable[ipaddress.IPv4Network | ipaddress.IPv6Network] = (),
) -> bool:
    """Return True if an IP address is private, loopback, link-local, metadata, or non-global.

    Loopback (127.0.0.0/8, ::1), link-local / cloud metadata (169.254.0.0/16, fe80::/10),
    unspecified / this-network (0.0.0.0/8, ::), multicast, and IETF reserved addresses
    (including broadcast 255.255.255.255, NAT64 64:ff9b::/96, and IPv4-compatible ::/96)
    remain unconditionally blocked even when ``allowed_cidrs`` is configured.
    """
    try:
        addr = ipaddress.ip_address(ip_str.strip("[]"))
    except ValueError:
        return True
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        elif addr.sixtofour is not None and is_ip_blocked(str(addr.sixtofour)):
            return True
        elif addr.teredo is not None:
            server, client = addr.teredo
            if is_ip_blocked(str(server)) or is_ip_blocked(str(client)):
                return True
    if (
        addr.is_loopback
        or addr.is_link_local
        or addr.is_unspecified
        or addr.is_multicast
        or addr.is_reserved
        or (isinstance(addr, ipaddress.IPv4Address) and addr in _IPV4_THIS_NETWORK)
    ):
        return True
    if allowed_cidrs and any(addr.version == net.version and addr in net for net in allowed_cidrs):
        return False
    if addr.is_private or not addr.is_global:
        return True
    return False


async def resolve_and_validate_targets(
    host: str,
    port: int,
    *,
    resolver=None,
    allowed_cidrs: Iterable[ipaddress.IPv4Network | ipaddress.IPv6Network] = (),
) -> list[tuple[str, int]]:
    """Resolve host via DNS and reject if ANY resolved IP is blocked.

    Returns all validated ``(ip, family)`` pairs (IPv4 preferred first for
    dual-stack Docker bridges without IPv6 routing) so callers connect directly
    to validated IPs without a second DNS lookup (mitigating DNS rebinding).
    """
    loop = asyncio.get_running_loop()
    if resolver is not None:
        infos = await resolver(host, port)
    else:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not infos:
        raise LookupError(f"DNS lookup returned no addresses for {host!r}")
    cidrs = tuple(allowed_cidrs)
    validated: list[tuple[str, int]] = []
    seen: set[str] = set()
    for family, _socktype, _proto, _canonname, sockaddr in infos:
        ip_str = str(sockaddr[0])
        # Strip IPv6 scope id (e.g. fe80::1%eth0) before parsing.
        clean_ip = ip_str.split("%", 1)[0]
        blocked = is_ip_blocked(clean_ip, allowed_cidrs=cidrs) if cidrs else is_ip_blocked(clean_ip)
        if blocked:
            raise PermissionError(f"Target {host!r} resolved to blocked IP {clean_ip}")
        if clean_ip not in seen:
            seen.add(clean_ip)
            validated.append((clean_ip, int(family)))
    # Prefer IPv4 addresses ahead of IPv6 when both are validated (avoids ENETUNREACH on IPv4-only bridges).
    validated.sort(key=lambda item: 0 if item[1] == socket.AF_INET else 1)
    return validated


async def resolve_and_validate_target(
    host: str,
    port: int,
    *,
    resolver=None,
    allowed_cidrs: Iterable[ipaddress.IPv4Network | ipaddress.IPv6Network] = (),
) -> tuple[str, int]:
    """Resolve host via DNS, reject if ANY IP is blocked, and return the primary validated ``(ip, family)``."""
    targets = await resolve_and_validate_targets(host, port, resolver=resolver, allowed_cidrs=allowed_cidrs)
    return targets[0]


async def _open_validated_connection(
    targets: list[tuple[str, int]],
    port: int,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    last_exc: Exception | None = None
    for validated_ip, _family in targets:
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(validated_ip, port),
                timeout=CONNECT_TIMEOUT_SECONDS,
            )
        except (OSError, TimeoutError) as exc:
            last_exc = exc
    raise last_exc or OSError("Upstream connection failed")


def _parse_connect_authority(target: str) -> tuple[str, int] | None:
    if not target or "/" in target or "@" in target or any(ch.isspace() for ch in target):
        return None
    if target.startswith("["):
        end = target.find("]")
        if end == -1 or end + 1 >= len(target) or target[end + 1] != ":":
            return None
        host = target[1:end]
        raw_port = target[end + 2 :]
    else:
        if ":" not in target:
            return None
        host, raw_port = target.rsplit(":", 1)
    if not host or not raw_port.isdigit():
        return None
    port = int(raw_port)
    if port < 1 or port > 65535:
        return None
    return host, port


async def _send_http_error(writer: asyncio.StreamWriter, status: int, reason: str, message: str) -> None:
    body = f"{message}\n".encode()
    header = (
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii")
    try:
        writer.write(header + body)
        await writer.drain()
    except OSError:
        pass


async def _relay_stream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while True:
            chunk = await reader.read(RELAY_BUFFER_BYTES)
            if not chunk:
                break
            writer.write(chunk)
            await writer.drain()
    except (OSError, asyncio.CancelledError):
        pass
    finally:
        try:
            if writer.can_write_eof():
                writer.write_eof()
        except OSError:
            pass


class EgressProxyServer:
    """Allowlisting HTTP/CONNECT egress proxy backed purely by Python stdlib asyncio."""

    def __init__(
        self,
        *,
        allowlist: tuple[frozenset[str], tuple[str, ...]],
        allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
        allowed_cidrs: Iterable[ipaddress.IPv4Network | ipaddress.IPv6Network] = (),
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        max_connections: int = DEFAULT_MAX_CONNECTIONS,
        resolver=None,
    ) -> None:
        self.allowlist = allowlist
        self.allowed_ports = frozenset(allowed_ports)
        self.allowed_cidrs = tuple(allowed_cidrs)
        self.host = host
        self.port = int(port)
        self._semaphore = asyncio.Semaphore(max(1, int(max_connections)))
        self._resolver = resolver
        self._server: asyncio.AbstractServer | None = None

    @property
    def bound_port(self) -> int:
        if self._server is None or not self._server.sockets:
            return self.port
        return int(self._server.sockets[0].getsockname()[1])

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle_client, self.host, self.port)
        _logger.info("Egress proxy listening on %s:%d", self.host, self.bound_port)

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def serve_forever(self) -> None:
        if self._server is None:
            await self.start()
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            async with self._semaphore:
                await self._dispatch_request(reader, writer)
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except OSError:
                pass

    async def _read_header_block(self, reader: asyncio.StreamReader) -> bytes | None:
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = await asyncio.wait_for(reader.read(4096), timeout=HEADER_READ_TIMEOUT_SECONDS)
            if not chunk:
                return None
            buf.extend(chunk)
            if len(buf) > MAX_HEADER_BYTES:
                raise ValueError("Request headers exceed limit")
        return bytes(buf)

    async def _dispatch_request(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw = await self._read_header_block(reader)
        except TimeoutError:
            await _send_http_error(writer, 408, "Request Timeout", "Header read timed out")
            return
        except ValueError:
            await _send_http_error(writer, 431, "Request Header Fields Too Large", "Headers too large")
            return
        except OSError:
            return
        if not raw:
            return

        header_bytes, _, leftover = raw.partition(b"\r\n\r\n")
        try:
            header_text = header_bytes.decode("latin-1")
        except UnicodeDecodeError:
            await _send_http_error(writer, 400, "Bad Request", "Invalid header encoding")
            return

        lines = header_text.split("\r\n")
        if any("\r" in line or "\n" in line for line in lines):
            await _send_http_error(writer, 400, "Bad Request", "Malformed header line terminator")
            return
        parts = lines[0].split(" ")
        if len(parts) != 3:
            await _send_http_error(writer, 400, "Bad Request", "Malformed request line")
            return
        method, target, version = parts[0].upper(), parts[1], parts[2]
        if version not in {"HTTP/1.0", "HTTP/1.1"}:
            await _send_http_error(writer, 505, "HTTP Version Not Supported", "Unsupported HTTP version")
            return

        if method == "GET" and target == "/health":
            body = b'{"status":"ok"}'
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {len(body)}\r\n".encode("ascii")
                + b"Connection: close\r\n\r\n"
                + body
            )
            await writer.drain()
            return

        if method == "CONNECT":
            await self._handle_connect(target, reader, writer, leftover)
            return

        if method in {"GET", "HEAD"}:
            await self._handle_http_forward(method, target, version, lines[1:], writer)
            return

        await _send_http_error(writer, 405, "Method Not Allowed", f"Method {method} is not allowed")

    async def _handle_connect(
        self,
        target: str,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        leftover: bytes,
    ) -> None:
        parsed = _parse_connect_authority(target)
        if parsed is None:
            await _send_http_error(writer, 400, "Bad Request", "Invalid CONNECT authority")
            return
        host, port = parsed
        if port not in self.allowed_ports:
            await _send_http_error(writer, 403, "Forbidden", f"Port {port} is not allowed")
            return
        if not is_host_allowed(host, self.allowlist):
            await _send_http_error(writer, 403, "Forbidden", f"Host {host!r} is not on the egress allowlist")
            return
        try:
            validated_targets = await resolve_and_validate_targets(
                host,
                port,
                resolver=self._resolver,
                allowed_cidrs=self.allowed_cidrs,
            )
        except PermissionError as exc:
            await _send_http_error(writer, 403, "Forbidden", str(exc))
            return
        except (OSError, LookupError) as exc:
            await _send_http_error(writer, 502, "Bad Gateway", f"DNS resolution failed: {exc}")
            return

        try:
            upstream_reader, upstream_writer = await _open_validated_connection(validated_targets, port)
        except (OSError, TimeoutError):
            await _send_http_error(writer, 502, "Bad Gateway", "Upstream connection failed")
            return

        try:
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
            if leftover:
                upstream_writer.write(leftover)
                await upstream_writer.drain()
            await asyncio.gather(
                _relay_stream(reader, upstream_writer),
                _relay_stream(upstream_reader, writer),
            )
        finally:
            try:
                upstream_writer.close()
                await upstream_writer.wait_closed()
            except OSError:
                pass

    async def _handle_http_forward(
        self,
        method: str,
        target: str,
        version: str,
        header_lines: list[str],
        writer: asyncio.StreamWriter,
    ) -> None:
        parsed = urlsplit(target)
        if parsed.scheme.lower() != "http" or not parsed.hostname:
            await _send_http_error(writer, 400, "Bad Request", "Proxy target must be an http:// URL")
            return
        host = parsed.hostname
        port = parsed.port or 80
        if port not in self.allowed_ports:
            await _send_http_error(writer, 403, "Forbidden", f"Port {port} is not allowed")
            return
        if not is_host_allowed(host, self.allowlist):
            await _send_http_error(writer, 403, "Forbidden", f"Host {host!r} is not on the egress allowlist")
            return
        try:
            validated_targets = await resolve_and_validate_targets(
                host,
                port,
                resolver=self._resolver,
                allowed_cidrs=self.allowed_cidrs,
            )
        except PermissionError as exc:
            await _send_http_error(writer, 403, "Forbidden", str(exc))
            return
        except (OSError, LookupError) as exc:
            await _send_http_error(writer, 502, "Bad Gateway", f"DNS resolution failed: {exc}")
            return

        origin_path = parsed.path or "/"
        if parsed.query:
            origin_path = f"{origin_path}?{parsed.query}"
        if any(ch in origin_path for ch in ("\r", "\n", " ", "\t")):
            await _send_http_error(writer, 400, "Bad Request", "Malformed target path")
            return
        forwarded_headers: list[str] = []
        for line in header_lines:
            if ":" not in line:
                continue
            name, value = line.split(":", 1)
            lower = name.strip().lower()
            if lower in _HOP_BY_HOP_HEADERS or lower in {"host", "content-length"}:
                continue
            forwarded_headers.append(f"{name.strip()}: {value.strip()}")
        host_hdr = host if port == 80 else f"{host}:{port}"
        forwarded_headers.insert(0, f"Host: {host_hdr}")
        forwarded_headers.append("Connection: close")
        outbound = f"{method} {origin_path} {version}\r\n" + "\r\n".join(forwarded_headers) + "\r\n\r\n"

        try:
            upstream_reader, upstream_writer = await _open_validated_connection(validated_targets, port)
        except (OSError, TimeoutError):
            await _send_http_error(writer, 502, "Bad Gateway", "Upstream connection failed")
            return

        try:
            upstream_writer.write(outbound.encode("latin-1"))
            await upstream_writer.drain()
            await _relay_stream(upstream_reader, writer)
        finally:
            try:
                upstream_writer.close()
                await upstream_writer.wait_closed()
            except OSError:
                pass


def _allowed_ports_from_env() -> frozenset[int]:
    raw = os.environ.get("BIOMNI_EGRESS_ALLOWED_PORTS", "").strip()
    if not raw:
        return DEFAULT_ALLOWED_PORTS
    ports: set[int] = set()
    for token in raw.split(","):
        token = token.strip()
        if token.isdigit():
            value = int(token)
            if 1 <= value <= 65535:
                ports.add(value)
    return frozenset(ports) or DEFAULT_ALLOWED_PORTS


def _allowed_cidrs_from_env() -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    raw = os.environ.get("BIOMNI_EGRESS_ALLOWED_CIDRS", "").strip()
    if not raw:
        return ()
    return parse_allowed_cidrs(raw)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    host = os.environ.get("BIOMNI_EGRESS_PROXY_HOST", DEFAULT_HOST).strip() or DEFAULT_HOST
    port = int(os.environ.get("BIOMNI_EGRESS_PROXY_PORT", str(DEFAULT_PORT)))
    allowlist_path = os.environ.get("BIOMNI_EGRESS_ALLOWLIST_PATH", DEFAULT_ALLOWLIST_PATH)
    extra_raw = os.environ.get("BIOMNI_EGRESS_EXTRA_DOMAINS", "")
    extra = [item.strip() for item in extra_raw.split(",") if item.strip()]
    allowlist = load_allowlist(allowlist_path, extra_domains=extra)
    max_conns = int(os.environ.get("BIOMNI_EGRESS_MAX_CONNECTIONS", str(DEFAULT_MAX_CONNECTIONS)))
    server = EgressProxyServer(
        allowlist=allowlist,
        allowed_ports=_allowed_ports_from_env(),
        allowed_cidrs=_allowed_cidrs_from_env(),
        host=host,
        port=port,
        max_connections=max_conns,
    )
    try:
        asyncio.run(server.serve_forever())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
