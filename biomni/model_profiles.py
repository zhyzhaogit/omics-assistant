"""Server-allowlisted multi-model profile registry for Omics Assistant.

Operators define model tiers via ``BIOMNI_MODEL_PROFILES_JSON`` (e.g. Fast,
Standard, Deep, Custom). Clients receive only safe display metadata and select
profiles by ``model_profile_id``; client-supplied ``base_url`` or ``api_key``
values are never accepted.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Any

from biomni.llm_config import ALLOWED_SOURCES, SourceType, detect_llm_source

_logger = logging.getLogger("biomni.model_profiles")
_PROFILE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@dataclass(frozen=True, slots=True)
class ModelProfile:
    id: str
    label: str
    model: str
    source: SourceType
    description: str = ""
    default: bool = False
    temperature: float | None = None
    base_url: str | None = None
    api_key: str | None = None

    def public_dict(self) -> dict[str, Any]:
        """Return client-safe metadata with secrets and endpoint URLs stripped."""
        return {
            "id": self.id,
            "label": self.label,
            "provider": self.source,
            "model": self.model,
            "description": self.description,
            "default": self.default,
        }


def _env_default_profile() -> ModelProfile:
    model = (os.getenv("BIOMNI_LLM_MODEL") or os.getenv("BIOMNI_LLM") or "gpt-4o").strip()
    raw_source = (os.getenv("BIOMNI_SOURCE") or "").strip()
    base_url = os.getenv("BIOMNI_CUSTOM_BASE_URL")
    api_key = os.getenv("BIOMNI_CUSTOM_API_KEY")
    if raw_source in ALLOWED_SOURCES:
        source: SourceType = raw_source  # type: ignore[assignment]
    else:
        try:
            source = detect_llm_source(model, base_url=base_url)
        except ValueError:
            source = "OpenAI"
    return ModelProfile(
        id="default",
        label="Standard",
        model=model,
        source=source,
        description="Primary configured reasoning model",
        default=True,
        base_url=base_url,
        api_key=api_key,
    )


def load_model_profiles() -> list[ModelProfile]:
    """Parse ``BIOMNI_MODEL_PROFILES_JSON`` or return the single env default profile."""
    raw = (os.getenv("BIOMNI_MODEL_PROFILES_JSON") or "").strip()
    fallback_base_url = os.getenv("BIOMNI_CUSTOM_BASE_URL")
    fallback_api_key = os.getenv("BIOMNI_CUSTOM_API_KEY")
    fallback_source = (os.getenv("BIOMNI_SOURCE") or "").strip()

    if not raw:
        return [_env_default_profile()]

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("BIOMNI_MODEL_PROFILES_JSON must be a valid JSON array") from exc
    if not isinstance(parsed, list) or not parsed:
        return [_env_default_profile()]

    profiles: list[ModelProfile] = []
    seen_ids: set[str] = set()
    for entry in parsed:
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("id") or "").strip()
        model = str(entry.get("model") or "").strip()
        if not pid or not _PROFILE_ID_RE.fullmatch(pid) or not model or pid in seen_ids:
            continue
        seen_ids.add(pid)
        label = str(entry.get("label") or pid).strip()
        desc = str(entry.get("description") or "").strip()
        base_url_env_name = str(entry.get("base_url_env") or "").strip()
        env_base_url = os.getenv(base_url_env_name) if base_url_env_name else None
        entry_base_url = (
            str(entry["base_url"]).strip()
            if isinstance(entry.get("base_url"), str) and entry["base_url"].strip()
            else (env_base_url.strip() if env_base_url and env_base_url.strip() else fallback_base_url)
        )
        api_key_env_name = str(entry.get("api_key_env") or "").strip()
        env_api_key = os.getenv(api_key_env_name) if api_key_env_name else None
        entry_api_key = (
            str(entry["api_key"]).strip()
            if isinstance(entry.get("api_key"), str) and entry["api_key"].strip()
            else (env_api_key.strip() if env_api_key and env_api_key.strip() else fallback_api_key)
        )
        raw_src = str(entry.get("source") or entry.get("provider") or fallback_source).strip()
        if raw_src in ALLOWED_SOURCES:
            source: SourceType = raw_src  # type: ignore[assignment]
        else:
            try:
                source = detect_llm_source(model, base_url=entry_base_url)
            except ValueError:
                source = "Custom" if entry_base_url else "OpenAI"

        temp_val: float | None = None
        if entry.get("temperature") is not None:
            try:
                temp_val = float(entry["temperature"])
            except (TypeError, ValueError):
                temp_val = None

        profiles.append(
            ModelProfile(
                id=pid,
                label=label,
                model=model,
                source=source,
                description=desc,
                default=bool(entry.get("default")),
                temperature=temp_val,
                base_url=entry_base_url,
                api_key=entry_api_key,
            )
        )

    if not profiles:
        return [_env_default_profile()]

    if not any(p.default for p in profiles):
        first = profiles[0]
        profiles[0] = ModelProfile(
            id=first.id,
            label=first.label,
            model=first.model,
            source=first.source,
            description=first.description,
            default=True,
            temperature=first.temperature,
            base_url=first.base_url,
            api_key=first.api_key,
        )
    return profiles


def public_model_profiles() -> list[dict[str, Any]]:
    try:
        return [profile.public_dict() for profile in load_model_profiles()]
    except ValueError as exc:
        _logger.warning("Invalid BIOMNI_MODEL_PROFILES_JSON (%s); falling back to default profile.", exc)
        return [_env_default_profile().public_dict()]


def resolve_model_profile(profile_id: str | None) -> ModelProfile:
    """Resolve ``profile_id`` strictly against the server allowlist."""
    try:
        profiles = load_model_profiles()
    except ValueError as exc:
        if profile_id is None or str(profile_id).strip() in {"", "default"}:
            _logger.warning("Invalid BIOMNI_MODEL_PROFILES_JSON (%s); using env default profile.", exc)
            return _env_default_profile()
        raise
    if profile_id is None or not str(profile_id).strip():
        return next((p for p in profiles if p.default), profiles[0])
    clean = str(profile_id).strip()
    matched = next((p for p in profiles if p.id == clean), None)
    if matched is None:
        allowed = ", ".join(p.id for p in profiles)
        raise ValueError(f"Unknown model_profile_id '{clean}'. Allowed profiles: {allowed}")
    return matched
