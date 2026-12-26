"""Tests for Track 1: pure-stdlib allowlist egress proxy and SSRF protection."""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path

import pytest

from services.egress_proxy.app import (
    EgressProxyServer,
    _allowed_cidrs_from_env,
    is_host_allowed,
    is_ip_blocked,
    load_allowlist,
    parse_allowed_cidrs,
    parse_allowlist_lines,
    resolve_and_validate_target,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_allowlist_parsing_and_host_matching():
    allowlist = load_allowlist(REPO_ROOT / "deploy/egress-allowlist.conf")
    assert is_host_allowed("pypi.org", allowlist) is True
    assert is_host_allowed("PYPI.ORG.", allowlist) is True
    assert is_host_allowed("files.pythonhosted.org", allowlist) is True
    assert is_host_allowed("cdn.pythonhosted.org", allowlist) is True
    assert is_host_allowed("packagemanager.posit.co", allowlist) is True
    assert is_host_allowed("cloud.r-project.org", allowlist) is True
    assert is_host_allowed("bioconductor.org", allowlist) is True
    assert is_host_allowed("packages.bioconductor.org", allowlist) is True

    # Reject non-allowlisted hosts, suffix-trick domains, and raw IP literals
    for denied in (
        "evil.example.com",
        "notpypi.org",
        "pypi.org.evil.com",
        "pypi.org@evil.com",
        "pythonhosted.org",  # suffix ".pythonhosted.org" requires a subdomain label
        "..pythonhosted.org",
        ".pypi.org",
        "pypi.org%2f",
        "pypi.org\r\n",
        "169.254.169.254",
        "127.0.0.1",
        "8.8.8.8",
        "[::1]",
        "::ffff:169.254.169.254",
        "",
    ):
        assert is_host_allowed(denied, allowlist) is False, f"Should deny {denied!r}"


def test_ip_ssrf_blocklist_covers_private_loopback_metadata_ula_and_v4_mapped():
    blocked_ips = (
        "127.0.0.1",
        "127.255.255.254",
        "10.0.0.1",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.1.1",
        "169.254.169.254",  # AWS/GCP/Azure IMDS
        "169.254.170.2",  # ECS metadata
        "100.64.0.1",  # CGNAT
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fc00::1",  # IPv6 ULA
        "fd12:3456:789a::1",
        "fe80::1",  # IPv6 link-local
        "::ffff:169.254.169.254",  # IPv4-mapped metadata
        "::ffff:127.0.0.1",  # IPv4-mapped loopback
        "::ffff:10.0.0.5",  # IPv4-mapped RFC1918
        "not-an-ip",
    )
    for ip in blocked_ips:
        assert is_ip_blocked(ip) is True, f"Expected {ip!r} to be blocked"

    allowed_ips = (
        "151.101.0.223",
        "93.184.216.34",
        "1.1.1.1",
        "2606:2800:220:1:248:1893:25c8:1946",
    )
    for ip in allowed_ips:
        assert is_ip_blocked(ip) is False, f"Expected {ip!r} to be allowed"


def test_resolve_and_validate_target_blocks_dns_rebinding_and_dual_homed_private_ips():
    async def _run():
        async def evil_metadata_resolver(_host, port):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]

        with pytest.raises(PermissionError, match="blocked IP"):
            await resolve_and_validate_target("pypi.org", 443, resolver=evil_metadata_resolver)

        async def dual_homed_resolver(_host, port):
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("151.101.0.223", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.2", port)),
            ]

        with pytest.raises(PermissionError, match="blocked IP"):
            await resolve_and_validate_target("pypi.org", 443, resolver=dual_homed_resolver)

        async def public_resolver(_host, port):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("151.101.0.223", port))]

        ip, family = await resolve_and_validate_target("pypi.org", 443, resolver=public_resolver)
        assert ip == "151.101.0.223"
        assert family == socket.AF_INET

    asyncio.run(_run())


