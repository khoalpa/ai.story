"""Per-user project history, independent of the Studio installation."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

_lock = Lock()


def history_file() -> Path:
    base = os.getenv("LOCALAPPDATA") or os.getenv("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "AIStoryStudio" / "recent_projects.json"


def recent_projects() -> list[Path]:
    try:
        data = json.loads(history_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("version") != 1:
        return []
    entries = data.get("recent_projects")
    if not isinstance(entries, list):
        return []
    result = []
    for entry in entries:
        if not isinstance(entry, str) or not Path(entry).is_absolute():
            continue
        try:
            path = Path(entry).resolve()
            if path.is_dir() and path not in result:
                result.append(path)
        except (OSError, RuntimeError, ValueError):
            continue
        if len(result) == 3:
            break
    return result


def remember_project(path: Path) -> None:
    with _lock:
        paths = [path] + [old for old in recent_projects() if old != path]
        data = {"version": 1, "recent_projects": list(map(str, paths[:3]))}
        target = history_file()
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            pending = Path(temp.name)
        try:
            pending.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
