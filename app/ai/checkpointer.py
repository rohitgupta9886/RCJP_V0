from __future__ import annotations

from typing import Any, AsyncIterator, Callable, Iterator, Optional, Sequence

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
)
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.ai import AICheckpoint, AICheckpointWrite


class SQLAlchemyCheckpointSaver(BaseCheckpointSaver[str]):
    """
    Production-compatible LangGraph checkpointer backed by SQLAlchemy (PostgreSQL / SQLite).
    Persists thread checkpoints and intermediate writes across process restarts and human-in-the-loop interrupts.
    """

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._session_factory = session_factory

    def _loads(self, type_str: str, blob: bytes) -> Any:
        return self.serde.loads_typed((type_str, blob))

    def _dumps(self, value: Any) -> tuple[str, bytes]:
        return self.serde.dumps_typed(value)

    def _row_to_tuple(self, db: Session, row: AICheckpoint) -> CheckpointTuple:
        checkpoint = self._loads(row.checkpoint_type, row.checkpoint_blob)
        metadata = self._loads(row.checkpoint_type, row.metadata_blob)
        cfg: RunnableConfig = {
            "configurable": {
                "thread_id": row.thread_id,
                "checkpoint_ns": row.checkpoint_ns,
                "checkpoint_id": row.checkpoint_id,
            }
        }
        parent_cfg: Optional[RunnableConfig] = None
        if row.parent_checkpoint_id:
            parent_cfg = {
                "configurable": {
                    "thread_id": row.thread_id,
                    "checkpoint_ns": row.checkpoint_ns,
                    "checkpoint_id": row.parent_checkpoint_id,
                }
            }
        writes_rows = (
            db.query(AICheckpointWrite)
            .filter(
                AICheckpointWrite.thread_id == row.thread_id,
                AICheckpointWrite.checkpoint_ns == row.checkpoint_ns,
                AICheckpointWrite.checkpoint_id == row.checkpoint_id,
            )
            .order_by(AICheckpointWrite.idx.asc())
            .all()
        )
        pending_writes = [
            (w.task_id, w.channel, self._loads(w.value_type, w.value_blob)) for w in writes_rows
        ]
        return CheckpointTuple(
            config=cfg,
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=parent_cfg,
            pending_writes=pending_writes,
        )

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        conf = config.get("configurable", {})
        thread_id = str(conf.get("thread_id", ""))
        checkpoint_ns = str(conf.get("checkpoint_ns", ""))
        checkpoint_id = get_checkpoint_id(config)
        if not thread_id:
            return None

        db = self._session_factory()
        try:
            q = db.query(AICheckpoint).filter(
                AICheckpoint.thread_id == thread_id,
                AICheckpoint.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                q = q.filter(AICheckpoint.checkpoint_id == checkpoint_id)
            else:
                q = q.order_by(AICheckpoint.id.desc())
            row = q.first()
            return self._row_to_tuple(db, row) if row else None
        finally:
            db.close()

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        db = self._session_factory()
        try:
            q = db.query(AICheckpoint)
            if config:
                conf = config.get("configurable", {})
                if conf.get("thread_id"):
                    q = q.filter(AICheckpoint.thread_id == str(conf["thread_id"]))
                if "checkpoint_ns" in conf:
                    q = q.filter(AICheckpoint.checkpoint_ns == str(conf["checkpoint_ns"]))
                if cid := get_checkpoint_id(config):
                    q = q.filter(AICheckpoint.checkpoint_id == cid)
            if before and (before_id := get_checkpoint_id(before)):
                before_row = db.query(AICheckpoint.id).filter(AICheckpoint.checkpoint_id == before_id).first()
                if before_row:
                    q = q.filter(AICheckpoint.id < before_row[0])
            q = q.order_by(AICheckpoint.id.desc())
            if limit is not None:
                q = q.limit(max(1, limit))
            rows = q.all()
            for row in rows:
                tup = self._row_to_tuple(db, row)
                if filter and any(tup.metadata.get(k) != v for k, v in filter.items()):
                    continue
                yield tup
        finally:
            db.close()

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        conf = config.get("configurable", {})
        thread_id = str(conf["thread_id"])
        checkpoint_ns = str(conf.get("checkpoint_ns", ""))
        checkpoint_id = str(checkpoint["id"])
        parent_id = conf.get("checkpoint_id")

        ckpt_type, ckpt_blob = self._dumps(checkpoint)
        meta_type, meta_blob = self._dumps(metadata)
        # Ensure consistent serde type tag
        _ = meta_type

        db = self._session_factory()
        try:
            existing = (
                db.query(AICheckpoint)
                .filter(
                    AICheckpoint.thread_id == thread_id,
                    AICheckpoint.checkpoint_ns == checkpoint_ns,
                    AICheckpoint.checkpoint_id == checkpoint_id,
                )
                .first()
            )
            if existing:
                existing.checkpoint_type = ckpt_type
                existing.checkpoint_blob = ckpt_blob
                existing.metadata_blob = meta_blob
            else:
                db.add(
                    AICheckpoint(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        parent_checkpoint_id=str(parent_id) if parent_id else None,
                        checkpoint_type=ckpt_type,
                        checkpoint_blob=ckpt_blob,
                        metadata_blob=meta_blob,
                    )
                )
            db.commit()
        finally:
            db.close()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        conf = config.get("configurable", {})
        thread_id = str(conf["thread_id"])
        checkpoint_ns = str(conf.get("checkpoint_ns", ""))
        checkpoint_id = str(conf["checkpoint_id"])

        db = self._session_factory()
        try:
            for idx, (channel, value) in enumerate(writes):
                vtype, vblob = self._dumps(value)
                existing = (
                    db.query(AICheckpointWrite)
                    .filter(
                        AICheckpointWrite.thread_id == thread_id,
                        AICheckpointWrite.checkpoint_ns == checkpoint_ns,
                        AICheckpointWrite.checkpoint_id == checkpoint_id,
                        AICheckpointWrite.task_id == task_id,
                        AICheckpointWrite.idx == idx,
                    )
                    .first()
                )
                if not existing:
                    db.add(
                        AICheckpointWrite(
                            thread_id=thread_id,
                            checkpoint_ns=checkpoint_ns,
                            checkpoint_id=checkpoint_id,
                            task_id=task_id,
                            idx=idx,
                            channel=str(channel),
                            value_type=vtype,
                            value_blob=vblob,
                        )
                    )
            db.commit()
        finally:
            db.close()

    def delete_thread(self, thread_id: str) -> None:
        db = self._session_factory()
        try:
            db.query(AICheckpointWrite).filter(AICheckpointWrite.thread_id == thread_id).delete()
            db.query(AICheckpoint).filter(AICheckpoint.thread_id == thread_id).delete()
            db.commit()
        finally:
            db.close()

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        return self.get_tuple(config)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        self.put_writes(config, writes, task_id, task_path=task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        self.delete_thread(thread_id)