def test_egress_proxy_live_server_enforces_allowlist_ports_ssrf_and_health():
    async def _send_raw(port: int, payload: bytes) -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(payload)
            await writer.drain()
            return await asyncio.wait_for(reader.read(4096), timeout=5.0)
        finally:
            writer.close()
            await writer.wait_closed()

    async def _run():
        resolved_map = {
            "pypi.org": "169.254.169.254",  # Simulate DNS rebinding to metadata IP
            "cran.r-project.org": "10.0.0.15",  # Simulate DNS rebinding to RFC1918
            "files.pythonhosted.org": "::ffff:127.0.0.1",  # Simulate IPv4-mapped loopback
        }

        async def fake_resolver(host: str, port: int):
            ip = resolved_map[host]
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            return [(family, socket.SOCK_STREAM, 6, "", (ip, port))]

        allowlist = parse_allowlist_lines(["pypi.org", "cran.r-project.org", "files.pythonhosted.org"])
        proxy = EgressProxyServer(
            allowlist=allowlist,
            host="127.0.0.1",
            port=0,
            resolver=fake_resolver,
        )
        await proxy.start()
        try:
            port = proxy.bound_port

            # Healthcheck works directly
            health = await _send_raw(port, b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            assert b"200 OK" in health
            assert b'{"status":"ok"}' in health

            # Non-allowlisted host blocked
            denied_host = await _send_raw(
                port, b"CONNECT evil.example.com:443 HTTP/1.1\r\nHost: evil.example.com\r\n\r\n"
            )
            assert denied_host.startswith(b"HTTP/1.1 403 Forbidden")

            # Raw metadata IP literal blocked
            raw_imds = await _send_raw(port, b"CONNECT 169.254.169.254:80 HTTP/1.1\r\nHost: 169.254.169.254\r\n\r\n")
            assert raw_imds.startswith(b"HTTP/1.1 403 Forbidden")

            # Non-allowed port blocked even for allowlisted domain
            bad_port = await _send_raw(port, b"CONNECT pypi.org:22 HTTP/1.1\r\nHost: pypi.org:22\r\n\r\n")
            assert bad_port.startswith(b"HTTP/1.1 403 Forbidden")

            # Post-DNS metadata / RFC1918 / IPv4-mapped loopback blocked
            for host in ("pypi.org", "cran.r-project.org", "files.pythonhosted.org"):
                resp = await _send_raw(port, f"CONNECT {host}:443 HTTP/1.1\r\nHost: {host}:443\r\n\r\n".encode())
                assert resp.startswith(b"HTTP/1.1 403 Forbidden"), f"Expected 403 for {host}, got {resp!r}"

            # Plain HTTP GET to rebinding host blocked
            get_ssrf = await _send_raw(
                port, b"GET http://pypi.org/latest/meta-data/ HTTP/1.1\r\nHost: pypi.org\r\n\r\n"
            )
            assert get_ssrf.startswith(b"HTTP/1.1 403 Forbidden")

            # Non-read-only HTTP methods rejected
            post_req = await _send_raw(port, b"POST http://pypi.org/exfil HTTP/1.1\r\nHost: pypi.org\r\n\r\n")
            assert post_req.startswith(b"HTTP/1.1 405 Method Not Allowed")
        finally:
            await proxy.close()

    asyncio.run(_run())


def test_egress_proxy_connect_tunnel_and_http_get_relay_end_to_end(monkeypatch):
    """Verify CONNECT tunneling and HTTP GET proxying work cleanly when IP validation passes."""
    from services.egress_proxy import app as proxy_mod

    async def _run():
        # Start a local upstream echo/HTTP server on 127.0.0.1
        async def handle_upstream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            data = await reader.read(4096)
            if data.startswith(b"GET /pkg"):
                body = b"wheel-bytes"
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Length: "
                    + str(len(body)).encode()
                    + b"\r\nConnection: close\r\n\r\n"
                    + body
                )
            else:
                writer.write(b"ECHO:" + data)
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        upstream = await asyncio.start_server(handle_upstream, "127.0.0.1", 0)
        upstream_port = upstream.sockets[0].getsockname()[1]

        async def local_resolver(_host: str, port: int):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

        # Allow 127.0.0.1 ONLY for this offline relay test
        monkeypatch.setattr(proxy_mod, "is_ip_blocked", lambda _ip: False)

        allowlist = parse_allowlist_lines(["pypi.org"])
        proxy = EgressProxyServer(
            allowlist=allowlist,
            allowed_ports=frozenset({upstream_port}),
            host="127.0.0.1",
            port=0,
            resolver=local_resolver,
        )
        await proxy.start()
        try:
            # 1. CONNECT tunnel
            reader, writer = await asyncio.open_connection("127.0.0.1", proxy.bound_port)
            writer.write(f"CONNECT pypi.org:{upstream_port} HTTP/1.1\r\nHost: pypi.org\r\n\r\n".encode())
            await writer.drain()
            handshake = await reader.readuntil(b"\r\n\r\n")
            assert b"200 Connection Established" in handshake
            writer.write(b"hello-tls")
            await writer.drain()
            echoed = await reader.read(1024)
            assert echoed == b"ECHO:hello-tls"
            writer.close()
            await writer.wait_closed()

            # 2. HTTP GET forward enforces canonical Host and strips Content-Length
            seen_requests: list[bytes] = []

            async def handle_inspect_upstream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
                data = await reader.read(4096)
                seen_requests.append(data)
                body = b"wheel-bytes"
                writer.write(
                    b"HTTP/1.1 200 OK\r\nContent-Length: "
                    + str(len(body)).encode()
                    + b"\r\nConnection: close\r\n\r\n"
                    + body
                )
                await writer.drain()
                writer.close()
                await writer.wait_closed()

            upstream2 = await asyncio.start_server(handle_inspect_upstream, "127.0.0.1", 0)
            upstream2_port = upstream2.sockets[0].getsockname()[1]
            proxy2 = EgressProxyServer(
                allowlist=allowlist,
                allowed_ports=frozenset({upstream2_port}),
                host="127.0.0.1",
                port=0,
                resolver=local_resolver,
            )
            await proxy2.start()
            try:
                reader2, writer2 = await asyncio.open_connection("127.0.0.1", proxy2.bound_port)
                writer2.write(
                    (
                        f"GET http://pypi.org:{upstream2_port}/pkg HTTP/1.1\r\n"
                        "Host: evil-vhost.internal\r\n"
                        "Content-Length: 99\r\n"
                        "Proxy-Connection: keep-alive\r\n\r\n"
                    ).encode()
                )
                await writer2.drain()
                resp = await reader2.read(4096)
                assert b"200 OK" in resp
                assert b"wheel-bytes" in resp
                writer2.close()
                await writer2.wait_closed()

                assert len(seen_requests) == 1
                sent = seen_requests[0].decode("latin-1")
                assert f"Host: pypi.org:{upstream2_port}\r\n" in sent
                assert "evil-vhost.internal" not in sent
                assert "Content-Length:" not in sent

                # Bare LF / request splitting is rejected with 400
                reader3, writer3 = await asyncio.open_connection("127.0.0.1", proxy2.bound_port)
                writer3.write(
                    (
                        f"GET http://pypi.org:{upstream2_port}/pkg HTTP/1.1\r\n"
                        "X-Test: ok\nGET /smuggled HTTP/1.1\r\n\r\n"
                    ).encode()
                )
                await writer3.drain()
                bad_resp = await reader3.read(4096)
                assert bad_resp.startswith(b"HTTP/1.1 400 Bad Request")
                writer3.close()
                await writer3.wait_closed()
            finally:
                await proxy2.close()
                upstream2.close()
                await upstream2.wait_closed()
        finally:
            await proxy.close()
            upstream.close()
            await upstream.wait_closed()

    asyncio.run(_run())


