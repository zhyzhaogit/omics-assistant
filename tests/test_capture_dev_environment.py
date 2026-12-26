import hashlib
import json
import stat
from pathlib import Path

import pytest

from scripts import capture_dev_environment as module


def test_capture_uses_exact_containers_and_only_allowlisted_probes(monkeypatch):
    calls = []

    def command(args):
        calls.append(args)
        if "ps" in args:
            return "container-id"
        if "inspect" in args:
            return json.dumps("sha256:" + "a" * 64 if ".Image}}" in args[-2] else "local/test:tag")
        return json.dumps(
            {"python_version": "3.11.13", "packages": {"python": {"numpy": "2.1"}, "conda": {}, "r": None}}
        )

    monkeypatch.setattr(module, "command", command)
    result = module.capture(Path("deploy/compose.dev.yml"), "isolated-test")
    assert set(result["services"]) == {"executor", "executor_r_base", "biomni_runtime"}
    expected = hashlib.sha256(
        json.dumps({"python": {"numpy": "2.1"}, "conda": {}, "r": None}, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    assert all(item["packages_sha256"] == expected for item in result["services"].values())
    assert all(item["identity_kind"] == "image_id" for item in result["services"].values())
    assert not any(".Env" in str(call) or "socket" in str(call) for call in calls)
    assert all("-p" in call for call in calls if "ps" in call)


def test_capture_refuses_a_tag_in_place_of_resolved_identity(monkeypatch):
    monkeypatch.setattr(module, "command", lambda args: "one" if "ps" in args else json.dumps("local/image:latest"))
    with pytest.raises(ValueError, match="resolved image"):
        module.capture(Path("compose.yml"))


def test_inventory_publish_is_private_and_atomic(tmp_path):
    output = tmp_path / "environment/inventory.json"
    module.write_inventory(output, {"schema_version": 1, "services": {}})
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert json.loads(output.read_text())["schema_version"] == 1
    assert list(output.parent.iterdir()) == [output]


def test_inventory_refuses_symlink_destination(tmp_path):
    original = tmp_path / "original"
    original.write_text("unchanged")
    link = tmp_path / "link"
    link.symlink_to(original)
    with pytest.raises(ValueError, match="symlink"):
        module.write_inventory(link, {})
    assert original.read_text() == "unchanged"


def test_r_probe_passes_escaped_code_and_reports_real_failure(monkeypatch, capsys):
    import shutil
    import subprocess

    calls = []

    def run(args, **kwargs):
        calls.append(args)
        assert "\n" not in args[-1]  # Rscript -e must receive escaped R strings.
        assert "\\n" in args[-1]
        return subprocess.CompletedProcess(args, 1, stdout="", stderr="private details")

    monkeypatch.setattr(shutil, "which", lambda _: "/usr/bin/Rscript")
    monkeypatch.setattr(subprocess, "run", run)
    exec(module.PROBE, {})
    inventory = json.loads(capsys.readouterr().out)
    assert inventory["packages"]["r"] == {"status": "probe_failed", "exit_code": 1}
    assert calls
