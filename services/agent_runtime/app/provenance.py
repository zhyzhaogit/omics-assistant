from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import threading
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Any

from omics_assistant import __version__
from omics_assistant.agent import execution_receipts, executor_client

_DIGEST_RE = re.compile(r"^sha256:[0-9a-fA-F]{64}$")
_SHA256_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{64}$")
_CAPTURED_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
_RUNTIME_POLICY = """[平台运行边界]
- 已安装技能是只读文档指导；其中 scripts/references/assets 引用不证明文件或依赖存在。使用前在允许的执行环境中检查，不在宿主机安装软件。
- 需要数据事实才能判断时先读取数据；如果用户明确禁止新执行或新计算，必须遵守。
- 已由元数据明确的信息不要重复询问。只有影响分析正确性的关键歧义才澄清一次，给出简洁 A/B/C 选项并允许自由输入，不强制填写完整表单。
- 不猜测分组、对比方向、配对、批次或重复关系。
- 统计推断前，根据已核实元数据评估可能影响目标效应的协变量、配对/阻断及技术因素，不是把所有元数据列都加入模型。适用时检查设计的可估计性、混杂及剩余自由度；相关因素应纳入或说明排除依据。完全混杂时，不把无法分离的处理效应当作已证实结论。
- 报告的设计、对比、调整因素、方法和结果必须与实际执行代码及输出一致；未执行的调整或检查不得宣称已完成。
- 交付最终报告前，自行核实所引用的输出文件确实已生成且关键数值、分组与图表和实际运行输出一致；若发现遗漏或不一致，先在允许的执行边界内修正后再交付。

"""


