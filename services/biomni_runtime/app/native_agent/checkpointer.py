"""Zero-dependency stdlib sqlite3 LangGraph checkpointer for the native agent engine."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator, Sequence

    from langchain_core.runnables import RunnableConfig

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    type TEXT NOT NULL,
    checkpoint BLOB NOT NULL,
    metadata_type TEXT NOT NULL,
    metadata BLOB NOT NULL,
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);

CREATE TABLE IF NOT EXISTS checkpoint_blobs (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL,
    version TEXT NOT NULL,
    type TEXT NOT NULL,
    blob BLOB,
    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);

CREATE TABLE IF NOT EXISTS checkpoint_writes (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    channel TEXT NOT NULL,
    type TEXT NOT NULL,
    blob BLOB NOT NULL,
    task_path TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
"""


def _version_str(version: int | float | str) -> str:
    return str(version)


class SqliteCheckpointSaver(BaseCheckpointSaver[str]):
    """Thread-safe LangGraph checkpointer backed purely by stdlib ``sqlite3``.

    Supports ``:memory:`` for ephemeral/read-only container execution or an
    explicit file path (configured via ``BIOMNI_CHECKPOINT_DB_PATH``) for
    durable local checkpointing without adding ``langgraph-checkpoint-sqlite``.
    """

    def __init__(self, db_path: str | Path = ":memory:", *, serde: Any | None = None) -> None:
        super().__init__(serde=serde)
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        if self.db_path != ":memory:":
            parent = Path(self.db_path).parent
            parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        with self._lock:
            if self.db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.executescript(_SCHEMA_SQL)
            self._conn.commit()

    def get_next_version(self, current: str | None, channel: None) -> str:
        if current is None:
            current_v = 0
        elif isinstance(current, int):
            current_v = current
        else:
            current_v = int(str(current).split(".", 1)[0])
        next_v = current_v + 1
        return f"{next_v:032}.{abs(hash((channel, next_v))) % 10**16:016}"

    def _load_blobs(
        self,
        thread_id: str,
        checkpoint_ns: str,
        versions: ChannelVersions,
    ) -> dict[str, Any]:
        values: dict[str, Any] = {}
        for channel, version in versions.items():
            row = self._conn.execute(
                """
                SELECT type, blob FROM checkpoint_blobs
                WHERE thread_id = ? AND checkpoint_ns = ? AND channel = ? AND version = ?
                """,
                (thread_id, checkpoint_ns, channel, _version_str(version)),
            ).fetchone()
            if row is None:
                continue
            blob_type, blob_data = row
            if blob_type != "empty" and blob_data is not None:
                values[channel] = self.serde.loads_typed((blob_type, bytes(blob_data)))
        return values

    def _row_to_tuple(
        self,
        thread_id: str,
        checkpoint_ns: str,
        row: tuple[Any, ...],
        *,
        config_override: RunnableConfig | None = None,
    ) -> CheckpointTuple:
        checkpoint_id, parent_checkpoint_id, cp_type, cp_blob, meta_type, meta_blob = row
        checkpoint_data: Checkpoint = self.serde.loads_typed((cp_type, bytes(cp_blob)))
        metadata_data: CheckpointMetadata = self.serde.loads_typed((meta_type, bytes(meta_blob)))
        writes_rows = self._conn.execute(
            """
            SELECT task_id, channel, type, blob FROM checkpoint_writes
            WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
            ORDER BY task_id, idx
            """,
            (thread_id, checkpoint_ns, checkpoint_id),
        ).fetchall()
        pending_writes = [
            (task_id, channel, self.serde.loads_typed((w_type, bytes(w_blob))))
            for task_id, channel, w_type, w_blob in writes_rows
        ]
        resolved_config: RunnableConfig = config_override or {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }
        parent_config: RunnableConfig | None = (
            {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": parent_checkpoint_id,
                }
            }
            if parent_checkpoint_id
            else None
        )
        return CheckpointTuple(
            config=resolved_config,
            checkpoint={
                **checkpoint_data,
                "channel_values": self._load_blobs(
                    thread_id,
                    checkpoint_ns,
                    checkpoint_data["channel_versions"],
                ),
            },
            metadata=metadata_data,
            parent_config=parent_config,
            pending_writes=pending_writes,
        )

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config["configurable"]
        thread_id: str = configurable["thread_id"]
        checkpoint_ns: str = configurable.get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)
        with self._lock:
            if checkpoint_id:
                row = self._conn.execute(
                    """
                    SELECT checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata_type, metadata
                    FROM checkpoints
                    WHERE thread_id = ? AND checkpoint_ns = ? AND checkpoint_id = ?
                    """,
                    (thread_id, checkpoint_ns, checkpoint_id),
                ).fetchone()
                if row is None:
                    return None
                return self._row_to_tuple(thread_id, checkpoint_ns, row, config_override=config)
            row = self._conn.execute(
                """
                SELECT checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata_type, metadata
                FROM checkpoints
                WHERE thread_id = ? AND checkpoint_ns = ?
                ORDER BY checkpoint_id DESC
                LIMIT 1
                """,
                (thread_id, checkpoint_ns),
            ).fetchone()
            if row is None:
                return None
            return self._row_to_tuple(thread_id, checkpoint_ns, row)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        clauses: list[str] = []
        params: list[Any] = []
        if config is not None:
            configurable = config.get("configurable") or {}
            if "thread_id" in configurable:
                clauses.append("thread_id = ?")
                params.append(configurable["thread_id"])
            if "checkpoint_ns" in configurable:
                clauses.append("checkpoint_ns = ?")
                params.append(configurable["checkpoint_ns"])
            if checkpoint_id := get_checkpoint_id(config):
                clauses.append("checkpoint_id = ?")
                params.append(checkpoint_id)
        if before is not None and (before_id := get_checkpoint_id(before)):
            clauses.append("checkpoint_id < ?")
            params.append(before_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, "
            "type, checkpoint, metadata_type, metadata "
            f"FROM checkpoints {where} ORDER BY checkpoint_id DESC"
        )
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
            tuples: list[CheckpointTuple] = []
            for row in rows:
                thread_id, checkpoint_ns = row[0], row[1]
                cp_tuple = self._row_to_tuple(thread_id, checkpoint_ns, row[2:])
                if filter and not all(cp_tuple.metadata.get(k) == v for k, v in filter.items()):
                    continue
                tuples.append(cp_tuple)
                if limit is not None and len(tuples) >= limit:
                    break
        yield from tuples

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        cp_copy = checkpoint.copy()
        configurable = config["configurable"]
        thread_id: str = configurable["thread_id"]
        checkpoint_ns: str = configurable.get("checkpoint_ns", "")
        parent_checkpoint_id = configurable.get("checkpoint_id")
        values: dict[str, Any] = cp_copy.pop("channel_values")  # type: ignore[misc]
        cp_type, cp_blob = self.serde.dumps_typed(cp_copy)
        meta_type, meta_blob = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))
        with self._lock:
            for channel, version in new_versions.items():
                if channel in values:
                    b_type, b_data = self.serde.dumps_typed(values[channel])
                else:
                    b_type, b_data = "empty", b""
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO checkpoint_blobs (thread_id, checkpoint_ns, channel, version, type, blob)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (thread_id, checkpoint_ns, channel, _version_str(version), b_type, b_data),
                )
            self._conn.execute(
                """
                INSERT OR REPLACE INTO checkpoints
                (thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id, type, checkpoint, metadata_type, metadata)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id,
                    checkpoint_ns,
                    checkpoint["id"],
                    parent_checkpoint_id,
                    cp_type,
                    cp_blob,
                    meta_type,
                    meta_blob,
                ),
            )
            self._conn.commit()
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config["configurable"]
        thread_id: str = configurable["thread_id"]
        checkpoint_ns: str = configurable.get("checkpoint_ns", "")
        checkpoint_id: str = configurable["checkpoint_id"]
        with self._lock:
            for idx, (channel, value) in enumerate(writes):
                write_idx = WRITES_IDX_MAP.get(channel, idx)
                w_type, w_blob = self.serde.dumps_typed(value)
                verb = "REPLACE" if write_idx < 0 else "IGNORE"
                self._conn.execute(
                    f"""
                    INSERT OR {verb} INTO checkpoint_writes
                    (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel, type, blob, task_path)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (thread_id, checkpoint_ns, checkpoint_id, task_id, write_idx, channel, w_type, w_blob, task_path),
                )
            self._conn.commit()

    def delete_thread(self, thread_id: str) -> None:
        with self._lock:
            for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
                self._conn.execute(f"DELETE FROM {table} WHERE thread_id = ?", (thread_id,))
            self._conn.commit()

    def export_thread_snapshot(self, thread_id: str) -> dict[str, Any] | None:
        """Export a compact JSON-serializable summary suitable for fusion_api checkpoint_json."""
        cp_tuple = self.get_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
        if cp_tuple is None:
            return None
        messages = cp_tuple.checkpoint.get("channel_values", {}).get("messages") or []
        return {
            "thread_id": thread_id,
            "checkpoint_id": cp_tuple.checkpoint["id"],
            "message_count": len(messages) if isinstance(messages, list) else 0,
            "metadata": json.loads(json.dumps(cp_tuple.metadata, default=str)),
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        items = await asyncio.to_thread(lambda: list(self.list(config, filter=filter, before=before, limit=limit)))
        for item in items:
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)
