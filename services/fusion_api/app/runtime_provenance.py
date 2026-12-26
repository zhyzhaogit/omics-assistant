from __future__ import annotations

import re
from typing import Any

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_IMAGE_DIGEST_RE = re.compile(r"^sha256:[0-9a-fA-F]{64}$")
_CAPTURED_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
_BLOCKED_KEY_PARTS = ("key", "token", "password", "secret", "credential", "prompt", "content")


def normalize_runtime_provenance(value: Any, *, run_id: str) -> dict[str, Any] | None:
    if not isinstance(value, dict) or value.get("schema_version") != 1:
        return None
    retrieval = _normalize_retrieval(value.get("retrieval"))
    environment = _normalize_environment(value.get("environment"))
    if retrieval is None or environment is None:
        return None
    result: dict[str, Any] = {
        "schema_version": 1,
        "run_id": run_id,
        "retrieval": retrieval,
        "environment": environment,
    }
    project_env = _normalize_project_env(value.get("project_env"))
    if project_env is not None:
        result["project_env"] = project_env
    return result


def _normalize_retrieval(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict) or value.get("status") not in {"known", "not_reported"}:
        return None
    skills_value = value.get("skills")
    if not isinstance(skills_value, list):
        return None
    skills = []
    for item in skills_value:
        normalized = _normalize_skill(item)
        if normalized is None:
            return None
        skills.append(normalized)
    if value["status"] == "not_reported" and skills:
        return None
    result: dict[str, Any] = {"status": value["status"], "skills": skills}
    if value["status"] == "known":
        omitted = value.get("omitted", [])
        searches = value.get("searches", [])
        if not isinstance(omitted, list) or not isinstance(searches, list):
            return None
        for entry in omitted:
            normalized = _normalize_skill(entry)
            if not normalized or normalized.get("delivery") != "omitted":
                return None
            result.setdefault("omitted", []).append(normalized)
        for search in searches:
            if not isinstance(search, dict) or not isinstance(search.get("ids"), list):
                return None
            ids = search["ids"]
            call_id = search.get("tool_call_id")
            if not all(isinstance(sid, str) for sid in ids) or not isinstance(call_id, (str, type(None))):
                return None
            result.setdefault("searches", []).append({"tool_call_id": call_id, "ids": ids})
    if value["status"] == "not_reported":
        reason = value.get("reason")
        if reason in {
            "retrieval_hook_not_called",
            "retrieval_hook_unavailable",
            "retrieval_hook_error",
            "adapter_retrieval_hook_unavailable",
            "adapter_factory_error",
            "unsupported_retrieval_result",
            "provenance_capture_error",
            "skill_verification_failed",
        }:
            result["reason"] = reason
    return result