def runtime_environment_identity() -> dict[str, Any]:
    """Return only service/runtime identities that can be established locally."""
    provider = os.environ.get("BIOMNI_SOURCE") or "OpenAI"
    model = os.environ.get("BIOMNI_LLM_MODEL") or os.environ.get("BIOMNI_LLM") or "gpt-4o"
    dependencies = {"omics-assistant": __version__}
    for package in ("fastapi", "pydantic", "langgraph", "langchain-core"):
        try:
            dependencies[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            continue
    identity: dict[str, Any] = {
        "python": platform.python_version(),
        "model": {"provider": provider, "model": model},
        "dependencies": dependencies,
        "runtime_code": _runtime_code_identity(),
        "execution_environments": {
            service: {"status": "not_reported"} for service in ("biomni_runtime", "executor", "executor_r_base")
        },
    }
    reported = _reported_execution_environments(os.environ.get("BIOMNI_IMAGE_INVENTORY_PATH"))
    identity["execution_environments"].update(reported)
    return identity


def _runtime_code_identity() -> dict[str, str]:
    files: tuple[Path, ...] = (
        Path(__file__),
        Path(__file__).with_name("main.py"),
        Path(__file__).with_name("execution_bridge.py"),
        Path(execution_receipts.__file__),
        Path(executor_client.__file__),
    )
    native_dir = Path(__file__).with_name("native_agent")
    if native_dir.is_dir():
        files = (*files, *sorted(native_dir.glob("*.py")))
    digest = hashlib.sha256()
    for path in sorted(files, key=lambda item: item.name):
        if not path.is_file():
            continue
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return {"algorithm": "sha256", "digest": digest.hexdigest()}


def _reported_execution_environments(inventory_path: str | None) -> dict[str, dict[str, Any]]:
    if not inventory_path:
        return {}
    try:
        inventory = json.loads(Path(inventory_path).read_text())
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    services = inventory.get("services") if isinstance(inventory, dict) else None
    records = services if isinstance(services, dict) else inventory
    if not isinstance(records, dict):
        return {}
    result: dict[str, dict[str, Any]] = {}
    captured_at = inventory.get("captured_at")
    aliases = {
        "biomni_runtime": "biomni_runtime",
        "executor": "executor",
        "executor_r_base": "executor_r_base",
        "executor-r-base": "executor_r_base",
    }
    for source_name, target_name in aliases.items():
        record = records.get(source_name)
        normalized = _reported_service_identity(record, captured_at=captured_at)
        if normalized is not None:
            result[target_name] = normalized
    return result


def _reported_service_identity(record: Any, *, captured_at: Any) -> dict[str, Any] | None:
    if not isinstance(record, dict):
        return None
    digest = record.get("digest") or record.get("image_digest")
    if not isinstance(digest, str) or not _DIGEST_RE.fullmatch(digest):
        return None
    if not isinstance(captured_at, str) or not _CAPTURED_AT_RE.fullmatch(captured_at):
        return None
    result: dict[str, Any] = {
        "status": "known",
        "digest": digest.lower(),
        "source": "operator_inventory",
        "captured_at": captured_at,
        "live_verified": False,
    }
    identity_kind = record.get("identity_kind")
    if identity_kind in {"image_id", "registry_digest"}:
        result["identity_kind"] = identity_kind
    image = record.get("image")
    if isinstance(image, str) and image:
        result["name"] = image
    packages_sha256 = record.get("packages_sha256")
    if isinstance(packages_sha256, str) and _SHA256_RE.fullmatch(packages_sha256):
        result["packages_sha256"] = packages_sha256.lower().removeprefix("sha256:")
    for key in ("python", "r"):
        value = record.get(key)
        if isinstance(value, str) and 0 < len(value) <= 128:
            result[key] = value
    return result


def skill_delivery(doc: dict[str, Any], mode: str, fragment: str, *, truncated: bool) -> dict[str, Any]:
    """Hash just the delivered document text, excluding headers and truncation notices."""
    return {
        "id": doc["id"],
        "name": doc["name"],
        "content": doc.get("content_without_metadata", doc.get("content", "")),
        "delivery": mode,
        "delivered_sha256": hashlib.sha256(fragment.encode("utf-8")).hexdigest(),
        "truncated": truncated,
    }


class RunProvenanceTracker:
    def __init__(self, *, environment: dict[str, Any] | None = None) -> None:
        self._environment_provider = runtime_environment_identity if environment is None else None
        self._environment = environment if environment is not None else {}
        self._lock = threading.Lock()
        self._run_id: str | None = None
        self._project_env: dict[str, Any] | None = None
        self._retrieval: dict[str, Any] = {
            "status": "not_reported",
            "reason": "retrieval_hook_not_called",
            "skills": [],
        }

    def bind_run(self, run_id: str) -> None:
        environment = self._environment_provider() if self._environment_provider is not None else None
        with self._lock:
            if environment is not None:
                self._environment = environment
            self._run_id = run_id
            self._project_env = None
            self._retrieval = {
                "status": "not_reported",
                "reason": "retrieval_hook_not_called",
                "skills": [],
            }

    def set_project_env(self, project_env: dict[str, Any] | None) -> None:
        with self._lock:
            self._project_env = dict(project_env) if isinstance(project_env, dict) else None

    def mark_not_reported(self, reason: str) -> None:
        with self._lock:
            self._retrieval = {"status": "not_reported", "reason": reason, "skills": []}

    def record_skill_matches(self, matches: list[dict[str, Any]], call_id: str | None) -> None:
        with self._lock:
            entry = {"tool_call_id": call_id, "ids": [match["id"] for match in matches]}
            searches = self._retrieval.setdefault("searches", [])
            if entry not in searches:
                searches.append(entry)

    def record_loaded_skills(
        self,
        loaded_docs: list[dict[str, Any]],
        documents: dict[str, Any],
        know_how_root: str | Path | None,
        *,
        replace: bool = False,
    ) -> None:
        """Record verified skill evidence for native on-demand read_skill/preloaded selections."""
        try:
            root = Path(know_how_root).resolve() if know_how_root else None
        except (OSError, ValueError):
            root = None
        new_items: list[dict[str, Any]] = []
        for doc in loaded_docs:
            if not isinstance(doc, dict):
                continue
            item = _skill_evidence(doc, documents, root)
            if item is not None:
                new_items.append(item)
        with self._lock:
            if loaded_docs and not new_items:
                if replace or self._retrieval.get("status") != "known":
                    self._retrieval = {"status": "not_reported", "reason": "skill_verification_failed", "skills": []}
                return
            if replace or self._retrieval.get("status") != "known":
                self._retrieval = {"status": "known", "skills": []}
            for item in new_items:
                key = "omitted" if item.get("delivery") == "omitted" else "skills"
                entries = self._retrieval.setdefault(key, [])
                if item not in entries:
                    entries.append(item)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            payload: dict[str, Any] = {
                "schema_version": 1,
                "run_id": self._run_id,
                "retrieval": self._retrieval,
                "environment": self._environment,
            }
            if self._project_env is not None:
                payload["project_env"] = self._project_env
            # JSON round-trip also prevents callers from mutating tracker state.
            return json.loads(json.dumps(payload, ensure_ascii=False, allow_nan=False))


def _skill_evidence(selected_doc: Any, documents: dict[str, Any], root: Path | None) -> dict[str, Any] | None:
    if not isinstance(selected_doc, dict):
        return None
    doc_id = selected_doc.get("id")
    name = selected_doc.get("name")
    content = selected_doc.get("content")
    source_doc = documents.get(doc_id) if isinstance(doc_id, str) else None
    if not isinstance(doc_id, str) or not isinstance(name, str) or not isinstance(content, str):
        return None
    if not isinstance(source_doc, dict):
        return None
    if source_doc.get("id") != doc_id or source_doc.get("name") != name:
        return None
    expected_content = source_doc.get("content_without_metadata", source_doc.get("content"))
    if expected_content != content:
        return None
    result: dict[str, Any] = {
        "id": doc_id,
        "name": name,
        "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "source_status": "not_reported",
    }
    for key in ("delivery", "delivered_sha256", "truncated", "tool_call_id", "resource_path", "resource_sha256"):
        if key in selected_doc:
            result[key] = selected_doc[key]
    metadata = source_doc.get("metadata") or {}
    if doc_id.startswith("custom:") and metadata.get("source") == "custom":
        result["source_status"] = "custom"
        return result
    if not isinstance(source_doc.get("content"), str):
        return result
    if "_resources" in source_doc:
        # The API may mount the exact same library at a different location.
        relative = source_doc.get("document_path")
        if not isinstance(relative, str) or not relative or "\\" in relative:
            return result
        path = PurePosixPath(relative)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != relative:
            return result
    else:
        filepath = source_doc.get("filepath")
        if not root or not isinstance(filepath, str) or not filepath:
            return result
        try:
            relative = Path(filepath).absolute().relative_to(root).as_posix()
        except (ValueError, OSError):
            return result
    # The run view owns the original bytes even if a later installation replaces the file.
    document_sha256 = hashlib.sha256(source_doc["content"].encode("utf-8")).hexdigest()
    if metadata.get("sha256") != document_sha256:
        return result
    result.update(document_path=relative, document_sha256=document_sha256)
    if metadata.get("provenance_status") != "recorded":
        return result
    if result.get("delivery") == "resource" or "resource_path" in result or "resource_sha256" in result:
        # Compare the full bytes read by the tool, even when delivery was truncated.
        resource_path = result.get("resource_path")
        if not isinstance(resource_path, str):
            return result
        expected = source_doc.get("catalog_resource_hashes", {}).get(resource_path)
        if not expected or expected != result.get("resource_sha256"):
            return result
    source = source_doc.get("catalog_source")
    # The catalog reader verified the digest and path at the time of the read.
    # Reopening the live directory here could misattribute a suspended run.
    if source_doc.get("document_path") == relative and isinstance(source, dict) and source:
        result.update(
            source_status="known",
            source=_redacted_mapping(source),
            license=_redacted_mapping(metadata.get("license", {})),
        )
    return result


def _redacted_mapping(value: dict[str, Any]) -> dict[str, Any]:
    blocked = ("key", "token", "password", "secret", "credential", "prompt", "content", "body")
    return {
        str(key): item
        for key, item in value.items()
        if not any(marker in str(key).lower() for marker in blocked)
        and isinstance(item, (str, int, float, bool, type(None)))
    }
