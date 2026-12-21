from __future__ import annotations

import hashlib
import inspect
import json
import os
import platform
import re
import threading
from collections.abc import Iterator
from functools import wraps
from importlib import metadata
from pathlib import Path
from types import MethodType
from typing import Any

from biomni.agent.context_budget import DEFAULT_MAX_GENERATE_CALLS, resolve_max_generate_calls

_DIGEST_RE = re.compile(r"^sha256:[0-9a-fA-F]{64}$")
_SHA256_RE = re.compile(r"^(?:sha256:)?[0-9a-fA-F]{64}$")
_CAPTURED_AT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")
_WRAPPED_ATTRIBUTE = "_fusion_runtime_provenance_wrapper"
_POLICY_WRAPPED_ATTRIBUTE = "_fusion_runtime_policy_wrapper"
# A1.configure's native cap synthesizes a solution without calling the model.
# Keep that budget configurable via BIOMNI_MAX_GENERATE_CALLS, and never publish
# its copied observation as final.
_DEFAULT_A1_GENERATION_LIMIT = DEFAULT_MAX_GENERATE_CALLS
_RUNTIME_POLICY = """[平台运行边界]
- 已安装技能是只读文档指导；其中 scripts/references/assets 引用不证明文件或依赖存在。使用前在允许的执行环境中检查，不在宿主机安装软件。
- 需要数据事实才能判断时先读取数据；如果用户明确禁止新执行或新计算，必须遵守。
- 已由元数据明确的信息不要重复询问。只有影响分析正确性的关键歧义才澄清一次，给出简洁 A/B/C 选项并允许自由输入，不强制填写完整表单。
- 不猜测分组、对比方向、配对、批次或重复关系。
- 统计推断前，根据已核实元数据评估可能影响目标效应的协变量、配对/阻断及技术因素，不是把所有元数据列都加入模型。适用时检查设计的可估计性、混杂及剩余自由度；相关因素应纳入或说明排除依据。完全混杂时，不把无法分离的处理效应当作已证实结论。
- 报告的设计、对比、调整因素、方法和结果必须与实际执行代码及输出一致；未执行的调整或检查不得宣称已完成。
- 交付最终报告前，自行核实所引用的输出文件确实已生成且关键数值、分组与图表和实际运行输出一致；若发现遗漏或不一致，先在允许的执行边界内修正后再交付。

"""


def _generation_limit() -> int:
    return resolve_max_generate_calls(_DEFAULT_A1_GENERATION_LIMIT)


class _A1ResponseProtocolError(Exception):
    pass


def runtime_environment_identity() -> dict[str, Any]:
    """Return only service/runtime identities that can be established locally."""
    provider = os.environ.get("BIOMNI_SOURCE") or "OpenAI"
    model = os.environ.get("BIOMNI_LLM_MODEL") or os.environ.get("BIOMNI_LLM") or "gpt-4o"
    dependencies: dict[str, str] = {}
    for package in ("biomni", "fastapi", "pydantic"):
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
    from biomni.agent.a1 import A1
    from biomni.agent.runtime_adapter import BiomniRuntimeAdapter

    imported_sources = (inspect.getsourcefile(A1), inspect.getsourcefile(BiomniRuntimeAdapter))
    files = (
        Path(__file__),
        Path(__file__).with_name("main.py"),
        Path(__file__).with_name("execution_bridge.py"),
        *(Path(source) for source in imported_sources if source is not None),
    )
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

    def record_selection(self, selected: Any, agent: Any) -> None:
        skills = _selected_skill_evidence(selected, agent)
        with self._lock:
            self._retrieval = (
                {"status": "known", "skills": skills}
                if skills is not None
                else {"status": "not_reported", "reason": "unsupported_retrieval_result", "skills": []}
            )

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


