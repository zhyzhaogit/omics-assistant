from __future__ import annotations

import os
import sqlite3
from typing import TYPE_CHECKING

import pytest
from fastapi import HTTPException

from services.executor.app.stop_proofs import StopProofStore

if TYPE_CHECKING:
    from pathlib import Path


def _root(tmp_path: Path) -> Path:
    return tmp_path / "executor-state"


def test_old_incarnation_pending_stays_unconfirmed_and_denies_replay(tmp_path: Path) -> None:
    root = _root(tmp_path)
    first = StopProofStore(root)
    first.admit("run-1", "local")
    first.close()

    second = StopProofStore(root)
    try:
        assert second.targets("run-1") == {
            "local": {
                "incarnation": first.incarnation,
                "cancel_requested": False,
                "terminated": False,
                "namespace_reset": False,
                "quiescent": False,
            }
        }
        with pytest.raises(HTTPException) as exc_info:
            second.check_admission("run-1")
        assert exc_info.value.status_code == 409
        assert "previous executor incarnation" in str(exc_info.value.detail).lower()
    finally:
        second.close()


def test_cancel_and_shutdown_proofs_survive_a_new_store(tmp_path: Path) -> None:
    root = _root(tmp_path)
    first = StopProofStore(root)
    first.admit("cancelled", "local")
    first.request_cancel("cancelled")
    first.confirm("cancelled", "local")
    first.admit("shutdown", "session:alpha")
    first.confirm_shutdown()
    first.close()

    second = StopProofStore(root)
    try:
        cancelled = second.targets("cancelled")["local"]
        assert cancelled["cancel_requested"] is True
        assert cancelled["terminated"] is True
        assert cancelled["quiescent"] is True
        shutdown = second.targets("shutdown")["session:alpha"]
        assert shutdown["cancel_requested"] is True
        assert shutdown["terminated"] is True
        assert shutdown["quiescent"] is True
        for run_id in ("cancelled", "shutdown"):
            with pytest.raises(HTTPException) as exc_info:
                second.check_admission(run_id)
            assert exc_info.value.status_code == 409
    finally:
        second.close()


def test_unknown_cancel_and_confirm_do_not_create_rows(tmp_path: Path) -> None:
    store = StopProofStore(_root(tmp_path))
    try:
        store.request_cancel("unknown")
        store.confirm("unknown", "local")
        assert store.targets("unknown") == {}
    finally:
        store.close()


def test_multi_target_receipts_remain_independent(tmp_path: Path) -> None:
    store = StopProofStore(_root(tmp_path))
    try:
        store.admit("run-1", "local")
        store.admit("run-1", "session:alpha")
        store.admit("run-1", "remote:http://runner.test")
        store.confirm("run-1", "session:alpha", namespace_reset=True)
        store.finish_local("run-1")

        targets = store.targets("run-1")
        assert targets["local"] == {
            "incarnation": store.incarnation,
            "cancel_requested": False,
            "terminated": False,
            "namespace_reset": False,
            "quiescent": True,
        }
        assert targets["session:alpha"] == {
            "incarnation": store.incarnation,
            "cancel_requested": True,
            "terminated": True,
            "namespace_reset": True,
            "quiescent": True,
        }
        assert targets["remote:http://runner.test"] == {
            "incarnation": store.incarnation,
            "cancel_requested": False,
            "terminated": False,
            "namespace_reset": False,
            "quiescent": False,
        }
    finally:
        store.close()


def test_interrupted_sqlite_transaction_rolls_back_to_pending(tmp_path: Path) -> None:
    store = StopProofStore(_root(tmp_path))
    try:
        store.admit("run-1", "local")
        connection = sqlite3.connect(store.database_path)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE stop_proofs SET terminated = 1, quiescent = 1 WHERE run_id = ?",
            ("run-1",),
        )
        connection.close()

        proof = store.targets("run-1")["local"]
        assert proof["terminated"] is False
        assert proof["quiescent"] is False
    finally:
        store.close()


def test_conflicting_owner_is_rejected_and_close_releases_lock(tmp_path: Path) -> None:
    root = _root(tmp_path)
    first = StopProofStore(root)
    try:
        with pytest.raises(RuntimeError, match="already owned"):
            StopProofStore(root)
    finally:
        first.close()

    replacement = StopProofStore(root)
    replacement.close()


