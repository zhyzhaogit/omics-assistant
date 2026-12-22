from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from biomni.llm_config import build_streaming_capabilities, resolve_llm_config
from biomni.model_profiles import public_model_profiles

from services.fusion_api.app.storage import FusionStorage, MemoryFusionStorage, SQLiteFusionStorage
from services.mcp_registry import load_mcp_registry_from_env
from services.skill_catalog import summarize_catalog

FUSION_API_VERSION = "2.0.0"
DEFAULT_EXECUTOR_TIMEOUT_SECONDS = 60
DEFAULT_EXECUTOR_OUTPUT_MAX_BYTES = 1_000_000
DEFAULT_MAX_STEPS = 50
_KNOWN_CONTEXT_WINDOWS: tuple[tuple[str, int], ...] = (
    ("gpt-4o", 128_000),
    ("gpt-4-turbo", 128_000),
    ("claude-3-", 200_000),
    ("claude-sonnet-4", 200_000),
    ("claude-opus-4", 200_000),
    ("claude-haiku-4", 200_000),
    ("anthropic.claude-3", 200_000),
    ("anthropic.claude-sonnet-4", 200_000),
    ("gemini-1.5-", 1_000_000),
    ("gemini-2.0-", 1_000_000),
    ("gemini-2.5-", 1_000_000),
)


