import json
import os
from datetime import datetime, timezone

from config import LOG_FILE


def _ensure_log_dir() -> None:
    log_dir = os.path.dirname(LOG_FILE)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)


def append_entry(entry: dict) -> None:
    _ensure_log_dir()
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    print(
        f"[LOGGED] {entry.get('event_type')} | "
        f"content_id={entry.get('content_id')} | "
        f"status={entry.get('status', entry.get('attribution'))}"
    )


def get_recent_log(limit: int = 50) -> list[dict]:
    if not os.path.exists(LOG_FILE):
        return []
    with open(LOG_FILE, encoding="utf-8") as f:
        lines = f.readlines()
    entries = []
    for line in lines[-limit:]:
        line = line.strip()
        if line:
            entries.append(json.loads(line))
    return entries


def get_all_entries() -> list[dict]:
    if not os.path.exists(LOG_FILE):
        return []
    entries = []
    with open(LOG_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def find_classification(content_id: str) -> dict | None:
    for entry in reversed(get_all_entries()):
        if entry.get("event_type") == "classification" and entry.get("content_id") == content_id:
            return entry
    return None


def has_appeal(content_id: str) -> bool:
    for entry in get_all_entries():
        if entry.get("event_type") == "appeal" and entry.get("content_id") == content_id:
            return True
    return False


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
