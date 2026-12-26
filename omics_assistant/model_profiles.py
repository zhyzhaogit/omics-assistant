"""Server-owned Omics Assistant model selection.

Adapted from the workbench's biomni/model_profiles.py (6dce430) for the
independent runtime. Apache-2.0. See NOTICE and LICENSE.
"""

import json
import math
import os
import re
from dataclasses import dataclass, field, replace
from typing import Any

from .llm_config import ALLOWED_SOURCES, SourceType, detect_llm_source


@dataclass(frozen=True, slots=True)
class ModelProfile:
    id: str
    label: str
    model: str
    source: SourceType
    description: str = ""
    default: bool = False
    temperature: float | None = None
    base_url: str | None = field(default=None, repr=False)
    api_key: str | None = field(default=None, repr=False)
    _missing_setting: str | None = field(default=None, repr=False)

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "provider": self.source,
            "model": self.model,
            "description": self.description,
            "default": self.default,
        }


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _setting(entry: dict, name: str) -> str | None:
    variable = _text(entry.get(f"{name}_env"))
    return _text(entry.get(name)) or (variable and _text(os.getenv(variable))) or None


def _profile(entry: dict, profile_id: str, model: str) -> ModelProfile:
    endpoint = _setting(entry, "base_url")
    key = _setting(entry, "api_key")
    missing = None
    if not endpoint and _text(entry.get("base_url_env")):
        missing = "base_url_env"
    elif not key and _text(entry.get("api_key_env")):
        missing = "api_key_env"
    default_endpoint = _text(os.getenv("BIOMNI_CUSTOM_BASE_URL")) or None
    provider = _text(entry.get("source") or entry.get("provider") or os.getenv("BIOMNI_SOURCE"))
    if provider not in ALLOWED_SOURCES:
        try:
            provider = detect_llm_source(model, base_url=endpoint or default_endpoint)
        except ValueError:
            provider = "OpenAI"
    if provider == "Custom":
        endpoint = endpoint or default_endpoint
        if endpoint and endpoint == default_endpoint and not missing:
            key = key or os.getenv("BIOMNI_CUSTOM_API_KEY")
    try:
        temperature = float(entry.get("temperature"))
    except (TypeError, ValueError, OverflowError):
        temperature = None
    return ModelProfile(
        id=profile_id,
        label=_text(entry.get("label")) or profile_id,
        model=model,
        source=provider,
        default=entry.get("default") is True,
        description=_text(entry.get("description")),
        temperature=temperature if temperature is not None and math.isfinite(temperature) else None,
        base_url=endpoint,
        api_key=key,
        _missing_setting=missing,
    )


def _default_profile() -> ModelProfile:
    model = _text(os.getenv("BIOMNI_LLM_MODEL")) or _text(os.getenv("BIOMNI_LLM")) or "gpt-4o"
    return _profile(
        {"label": "Standard", "description": "Primary configured reasoning model", "default": True}, "default", model
    )


def load_model_profiles() -> list[ModelProfile]:
    raw = os.getenv("BIOMNI_MODEL_PROFILES_JSON", "").strip()
    if not raw:
        return [_default_profile()]
    try:
        entries = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("BIOMNI_MODEL_PROFILES_JSON must be a valid JSON array") from exc
    if not isinstance(entries, list):
        return [_default_profile()]

    profiles: dict[str, ModelProfile] = {}
    default_id = None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        pid = _text(entry.get("id"))
        model = _text(entry.get("model"))
        if not model or pid in profiles or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", pid):
            continue
        profile = _profile(entry, pid, model)
        if profile.default:
            default_id = default_id or pid
        profiles[pid] = profile

    if not profiles:
        return [_default_profile()]
    default_id = default_id or next(iter(profiles))
    return [replace(profile, default=profile.id == default_id) for profile in profiles.values()]


def public_model_profiles() -> list[dict[str, Any]]:
    try:
        profiles = load_model_profiles()
    except ValueError:
        profiles = [_default_profile()]
    return [profile.public_dict() for profile in profiles]


def resolve_model_profile(profile_id: str | None) -> ModelProfile:
    requested = (profile_id or "").strip()
    try:
        profiles = load_model_profiles()
    except ValueError:
        if requested in ("", "default"):
            return _default_profile()
        raise
    for profile in profiles:
        if profile.id == requested or (not requested and profile.default):
            if profile._missing_setting:
                raise ValueError(f"Model profile '{profile.id}' requires a configured {profile._missing_setting}")
            return profile
    allowed = ", ".join(profile.id for profile in profiles)
    raise ValueError(f"Unknown model_profile_id '{requested}'. Allowed profiles: {allowed}")
