"""In-memory completion records of the gateway's live sessions."""

from __future__ import annotations

import base64
import hashlib
import mimetypes
import threading
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from polar.gateway.transform.images import parse_data_url
from polar.trajectory.models import CompletionRecord, CompletionSession


@dataclass(slots=True)
class _SessionState:
    session_id: str
    task_id: str
    created_at: str
    metadata: dict[str, Any]
    model_requested: str | None = None
    model_used: str | None = None
    api_type: str | None = None
    completions: list[CompletionRecord] = field(default_factory=list)


class SessionStore:
    """Thread-safe store of the gateway's live sessions, keyed by the session id agents use as API key."""

    def __init__(self, *, artifact_root: str | Path) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, _SessionState] = {}
        self._artifact_root = Path(artifact_root)

    def close(self) -> None:
        with self._lock:
            self._sessions.clear()

    def create_session(self, session_id: str, *, task_id: str, metadata: dict[str, Any]) -> None:
        metadata = dict(metadata)
        metadata.setdefault("session_id", session_id)
        metadata.setdefault("task_id", task_id)
        with self._lock:
            if session_id in self._sessions:
                raise ValueError(f"session {session_id} already exists")
            self._sessions[session_id] = _SessionState(
                session_id, task_id, created_at=datetime.now(UTC).isoformat(), metadata=metadata
            )

    def __contains__(self, session_id: str) -> bool:
        with self._lock:
            return session_id in self._sessions

    def save_message(
        self,
        session_id: str,
        request: dict[str, Any],
        response: dict[str, Any],
        *,
        original_request: dict[str, Any],
        model_requested: str | None,
        model_used: str | None,
        api_type: str,
    ) -> None:
        """Append one completion record; a session that ended while the call was in flight keeps nothing."""
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return
            task_id, metadata = state.task_id, dict(state.metadata)
        effective_model_used = model_used or request.get("model", "unknown")
        completion_id = f"msg_{uuid.uuid4().hex[:12]}"
        request = deepcopy(request)
        response = deepcopy(response)
        artifact_dir = None
        media_paths: list[str] = []

        # Store every image once per session and leave ordered path references in the record.
        for message in request.get("messages") or []:
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "image_url":
                    continue
                image_url = block.get("image_url")
                url = (
                    image_url
                    if isinstance(image_url, str)
                    else image_url.get("url")
                    if isinstance(image_url, dict)
                    else None
                )
                if not isinstance(url, str) or not url:
                    continue
                parsed = parse_data_url(url)
                if parsed is not None:
                    mime_type, encoded = parsed
                    data = base64.b64decode(encoded)
                    suffix = mimetypes.guess_extension(mime_type) or ".img"
                elif url.startswith(("http://", "https://")):
                    fetched = httpx.get(url, follow_redirects=True, timeout=30.0)
                    fetched.raise_for_status()
                    data = fetched.content
                    suffix = (
                        Path(urlparse(url).path).suffix
                        or mimetypes.guess_extension(fetched.headers.get("content-type", "").partition(";")[0])
                        or ".img"
                    )
                else:
                    source = Path(urlparse(url).path if url.startswith("file://") else url)
                    data = source.read_bytes()
                    suffix = source.suffix or ".img"

                if artifact_dir is None:
                    artifact_dir = self._artifact_root / f"task_{task_id}" / "sessions" / session_id / "artifacts"
                    artifact_dir.mkdir(parents=True, exist_ok=True)
                path = artifact_dir / f"media-{hashlib.sha256(data).hexdigest()[:16]}{suffix}"
                if not path.exists():
                    path.write_bytes(data)
                media_paths.append(str(path))
                stored_url = path.resolve().as_uri()
                if isinstance(image_url, str):
                    block["image_url"] = stored_url
                else:
                    image_url["url"] = stored_url

        record = CompletionRecord.model_validate(
            {
                "completion_id": completion_id,
                "timestamp": datetime.now(UTC).isoformat(),
                "request": request,
                "original_request": {} if media_paths else original_request,
                "response": response,
                "media_paths": media_paths,
                "metadata": metadata,
            }
        )

        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return
            state.model_requested = self._merge_field(state.model_requested, model_requested)
            state.model_used = self._merge_field(state.model_used, effective_model_used)
            state.api_type = self._merge_field(state.api_type, api_type)
            state.completions.append(record)

    def load_completion_session(self, session_id: str) -> CompletionSession:
        """Load the typed completion session from in-memory state."""
        with self._lock:
            state = self._sessions.get(session_id)
            if state is None:
                return CompletionSession(session_id=session_id)
            return CompletionSession.model_validate(
                {
                    "session_id": state.session_id,
                    "created_at": state.created_at,
                    "completion_count": len(state.completions),
                    "task_id": state.task_id,
                    "model_requested": state.model_requested,
                    "model_used": state.model_used,
                    "api_type": state.api_type,
                    "metadata": dict(state.metadata),
                    "completions": [completion.model_dump(mode="python") for completion in state.completions],
                }
            )

    def delete_session(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)

    @staticmethod
    def _merge_field(existing: Any, incoming: Any) -> Any:
        if incoming in (None, "", "unknown"):
            return existing
        if existing in (None, "", "unknown"):
            return incoming
        return existing