def test_resolve_and_validate_targets_prefers_ipv4_when_dual_stack_validated():
    from services.egress_proxy.app import resolve_and_validate_targets

    async def _run():
        async def dual_stack_resolver(_host: str, port: int):
            return [
                (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:2800:220:1:248:1893:25c8:1946", port, 0, 0)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("151.101.0.223", port)),
            ]

        targets = await resolve_and_validate_targets("pypi.org", 443, resolver=dual_stack_resolver)
        assert targets[0] == ("151.101.0.223", int(socket.AF_INET))
        assert targets[1] == ("2606:2800:220:1:248:1893:25c8:1946", int(socket.AF_INET6))

    asyncio.run(_run())


def test_allowed_cidrs_opt_in_tun_fake_ip_and_unconditional_hard_blocks(monkeypatch):
    """Default empty BIOMNI_EGRESS_ALLOWED_CIDRS blocks 198.18.0.0/15; opt-in allows it while hard-blocking SSRF ranges."""
    monkeypatch.delenv("BIOMNI_EGRESS_ALLOWED_CIDRS", raising=False)
    assert _allowed_cidrs_from_env() == ()
    assert is_ip_blocked("198.18.0.196") is True
    assert is_ip_blocked("198.19.255.254") is True

    monkeypatch.setenv("BIOMNI_EGRESS_ALLOWED_CIDRS", "198.18.0.0/15, fc00:1234::/32")
    cidrs = _allowed_cidrs_from_env()
    assert len(cidrs) == 2
    assert is_ip_blocked("198.18.0.196", allowed_cidrs=cidrs) is False
    assert is_ip_blocked("198.19.255.254", allowed_cidrs=cidrs) is False
    assert is_ip_blocked("::ffff:198.18.0.196", allowed_cidrs=cidrs) is False
    assert is_ip_blocked("fc00:1234::5", allowed_cidrs=cidrs) is False
    # Non-configured private ranges remain strictly blocked
    assert is_ip_blocked("10.0.0.1", allowed_cidrs=cidrs) is True
    assert is_ip_blocked("192.168.1.1", allowed_cidrs=cidrs) is True
    assert is_ip_blocked("172.16.0.1", allowed_cidrs=cidrs) is True

    # Misconfigured overly-broad CIDRs MUST STILL unconditionally block loopback, link-local/metadata, unspecified, multicast
    dangerous_cidrs = parse_allowed_cidrs("0.0.0.0/0,::/0,127.0.0.0/8,169.254.0.0/16,fe80::/10")
    for always_blocked in (
        "127.0.0.1",
        "127.255.255.254",
        "::1",
        "::ffff:127.0.0.1",
        "169.254.169.254",
        "169.254.170.2",
        "fe80::1",
        "::ffff:169.254.169.254",
        "0.0.0.0",
        "0.0.0.1",
        "::",
        "::ffff:0.0.0.0",
        "224.0.0.1",
        "ff02::1",
        "255.255.255.255",
        "::127.0.0.1",
        "::169.254.169.254",
        "::ffff:0:169.254.169.254",
        "64:ff9b::169.254.169.254",
        "64:ff9b::127.0.0.1",
    ):
        assert is_ip_blocked(always_blocked, allowed_cidrs=dangerous_cidrs) is True, (
            f"Expected {always_blocked!r} to remain unconditionally blocked"
        )

    with pytest.raises(ValueError):
        parse_allowed_cidrs("not-a-valid-cidr")


def test_egress_proxy_server_respects_allowed_cidrs_without_weakening_allowlist(monkeypatch):
    """End-to-end EgressProxyServer check with TUN fake-ip CIDR opt-in."""

    async def _send_raw(port: int, payload: bytes) -> bytes:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        try:
            writer.write(payload)
            await writer.drain()
            return await asyncio.wait_for(reader.read(4096), timeout=5.0)
        finally:
            writer.close()
            await writer.wait_closed()

    async def _run():
        # Start a local upstream server and redirect _open_validated_connection to it when target is 198.18.0.196
        from services.egress_proxy import app as proxy_mod

        async def handle_upstream(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
            data = await reader.read(4096)
            writer.write(b"TUN:" + data)
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        upstream = await asyncio.start_server(handle_upstream, "127.0.0.1", 0)
        upstream_port = upstream.sockets[0].getsockname()[1]

        async def fake_open(targets, _port):
            assert targets == [("198.18.0.196", int(socket.AF_INET))]
            return await asyncio.open_connection("127.0.0.1", upstream_port)

        monkeypatch.setattr(proxy_mod, "_open_validated_connection", fake_open)

        resolved_map = {
            "pypi.org": "198.18.0.196",
            "cran.r-project.org": "169.254.169.254",
            "files.pythonhosted.org": "10.0.0.5",
        }

        async def fake_resolver(host: str, port: int):
            ip = resolved_map[host]
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

        allowlist = parse_allowlist_lines(["pypi.org", "cran.r-project.org", "files.pythonhosted.org"])

        # 1. Default (empty allowed_cidrs): pypi.org -> 198.18.0.196 is blocked with 403
        default_proxy = EgressProxyServer(allowlist=allowlist, host="127.0.0.1", port=0, resolver=fake_resolver)
        await default_proxy.start()
        try:
            resp = await _send_raw(default_proxy.bound_port, b"CONNECT pypi.org:443 HTTP/1.1\r\nHost: pypi.org\r\n\r\n")
            assert resp.startswith(b"HTTP/1.1 403 Forbidden")
        finally:
            await default_proxy.close()

        # 2. Opt-in allowed_cidrs=198.18.0.0/15 (plus misconfigured metadata CIDR):
        tun_proxy = EgressProxyServer(
            allowlist=allowlist,
            allowed_cidrs=parse_allowed_cidrs("198.18.0.0/15,169.254.0.0/16"),
            host="127.0.0.1",
            port=0,
            resolver=fake_resolver,
        )
        await tun_proxy.start()
        try:
            # Allowlisted domain resolving into 198.18.0.0/15 succeeds
            reader, writer = await asyncio.open_connection("127.0.0.1", tun_proxy.bound_port)
            writer.write(b"CONNECT pypi.org:443 HTTP/1.1\r\nHost: pypi.org\r\n\r\n")
            await writer.drain()
            handshake = await reader.readuntil(b"\r\n\r\n")
            assert b"200 Connection Established" in handshake
            writer.write(b"ping")
            await writer.drain()
            assert await reader.read(64) == b"TUN:ping"
            writer.close()
            await writer.wait_closed()

            # Raw fake-IP literal STILL blocked (hostname allowlist still enforced)
            raw_ip = await _send_raw(
                tun_proxy.bound_port, b"CONNECT 198.18.0.196:443 HTTP/1.1\r\nHost: 198.18.0.196\r\n\r\n"
            )
            assert raw_ip.startswith(b"HTTP/1.1 403 Forbidden")

            # Non-allowlisted domain STILL blocked
            non_allow = await _send_raw(
                tun_proxy.bound_port, b"CONNECT evil.example.com:443 HTTP/1.1\r\nHost: evil.example.com\r\n\r\n"
            )
            assert non_allow.startswith(b"HTTP/1.1 403 Forbidden")

            # Metadata IP STILL unconditionally blocked even though 169.254.0.0/16 was passed in allowed_cidrs
            meta_resp = await _send_raw(
                tun_proxy.bound_port,
                b"CONNECT cran.r-project.org:443 HTTP/1.1\r\nHost: cran.r-project.org\r\n\r\n",
            )
            assert meta_resp.startswith(b"HTTP/1.1 403 Forbidden")

            # Unlisted RFC1918 private IP STILL blocked
            priv_resp = await _send_raw(
                tun_proxy.bound_port,
                b"CONNECT files.pythonhosted.org:443 HTTP/1.1\r\nHost: files.pythonhosted.org\r\n\r\n",
            )
            assert priv_resp.startswith(b"HTTP/1.1 403 Forbidden")
        finally:
            await tun_proxy.close()
            upstream.close()
            await upstream.wait_closed()

    asyncio.run(_run())
