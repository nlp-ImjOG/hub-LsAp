"""会话归档：每次对话写入 data/<session_id>/messages.jsonl。"""
import json
import re
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SESSION_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_LOCK = threading.RLock()


def new_session_id() -> str:
    """生成 32 位十六进制会话 ID，便于校验归档路径。"""
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def archive_root(data_dir: str) -> Path:
    """把配置里的相对目录解析到项目根，保证与启动位置无关。"""
    path = Path(data_dir or "./data").expanduser()
    return path if path.is_absolute() else PROJECT_ROOT / path


class SessionArchive:
    """单个会话的 JSONL 归档，所有文件名都在本会话目录内。"""

    def __init__(self, root: Path, session_id: str):
        session_id = str(session_id or "")
        if not SESSION_ID_RE.fullmatch(session_id):
            raise ValueError("invalid session id")
        self.id = session_id
        self.dir = root / session_id

    def exists(self) -> bool:
        return self.dir.is_dir()

    def append(self, *, role: str, text: str, category: str = "", agent: str = "", latency_ms: int = 0) -> None:
        """追加一条消息；先写临时文件再替换，避免读到半行。"""
        record = {
            "ts": now_iso(),
            "role": role,
            "text": text,
            "category": category,
            "agent": agent,
            "latency_ms": latency_ms,
        }
        with _LOCK:
            self.dir.mkdir(parents=True, exist_ok=True)
            path = self.dir / "messages.jsonl"
            with path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    def messages(self) -> list[dict]:
        """读取全部消息；坏行跳过，不影响后续对话。"""
        path = self.dir / "messages.jsonl"
        if not path.is_file():
            return []
        items = []
        with _LOCK:
            with path.open("r", encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    try:
                        items.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return items


def list_sessions(root: Path, limit: int = 100) -> list[dict]:
    """列出最近更新的会话，按最后写入时间倒序。"""
    if not root.is_dir():
        return []
    items = []
    for path in root.iterdir():
        if not path.is_dir() or not SESSION_ID_RE.fullmatch(path.name):
            continue
        archive = SessionArchive(root, path.name)
        messages = archive.messages()
        if not messages:
            continue
        last = messages[-1]
        items.append({
            "session_id": path.name,
            "updated_at": last.get("ts") or "",
            "message_count": len(messages),
            "last_message": str(last.get("text") or "")[:60],
        })
    items.sort(key=lambda item: item["updated_at"], reverse=True)
    return items[:limit]
