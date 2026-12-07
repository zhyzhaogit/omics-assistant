"""Process wrapper that keeps an opt-in provider tied to its Executor parent."""

from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import sys


def _set_parent_death_signal(signum: int = signal.SIGTERM) -> None:
    """Ask Linux to kill this process if the Executor worker disappears."""

    if sys.platform != "linux":
        return
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        libc.prctl.restype = ctypes.c_int
        if libc.prctl(1, signum, 0, 0, 0) != 0:
            return
    except (AttributeError, OSError):
        return


def _write_pgid_file(pgid_file: str, pgid: int) -> None:
    tmp_path = f"{pgid_file}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as handle:
            handle.write(f"{pgid}\n")
        os.replace(tmp_path, pgid_file)
    except OSError:
        pass


def main() -> int:
    args = sys.argv[1:]
    pgid_file: str | None = None
    if len(args) >= 2 and args[0] == "--pgid-file":
        pgid_file = args[1]
        args = args[2:]
    if not args or any("\0" in arg for arg in args):
        return 2
    child: subprocess.Popen[bytes] | None = None
    parent_dead = False

    def terminate_child(_signum: int, _frame: object) -> None:
        nonlocal parent_dead
        if child is None or child.poll() is not None:
            parent_dead = True
            return
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    signal.signal(signal.SIGTERM, terminate_child)
    signal.signal(signal.SIGINT, terminate_child)
    _set_parent_death_signal()
    if parent_dead:
        return 143
    try:
        child = subprocess.Popen(
            args,
            stdin=sys.stdin.buffer,
            stdout=sys.stdout.buffer,
            stderr=sys.stderr.buffer,
            start_new_session=True,
        )
    except OSError:
        return 127
    if pgid_file is not None:
        _write_pgid_file(pgid_file, child.pid)
    if parent_dead:
        terminate_child(signal.SIGTERM, None)
        child.wait()
        return 143
    try:
        return child.wait()
    finally:
        if child.poll() is None:
            terminate_child(signal.SIGTERM, None)
            child.wait()


if __name__ == "__main__":
    raise SystemExit(main())