def instrument_a1_retrieval(agent: Any, tracker: RunProvenanceTracker) -> Any:
    """Wrap A1's real retrieval preparation exactly once, preserving its result."""
    if getattr(agent, _WRAPPED_ATTRIBUTE, False):
        return agent
    original = getattr(agent, "_prepare_resources_for_retrieval", None)
    if not callable(original):
        tracker.mark_not_reported("retrieval_hook_unavailable")
        return agent

    def wrapped(_self: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            result = original(*args, **kwargs)
        except Exception:
            tracker.mark_not_reported("retrieval_hook_error")
            raise
        try:
            tracker.record_selection(result, agent)
        except Exception:
            tracker.mark_not_reported("provenance_capture_error")
        return result

    agent._prepare_resources_for_retrieval = MethodType(wrapped, agent)
    setattr(agent, _WRAPPED_ATTRIBUTE, True)
    return agent


def instrument_a1_runtime_policy(agent: Any) -> Any:
    """Apply policy and fail closed on synthetic completion or misrouted reports."""
    if getattr(agent, _POLICY_WRAPPED_ATTRIBUTE, False):
        return agent
    wrapped_any = False
    original_execute = getattr(agent, "_execute_graph_step", None)
    if callable(original_execute):
        from biomni.agent.runtime_adapter import extract_legacy_execute, extract_legacy_solution

        @wraps(original_execute)
        def guarded_execute(state: Any, *args: Any, **kwargs: Any) -> Any:
            messages = state.get("messages") if isinstance(state, dict) else None
            content = (
                getattr(messages[-1], "content", None) if isinstance(messages, (list, tuple)) and messages else None
            )
            # A display fence inside a solution can be routed here by upstream.
            # Reject that contradiction rather than executing nothing and regenerating.
            if (
                isinstance(content, str)
                and extract_legacy_solution(content) is not None
                and extract_legacy_execute(content) is None
            ):
                raise _A1ResponseProtocolError
            return original_execute(state, *args, **kwargs)

        agent._execute_graph_step = guarded_execute
        wrapped_any = True
    method_names = ("go_stream_events",) if callable(getattr(agent, "go_stream_events", None)) else ("go_stream",)
    for method_name in method_names:
        original = getattr(agent, method_name, None)
        if not callable(original):
            continue

        @wraps(original)
        def wrapped(prompt: Any, *args: Any, _original: Any = original, **kwargs: Any) -> Any:
            effective_prompt = f"{_RUNTIME_POLICY}{prompt}" if isinstance(prompt, str) else prompt
            result = _original(effective_prompt, *args, **kwargs)
            return _guard_a1_completion(result, agent) if isinstance(result, Iterator) else result

        # This is assigned to the instance, so it must remain an ordinary
        # function. Rebinding it with MethodType would strip `prompt` a second
        # time from the already-bound original's inspected signature.
        setattr(agent, method_name, wrapped)
        wrapped_any = True
    if wrapped_any:
        setattr(agent, _POLICY_WRAPPED_ATTRIBUTE, True)
    return agent


def _guard_a1_completion(stream: Iterator[Any], agent: Any) -> Iterator[Any]:
    limit = getattr(agent, "max_generate_calls", None)
    if not isinstance(limit, int) or limit < 1:
        limit = _generation_limit()
    try:
        for step in stream:
            if getattr(agent, "_generate_call_count", 0) > limit:
                yield {
                    "type": "error",
                    "content": "本轮已达到智能体执行轮次上限，任务尚未完成。已有文件和执行记录已保留，可继续处理。",
                    "metadata": {
                        "error_code": "agent_iteration_limit",
                        "retryable": False,
                        "limit": limit,
                    },
                }
                return
            yield step
    except _A1ResponseProtocolError:
        yield {
            "type": "error",
            "content": "智能体报告被错误路由到执行节点，本轮已停止，未提交最终答复。已有文件和执行记录已保留。",
            "metadata": {"error_code": "agent_response_protocol_error", "retryable": False},
        }
    finally:
        close = getattr(stream, "close", None)
        if callable(close):
            close()


def _selected_skill_evidence(selected: Any, agent: Any) -> list[dict[str, Any]] | None:
    if not isinstance(selected, dict) or not isinstance(selected.get("know_how"), list):
        return None
    selected_documents = selected["know_how"]
    if not selected_documents:
        return []
    loader = getattr(agent, "know_how_loader", None)
    documents = getattr(loader, "documents", None)
    root_value = getattr(loader, "know_how_dir", None)
    if not isinstance(documents, dict):
        return None
    try:
        root = Path(root_value).resolve() if isinstance(root_value, str) and root_value else None
    except (OSError, ValueError):
        root = None
    evidence = []
    for selected_doc in selected_documents:
        item = _skill_evidence(selected_doc, documents, root)
        if item is None:
            return None
        evidence.append(item)
    return evidence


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
    filepath = source_doc.get("filepath")
    trusted = _trusted_document(filepath, root, source_doc)
    if trusted is None:
        return result
    path, document_sha256 = trusted
    result["document_sha256"] = document_sha256
    catalog = _catalog_evidence(root, path, document_sha256)
    if catalog is not None:
        result.update(catalog)
    return result


def _trusted_document(filepath: Any, root: Path | None, source_doc: dict[str, Any]) -> tuple[Path, str] | None:
    if root is None or not isinstance(filepath, str) or not filepath:
        return None
    try:
        path = Path(filepath).resolve()
        path.relative_to(root)
        payload = path.read_bytes()
        decoded = payload.decode("utf-8")
    except (OSError, UnicodeError, ValueError):
        return None
    if source_doc.get("content") != decoded:
        return None
    return path, hashlib.sha256(payload).hexdigest()


def _catalog_evidence(root: Path, path: Path, document_sha256: str) -> dict[str, Any] | None:
    try:
        from services.skill_catalog import audit_catalog

        catalog = audit_catalog(root)
    except (ImportError, OSError, ValueError, TypeError):
        return None
    documents = catalog.get("documents") if isinstance(catalog, dict) else None
    if not isinstance(documents, list):
        return None
    relative = path.relative_to(root).as_posix()
    item = next(
        (
            candidate
            for candidate in documents
            if isinstance(candidate, dict)
            and candidate.get("path") == relative
            and candidate.get("sha256") == document_sha256
        ),
        None,
    )
    if not isinstance(item, dict) or not isinstance(item.get("source"), dict):
        return None
    return {
        "source_status": "known",
        "source": _redacted_mapping(item["source"]),
        "license": _redacted_mapping(item.get("license")) if isinstance(item.get("license"), dict) else None,
    }


def _redacted_mapping(value: dict[str, Any]) -> dict[str, Any]:
    blocked = ("key", "token", "password", "secret", "credential")
    return {
        str(key): item
        for key, item in value.items()
        if not any(marker in str(key).lower() for marker in blocked)
        and isinstance(item, (str, int, float, bool, type(None)))
    }
