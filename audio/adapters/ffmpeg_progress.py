from __future__ import annotations

import subprocess
import sys
from typing import Callable, Optional

from audio.logging_utils import finish_cli_progress, get_logger, render_cli_progress

logger = get_logger(__name__)

def _hhmmss_to_seconds(ts: str) -> float:
    ts = ts.strip()
    if not ts:
        return 0.0
    if "." in ts:
        hms, frac = ts.split(".", 1)
        frac_s = float("0." + "".join(ch for ch in frac if ch.isdigit()))
    else:
        hms, frac_s = ts, 0.0
    parts = hms.split(":")
    if len(parts) != 3:
        return 0.0
    h, m, s = parts
    return int(h) * 3600 + int(m) * 60 + int(s) + frac_s


def format_hms(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h > 0 else f"{m:d}:{s:02d}"


def run_ffmpeg_with_progress(cmd, total_seconds: float, label: str = "[FFMPEG]", progress_callback: Optional[Callable[[dict], None]] = None):
    total_seconds = max(0.001, float(total_seconds))
    is_tty = bool(getattr(sys.stdout, "isatty", lambda: False)())
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        universal_newlines=True,
    )
    last_pct = -1
    captured_tail = []
    last_len = 0

    def _render_progress_line(msg: str, endline: bool = False) -> None:
        nonlocal last_len
        rendered = render_cli_progress(label, msg) if is_tty else False
        if not rendered:
            if endline:
                logger.info(msg)
            return
        last_len = len(msg)
        if endline:
            finish_cli_progress()
            last_len = 0

    assert proc.stdout is not None
    for raw in proc.stdout:
        line = (raw or "").strip()
        if not line:
            continue
        captured_tail.append(line)
        if len(captured_tail) > 50:
            captured_tail.pop(0)
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == "out_time":
            out_sec = _hhmmss_to_seconds(v.strip())
            pct = int(min(100.0, (out_sec / total_seconds) * 100.0))
            if pct != last_pct:
                _render_progress_line(f"{label} {pct:3d}% ({format_hms(out_sec)})", endline=False)
                if progress_callback:
                    progress_callback({"label": label, "seconds": out_sec, "total_seconds": total_seconds, "percent": pct})
                last_pct = pct
        elif k.strip() == "progress" and v.strip() == "end":
            break

    rc = proc.wait()
    if rc != 0:
        if is_tty:
            _render_progress_line("", endline=True)
        tail = "\n".join(captured_tail[-20:])
        raise RuntimeError(f"ffmpeg error (rc={rc}). Last output:\n{tail}")
    _render_progress_line(f"{label} 100% ({format_hms(total_seconds)})", endline=True)
    if progress_callback:
        progress_callback({"label": label, "seconds": total_seconds, "total_seconds": total_seconds, "percent": 100})