def build_capabilities(
    *,
    storage: FusionStorage,
    upload_max_bytes: int,
    ui_mode: str,
    executor_environments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    executor_languages = _language_capabilities(executor_environments)
    executor_profiles = _profile_capabilities(executor_environments)
    executor_output_max_bytes = _executor_output_max_bytes(executor_environments)
    model = _configured_model()
    return {
        "fusion_api": {
            "version": FUSION_API_VERSION,
            "storage": _storage_mode(storage),
            "ui_mode": ui_mode,
        },
        "runtime": {
            "service": "omics-assistant-runtime",
            "a1_available": None,
            "availability_status": "unknown",
            "model": model,
            "model_profiles": public_model_profiles(),
            "max_steps": _configured_max_steps(),
            "context_window_tokens": _configured_context_window_tokens(model),
            "streaming": _runtime_streaming_capabilities(model),
        },
        "executor": {
            "service": "omics-assistant-executor",
            "browser_direct_access": False,
            "languages": executor_languages,
            "profiles": executor_profiles,
        },
        "mcp_servers": _mcp_server_capabilities(),
        "skills": _skill_capabilities(),
        "limits": {
            "upload_max_bytes": upload_max_bytes,
            "event_page_max": 1000,
            "executor_output_max_bytes": executor_output_max_bytes,
        },
    }


def _storage_mode(storage: FusionStorage) -> str:
    if isinstance(storage, SQLiteFusionStorage):
        return "sqlite"
    if isinstance(storage, MemoryFusionStorage):
        return "memory"
    return storage.__class__.__name__.removesuffix("FusionStorage").lower() or "unknown"


def _language_capabilities(executor_environments: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    timeout = int(os.environ.get("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", DEFAULT_EXECUTOR_TIMEOUT_SECONDS))
    if executor_environments is not None:
        languages = executor_environments.get("languages")
        if isinstance(languages, list):
            normalized = []
            for language in languages:
                if not isinstance(language, dict):
                    continue
                language_id = str(language.get("id") or "")
                if language_id not in {"python", "bash", "r"}:
                    continue
                available = bool(language.get("available"))
                item: dict[str, Any] = {
                    "id": language_id,
                    "available": available,
                    "timeout_max_seconds": timeout,
                }
                if language_id == "r" and not available:
                    item["reason"] = "Rscript not found"
                normalized.append(item)
            if normalized:
                profile_languages = _available_profile_languages(executor_environments)
                if profile_languages:
                    for item in normalized:
                        if item["id"] in profile_languages:
                            item["available"] = True
                            item.pop("reason", None)
                order = {"python": 0, "bash": 1, "r": 2}
                return sorted(normalized, key=lambda item: order.get(str(item.get("id")), 99))
    available = _available_profile_languages(executor_environments)
    return [
        {
            "id": language,
            "available": language in available,
            "timeout_max_seconds": timeout,
            **({} if language in available else {"reason": "Executor availability was not reported."}),
        }
        for language in ("python", "bash", "r")
    ]


def _available_profile_languages(executor_environments: dict[str, Any] | None) -> set[str]:
    if executor_environments is None:
        return set()
    profiles = executor_environments.get("profiles")
    if not isinstance(profiles, list):
        return set()
    available: set[str] = set()
    for profile in profiles:
        if isinstance(profile, dict) and profile.get("available") is True:
            language = str(profile.get("language") or "")
            if language in {"python", "bash", "r"}:
                available.add(language)
    return available


def _profile_capabilities(executor_environments: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    timeout = int(os.environ.get("BIOMNI_EXECUTOR_TIMEOUT_SECONDS", DEFAULT_EXECUTOR_TIMEOUT_SECONDS))
    if executor_environments is not None:
        profiles = executor_environments.get("profiles")
        if isinstance(profiles, list):
            normalized = []
            for profile in profiles:
                if not isinstance(profile, dict):
                    continue
                profile_id = str(profile.get("id") or "")
                language = str(profile.get("language") or "")
                if not profile_id or language not in {"python", "bash", "r"}:
                    continue
                item: dict[str, Any] = {
                    "id": profile_id,
                    "language": language,
                    "available": bool(profile.get("available")),
                    "description": str(profile.get("description") or profile_id),
                    "packages": [str(package) for package in profile.get("packages", []) if isinstance(package, str)],
                    "default": bool(profile.get("default", False)),
                    "timeout_max_seconds": timeout,
                }
                reason = profile.get("reason")
                if isinstance(reason, str) and reason:
                    item["reason"] = reason
                normalized.append(item)
            if normalized:
                order = {"python-general": 0, "bash-general": 1, "r-base": 2}
                return sorted(normalized, key=lambda item: order.get(str(item.get("id")), 99))
    return _unavailable_profiles(timeout)


def _unavailable_profiles(timeout: int) -> list[dict[str, Any]]:
    return [
        {
            "id": profile_id,
            "language": language,
            "available": False,
            "description": description,
            "packages": [],
            "default": True,
            "timeout_max_seconds": timeout,
            "reason": "Executor profile availability was not reported.",
        }
        for profile_id, language, description in (
            ("python-general", "python", "General Python execution environment"),
            ("bash-general", "bash", "General Bash execution environment"),
            ("r-base", "r", "Standalone base R execution environment"),
        )
    ]


def _executor_output_max_bytes(executor_environments: dict[str, Any] | None = None) -> int:
    if executor_environments is not None:
        raw = executor_environments.get("max_output_bytes")
        if isinstance(raw, int) and raw > 0:
            return raw
    return int(os.environ.get("BIOMNI_EXECUTOR_OUTPUT_MAX_BYTES", DEFAULT_EXECUTOR_OUTPUT_MAX_BYTES))


def _bool_env(value: str | None, *, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on", "y", "t"}:
        return True
    if normalized in {"0", "false", "no", "off", "n", "f"}:
        return False
    return default


def _configured_model() -> str:
    for env_var in ("BIOMNI_LLM_MODEL", "BIOMNI_LLM", "LLM_MODEL"):
        value = os.environ.get(env_var, "").strip()
        if value:
            return value
    return "gpt-4o"


def _configured_max_steps() -> int:
    for env_var in ("BIOMNI_MAX_GENERATE_CALLS", "BIOMNI_MAX_STEPS"):
        raw = os.environ.get(env_var, "").strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError:
            continue
        if value >= 1:
            return value
    return DEFAULT_MAX_STEPS


def _configured_context_window_tokens(model: str | None) -> int | None:
    raw = os.environ.get("BIOMNI_CONTEXT_WINDOW_TOKENS", "").strip()
    if raw:
        try:
            value = int(raw)
            if value > 0:
                return value
        except ValueError:
            pass
    if not model:
        return None
    normalized = model.strip().lower()
    for prefix, tokens in _KNOWN_CONTEXT_WINDOWS:
        if normalized.startswith(prefix):
            return tokens
    return None


def _mcp_server_capabilities() -> list[dict[str, Any]]:
    try:
        registry = load_mcp_registry_from_env()
    except (ValueError, OSError):
        return []
    servers: list[dict[str, Any]] = []
    for spec in registry.values():
        tools = list(spec.allowed_tools) if spec.allowed_tools is not None else []
        servers.append(
            {
                "name": spec.name,
                "status": "configured",
                "transport": "stdio",
                "tool_count": len(tools),
                "tools": tools,
                "description": spec.description,
            }
        )
    return servers


def _skill_capabilities() -> dict[str, Any]:
    configured = os.environ.get("BIOMNI_KNOW_HOW_DIR", "").strip()
    skill_dir = Path(configured) if configured else Path(__file__).resolve().parents[3] / "biomni" / "know_how"
    try:
        return summarize_catalog(skill_dir)
    except (ValueError, OSError, UnicodeError, json.JSONDecodeError):
        return {"count": 0, "items": []}


def _runtime_streaming_capabilities(model: str | None = None) -> dict[str, object]:
    resolved_model = model or _configured_model()
    config = resolve_llm_config(
        model=resolved_model,
        source=os.environ.get("BIOMNI_SOURCE"),
        base_url=os.environ.get("BIOMNI_CUSTOM_BASE_URL"),
        api_key=os.environ.get("BIOMNI_CUSTOM_API_KEY"),
    )
    return build_streaming_capabilities(
        config,
        token_streaming_enabled=_bool_env(os.environ.get("BIOMNI_ENABLE_A1_TOKEN_STREAMING"), default=False),
    )
