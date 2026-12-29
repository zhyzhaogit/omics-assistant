import json
from pathlib import Path

import pytest

from services.agent_runtime.app import provenance as provenance_module
from services.agent_runtime.app.provenance import RunProvenanceTracker, runtime_environment_identity


def test_default_environment_refreshes_per_run_without_mutating_prior_snapshot(monkeypatch):
    environments = iter(({"marker": "first"}, {"marker": "second"}))
    monkeypatch.setattr(provenance_module, "runtime_environment_identity", lambda: next(environments))
    tracker = RunProvenanceTracker()

    tracker.bind_run("run-1")
    first = tracker.snapshot()
    tracker.bind_run("run-2")
    second = tracker.snapshot()

    assert first["run_id"] == "run-1"
    assert first["environment"] == {"marker": "first"}
    assert second["run_id"] == "run-2"
    assert second["environment"] == {"marker": "second"}
    assert first["environment"] == {"marker": "first"}


def test_environment_inventory_accepts_only_attested_service_identities(monkeypatch, tmp_path):
    inventory = tmp_path / "inventory.json"
    inventory.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "captured_at": "2026-10-19T12:34:56Z",
                "services": {
                    "biomni_runtime": {"image": "runtime:dev", "digest": "runtime:dev"},
                    "executor": {
                        "image": "executor:dev",
                        "digest": "sha256:" + "a" * 64,
                        "identity_kind": "image_id",
                        "python": "3.11.15",
                        "packages_sha256": "b" * 64,
                        "packages": {"pandas": "2.3.3"},
                        "api_key": "must-not-leak",
                    },
                    "executor_r_base": {
                        "digest": "sha256:" + "c" * 64,
                        "identity_kind": "image_id",
                        "r": "4.5.1",
                        "password": "must-not-leak",
                    },
                },
            }
        )
    )
    monkeypatch.setenv("BIOMNI_IMAGE_INVENTORY_PATH", str(inventory))

    environment = runtime_environment_identity()

    assert environment["execution_environments"]["biomni_runtime"] == {"status": "not_reported"}
    assert environment["execution_environments"]["executor"] == {
        "status": "known",
        "digest": "sha256:" + "a" * 64,
        "source": "operator_inventory",
        "captured_at": "2026-10-19T12:34:56Z",
        "live_verified": False,
        "identity_kind": "image_id",
        "name": "executor:dev",
        "packages_sha256": "b" * 64,
        "python": "3.11.15",
    }
    assert environment["execution_environments"]["executor_r_base"] == {
        "status": "known",
        "digest": "sha256:" + "c" * 64,
        "source": "operator_inventory",
        "captured_at": "2026-10-19T12:34:56Z",
        "live_verified": False,
        "identity_kind": "image_id",
        "r": "4.5.1",
    }
    assert "must-not-leak" not in json.dumps(environment)


@pytest.mark.parametrize("source", ["execution_bridge.py", "execution_receipts.py", "executor_client.py"])
def test_runtime_identity_includes_execution_policy(monkeypatch, source):
    before = provenance_module._runtime_code_identity()
    read_bytes = Path.read_bytes

    def changed_bridge(path):
        raw = read_bytes(path)
        return raw + b"\n# changed execution policy\n" if path.name == source else raw

    monkeypatch.setattr(Path, "read_bytes", changed_bridge)

    assert provenance_module._runtime_code_identity() != before


def test_runtime_identity_includes_native_agent_sources(monkeypatch):
    before = provenance_module._runtime_code_identity()
    read_bytes = Path.read_bytes

    def changed_native(path):
        raw = read_bytes(path)
        return (
            raw + b"\n# changed native agent\n"
            if path.parent.name == "native_agent" and path.name == "engine.py"
            else raw
        )

    monkeypatch.setattr(Path, "read_bytes", changed_native)

    assert provenance_module._runtime_code_identity() != before
