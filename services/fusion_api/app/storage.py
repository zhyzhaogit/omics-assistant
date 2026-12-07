"""Storage facade re-exporting modular domain repositories under services.fusion_api.app.db."""

from services.fusion_api.app.db import (
    FUSION_SCHEMA_VERSION,
    RUN_SNAPSHOT_KEYS,
    FusionStorage,
    MemoryFusionStorage,
    SQLiteFusionStorage,
    _closing_connection,
    _user_id_from_scope,
)

__all__ = [
    "FUSION_SCHEMA_VERSION",
    "RUN_SNAPSHOT_KEYS",
    "FusionStorage",
    "MemoryFusionStorage",
    "SQLiteFusionStorage",
    "_closing_connection",
    "_user_id_from_scope",
]