def _normalize_skill(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    doc_id, name, content_sha256 = value.get("id"), value.get("name"), value.get("content_sha256")
    if not all(isinstance(item, str) and item for item in (doc_id, name)):
        return None
    if not isinstance(content_sha256, str) or not _SHA256_RE.fullmatch(content_sha256):
        return None
    result: dict[str, Any] = {
        "id": doc_id,
        "name": name,
        "content_sha256": content_sha256.lower(),
        "source_status": "known" if value.get("source_status") == "known" else "not_reported",
    }
    if value.get("source_status") == "custom" and doc_id.startswith("custom:"):
        result["source_status"] = "custom"
    for key in ("document_sha256", "delivered_sha256", "resource_sha256"):
        digest = value.get(key)
        if isinstance(digest, str) and _SHA256_RE.fullmatch(digest):
            result[key] = digest.lower()
    for key in ("document_path", "resource_path"):
        path = value.get(key)
        if (
            isinstance(path, str)
            and not re.search(r"[\\:\x00-\x1f]", path)
            and all(part not in {"", ".", ".."} for part in path.split("/"))
        ):
            result[key] = path
    if value.get("delivery") in ("preload", "read", "resource", "omitted"):
        result["delivery"] = value["delivery"]
    if isinstance(value.get("truncated"), bool):
        result["truncated"] = value["truncated"]
    if isinstance(value.get("tool_call_id"), str):
        result["tool_call_id"] = value["tool_call_id"]
    if result["source_status"] == "known":
        for key in ("source", "license"):
            item = value.get(key)
            if isinstance(item, dict):
                result[key] = _safe_scalar_mapping(item)
    return result


def _normalize_environment(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, Any] = {}
    python = value.get("python")
    if isinstance(python, str) and len(python) <= 128:
        result["python"] = python
    model = value.get("model")
    if isinstance(model, dict):
        provider, model_name = model.get("provider"), model.get("model")
        if isinstance(provider, str) and isinstance(model_name, str):
            result["model"] = {"provider": provider[:256], "model": model_name[:256]}
    dependencies = value.get("dependencies")
    if isinstance(dependencies, dict):
        result["dependencies"] = {
            str(name)[:128]: version[:128]
            for name, version in dependencies.items()
            if isinstance(version, str) and not any(part in str(name).lower() for part in _BLOCKED_KEY_PARTS)
        }
    runtime_code = value.get("runtime_code")
    if isinstance(runtime_code, dict) and runtime_code.get("algorithm") == "sha256":
        digest = runtime_code.get("digest")
        if isinstance(digest, str) and _SHA256_RE.fullmatch(digest):
            result["runtime_code"] = {"algorithm": "sha256", "digest": digest.lower()}
    execution = value.get("execution_environments")
    if isinstance(execution, dict):
        result["execution_environments"] = {
            service: _normalize_service_identity(execution.get(service))
            for service in ("biomni_runtime", "executor", "executor_r_base")
        }
    return result


def _normalize_service_identity(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or value.get("status") != "known":
        return {"status": "not_reported"}
    digest = value.get("digest")
    if not isinstance(digest, str) or not _IMAGE_DIGEST_RE.fullmatch(digest):
        return {"status": "not_reported"}
    captured_at = value.get("captured_at")
    if value.get("source") != "operator_inventory" or not isinstance(captured_at, str):
        return {"status": "not_reported"}
    if not _CAPTURED_AT_RE.fullmatch(captured_at) or value.get("live_verified") is not False:
        return {"status": "not_reported"}
    result: dict[str, Any] = {
        "status": "known",
        "digest": digest.lower(),
        "source": "operator_inventory",
        "captured_at": captured_at,
        "live_verified": False,
    }
    if value.get("identity_kind") in {"image_id", "registry_digest"}:
        result["identity_kind"] = value["identity_kind"]
    for key in ("name", "python", "r"):
        item = value.get(key)
        if isinstance(item, str) and len(item) <= 256:
            result[key] = item
    packages_sha256 = value.get("packages_sha256")
    if isinstance(packages_sha256, str) and _SHA256_RE.fullmatch(packages_sha256):
        result["packages_sha256"] = packages_sha256.lower()
    return result


def _normalize_project_env(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    result: dict[str, Any] = {}
    env_id = value.get("env_id")
    if isinstance(env_id, str) and 0 < len(env_id) <= 128:
        result["env_id"] = env_id
    for ecosystem in ("python", "r"):
        normalized_eco = _normalize_ecosystem_env(value.get(ecosystem))
        if normalized_eco is not None:
            result[ecosystem] = normalized_eco
    for key in ("disk_bytes", "disk_limit_bytes"):
        number = value.get(key)
        if type(number) is int and number >= 0:
            result[key] = number
    updated_at = value.get("updated_at")
    if isinstance(updated_at, str) and 0 < len(updated_at) <= 64:
        result["updated_at"] = updated_at
    return result or None


def _normalize_ecosystem_env(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    packages: list[dict[str, Any]] = []
    raw_packages = value.get("packages")
    if isinstance(raw_packages, list):
        for item in raw_packages:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            version = item.get("version")
            if not isinstance(name, str) or not name or len(name) > 128:
                continue
            if not isinstance(version, str) or len(version) > 128:
                continue
            packages.append(
                {
                    "name": name,
                    "version": version,
                    "requested": item.get("requested") is True,
                }
            )
    requested: list[str] = []
    raw_requested = value.get("requested")
    if isinstance(raw_requested, list):
        for entry in raw_requested:
            if isinstance(entry, str) and 0 < len(entry) <= 200:
                requested.append(entry)
    result: dict[str, Any] = {
        "packages": packages,
        "requested": requested,
    }
    if isinstance(value.get("ready"), bool):
        result["ready"] = value["ready"]
    generation = value.get("generation")
    if type(generation) is int and generation >= 0:
        result["generation"] = generation
    return result


def _safe_scalar_mapping(value: dict[str, Any]) -> dict[str, Any]:
    return {
        str(key): item
        for key, item in value.items()
        if isinstance(item, (str, int, float, bool, type(None)))
        and not any(part in str(key).lower() for part in (*_BLOCKED_KEY_PARTS, "body"))
    }
