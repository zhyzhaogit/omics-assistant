from __future__ import annotations

import os
import shutil
from typing import Any

from biomni.llm_config import build_streaming_capabilities, resolve_llm_config

from services.fusion_api.app.storage import FusionStorage, MemoryFusionStorage, SQLiteFusionStorage

FUSION_API_VERSION = "0.1.0"
DEFAULT_EXECUTOR_TIMEOUT_SECONDS = 3600
DEFAULT_EXECUTOR_OUTPUT_MAX_BYTES = 1_000_000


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
    return {
        "fusion_api": {
            "version": FUSION_API_VERSION,
            "storage": _storage_mode(storage),
            "ui_mode": ui_mode,
        },
        "runtime": {
            "service": "biomni-runtime",
            "a1_available": True,
            "streaming": _runtime_streaming_capabilities(),
        },
        "executor": {
            "service": "biomni-executor",
            "browser_direct_access": False,
            "languages": executor_languages,
            "profiles": executor_profiles,
        },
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
    python_available = shutil.which("python") is not None or shutil.which("python3") is not None
    bash_available = shutil.which("bash") is not None
    rscript = shutil.which("Rscript")
    languages = [
        {"id": "python", "available": python_available, "timeout_max_seconds": timeout},
        {"id": "bash", "available": bash_available, "timeout_max_seconds": timeout},
        {"id": "r", "available": rscript is not None, "timeout_max_seconds": timeout},
    ]
    if rscript is None:
        languages[-1]["reason"] = "Rscript not found"
    return languages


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
    return _fallback_profiles(timeout)


def _fallback_profiles(timeout: int) -> list[dict[str, Any]]:
    language_available = {item["id"]: item for item in _language_capabilities()}
    r_language = language_available.get("r", {})
    r_available = bool(r_language.get("available"))
    r_profile: dict[str, Any] = {
        "id": "r-base",
        "language": "r",
        "available": r_available,
        "description": "Standalone base R execution environment",
        "packages": ["base", "stats", "utils", "graphics", "grDevices"],
        "default": True,
        "timeout_max_seconds": timeout,
    }
    if not r_available:
        r_profile["reason"] = str(r_language.get("reason") or "Rscript not found")
    return [
        {
            "id": "python-general",
            "language": "python",
            "available": bool(language_available.get("python", {}).get("available", True)),
            "description": "General Python execution environment",
            "packages": [],
            "default": True,
            "timeout_max_seconds": timeout,
        },
        {
            "id": "bash-general",
            "language": "bash",
            "available": bool(language_available.get("bash", {}).get("available", True)),
            "description": "General Bash execution environment",
            "packages": [],
            "default": True,
            "timeout_max_seconds": timeout,
        },
        r_profile,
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


def _runtime_streaming_capabilities() -> dict[str, object]:
    model = os.environ.get("BIOMNI_LLM_MODEL") or os.environ.get("BIOMNI_LLM") or "gpt-4o"
    config = resolve_llm_config(
        model=model,
        source=os.environ.get("BIOMNI_SOURCE"),
        base_url=os.environ.get("BIOMNI_CUSTOM_BASE_URL"),
        api_key=os.environ.get("BIOMNI_CUSTOM_API_KEY"),
    )
    return build_streaming_capabilities(
        config,
        token_streaming_enabled=_bool_env(os.environ.get("BIOMNI_ENABLE_A1_TOKEN_STREAMING"), default=False),
    )