@pytest.mark.parametrize("mode", [0o755, 0o710, 0o707, 0o500])
def test_existing_state_directory_with_broad_permissions_is_rejected(tmp_path: Path, mode: int) -> None:
    root = _root(tmp_path)
    root.mkdir(mode=mode)
    root.chmod(mode)

    with pytest.raises(PermissionError, match="permissions"):
        StopProofStore(root)


def test_symlink_state_root_is_rejected(tmp_path: Path) -> None:
    actual = tmp_path / "actual"
    actual.mkdir(mode=0o700)
    root = _root(tmp_path)
    root.symlink_to(actual, target_is_directory=True)

    with pytest.raises(ValueError, match="symlink"):
        StopProofStore(root)


def test_state_files_are_private_and_none_run_ids_are_noops(tmp_path: Path) -> None:
    root = _root(tmp_path)
    store = StopProofStore(root)
    try:
        store.check_admission(None)
        store.admit(None, "local")
        store.request_cancel(None)
        store.confirm(None, "local")
        store.finish_local(None)
        assert store.targets(None) == {}
        assert os.stat(root).st_mode & 0o777 == 0o700
        assert os.stat(store.database_path).st_mode & 0o777 == 0o600
        assert os.stat(root / ".owner.lock").st_mode & 0o777 == 0o600
    finally:
        store.close()


def test_shutdown_confirms_only_owned_non_remote_rows(tmp_path: Path) -> None:
    root = _root(tmp_path)
    first = StopProofStore(root)
    first.admit("old", "local")
    first.close()

    second = StopProofStore(root)
    try:
        second.admit("current", "local")
        second.admit("current", "session:alpha")
        second.admit("current", "remote:http://runner.test")
        second.confirm_shutdown()

        assert second.targets("old")["local"]["terminated"] is False
        current = second.targets("current")
        assert current["local"]["terminated"] is True
        assert current["session:alpha"]["terminated"] is True
        assert current["remote:http://runner.test"]["terminated"] is False
    finally:
        second.close()


def test_shared_worker_quiescence_needs_explicit_per_run_cancellation(
    tmp_path: Path,
) -> None:
    store = StopProofStore(_root(tmp_path))
    target = "session:worker-nonce"
    try:
        store.admit("run-1", target)
        store.admit("run-2", target)
        assert store.quiesce_target(target) == 2

        for run_id in ("run-1", "run-2"):
            proof = store.targets(run_id)[target]
            assert proof["quiescent"] is True
            assert proof["cancel_requested"] is False
            assert proof["terminated"] is False

        store.request_cancel("run-1")
        assert store.confirm_quiescent("run-1") == 1
        assert store.targets("run-1")[target]["terminated"] is True
        assert store.targets("run-2")[target]["terminated"] is False
    finally:
        store.close()


def test_run_accumulates_distinct_worker_tokens_monotonically(tmp_path: Path) -> None:
    store = StopProofStore(_root(tmp_path))
    try:
        store.admit("run-1", "session:first-worker")
        store.quiesce_target("session:first-worker")
        store.admit("run-1", "session:replacement-worker")

        targets = store.targets("run-1")
        assert set(targets) == {"session:first-worker", "session:replacement-worker"}
        assert targets["session:first-worker"]["quiescent"] is True
        assert targets["session:replacement-worker"]["quiescent"] is False

        store.request_cancel("run-1")
        assert store.confirm_quiescent("run-1") == 1
        targets = store.targets("run-1")
        assert targets["session:first-worker"]["terminated"] is True
        assert targets["session:replacement-worker"]["terminated"] is False
    finally:
        store.close()


def test_remote_rows_are_not_inferred_from_quiescence_or_shutdown(tmp_path: Path) -> None:
    store = StopProofStore(_root(tmp_path))
    remote = "remote:http://runner.test"
    try:
        store.admit("run-1", remote)
        assert store.quiesce_target(remote) == 0
        store.request_cancel("run-1")
        assert store.confirm_quiescent("run-1") == 0
        store.confirm_shutdown()

        proof = store.targets("run-1")[remote]
        assert proof["cancel_requested"] is True
        assert proof["quiescent"] is False
        assert proof["terminated"] is False
    finally:
        store.close()
