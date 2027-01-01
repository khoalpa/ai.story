from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINTS = [
    ("render-audio", "help"),
    ("render-audio-gui", "missing-streamlit"),
    ("render-video", "help"),
    ("render-video-gui", "missing-streamlit"),
    ("ai-studio-gui", "missing-streamlit"),
]
ENTRYPOINT_MODULES = {
    "render-audio": "audio",
    "render-audio-gui": "audio.gui_entry",
    "render-video": "video",
    "render-video-gui": "video.gui_entry",
    "ai-studio-gui": "studio.gui_entry",
}


@dataclass
class StepResult:
    name: str
    command: list[str]
    returncode: int
    stdout: str
    stderr: str


class SmokeFailure(RuntimeError):
    pass


DEFAULT_TIMEOUT_SECONDS = 120


def offline_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.setdefault("PIP_DISABLE_PIP_VERSION_CHECK", "1")
    env.setdefault("PIP_NO_INPUT", "1")
    env.setdefault("PIP_DEFAULT_TIMEOUT", "15")
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if overrides:
        env.update(overrides)
    return env


def run(
    cmd: Sequence[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    expect: int | None = 0,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> StepResult:
    proc = subprocess.run(
        list(cmd),
        cwd=str(cwd) if cwd else None,
        env=offline_env(env),
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=timeout,
    )
    result = StepResult(
        name=Path(cmd[0]).name,
        command=list(cmd),
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )
    if expect is not None and proc.returncode != expect:
        raise SmokeFailure(
            f"Command failed with exit code {proc.returncode} (expected {expect}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return result


def build_wheel() -> Path:
    dist_dir = ROOT / "dist"
    dist_dir.mkdir(exist_ok=True)
    build_root = ROOT / "build"
    build_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="studio-wheel-", dir=build_root) as tmp:
        run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "--no-build-isolation",
             "--config-settings=--build-option=build",
             f"--config-settings=--build-option=--build-base={Path(tmp) / 'build'}",
             "-w", tmp], cwd=ROOT)
        wheels = list(Path(tmp).glob("*.whl"))
        if len(wheels) != 1:
            raise SmokeFailure(f"Expected one wheel in {tmp}")
        with zipfile.ZipFile(wheels[0]) as archive:
            for module in ("studio", "audio", "video"):
                for path in (ROOT / module).rglob("*.py"):
                    name = path.relative_to(ROOT).as_posix()
                    if archive.read(name) != path.read_bytes():
                        raise SmokeFailure(f"Stale module: {name}")
            for prompt in (ROOT / "prompts").glob("*_prompt_v*.txt"):
                prompt_name = next((n for n in archive.namelist() if n.endswith("/share/ai-story/prompts/" + prompt.name)), None)
                if not prompt_name or archive.read(prompt_name) != prompt.read_bytes():
                    raise SmokeFailure(f"Missing or stale prompt: {prompt.name}")
        return Path(shutil.copy2(wheels[0], dist_dir))


def venv_paths(venv_dir: Path) -> tuple[Path, Path]:
    if sys.platform.startswith("win"):
        bindir = venv_dir / "Scripts"
    else:
        bindir = venv_dir / "bin"
    return bindir / ("python.exe" if sys.platform.startswith("win") else "python"), bindir


def assert_help(command: Sequence[str], name: str, *, cwd: Path | None = None) -> None:
    result = run([*command, "--help"], expect=0, cwd=cwd)
    merged = (result.stdout + "\n" + result.stderr).lower()
    if "usage" not in merged and name not in merged:
        raise SmokeFailure(f"Help output for {name} does not look valid.\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")


def assert_missing_streamlit(command: Sequence[str], name: str, *, cwd: Path | None = None) -> None:
    result = run(command, expect=1, cwd=cwd)
    merged = (result.stdout + "\n" + result.stderr).lower()
    if "streamlit" not in merged and "missing dependency" not in merged:
        raise SmokeFailure(
            f"GUI launcher for {name} did not fail with expected missing-streamlit message.\n"
            f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
        )


def main() -> int:
    print("== Release smoke check ==")
    print(f"Workspace: {ROOT}")
    wheel = build_wheel()
    print(f"Built wheel: {wheel.name}")
    with tempfile.TemporaryDirectory(prefix="smoke-ai-studio-") as tmp:
        tmpdir = Path(tmp)
        venv_dir = tmpdir / "venv"
        run([sys.executable, "-m", "venv", str(venv_dir)])
        vpy, bindir = venv_paths(venv_dir)
        run([str(vpy), "-m", "pip", "install", "--no-deps", str(wheel)], timeout=180, cwd=tmpdir)
        installed = run([str(vpy), "-m", "pip", "show", "ai-studio"], expect=0, cwd=tmpdir)
        if wheel.stem.split("-")[0] not in installed.stdout.lower() and "name: ai-studio" not in installed.stdout.lower():
            raise SmokeFailure(f"Installed wheel metadata not found after install.\nSTDOUT:\n{installed.stdout}\nSTDERR:\n{installed.stderr}")
        print("[installed-wheel] pip show ai-studio OK")
        for entrypoint, mode in ENTRYPOINTS:
            cmd_path = bindir / (entrypoint + (".exe" if sys.platform.startswith("win") else ""))
            if not cmd_path.exists():
                raise SmokeFailure(f"Missing console script: {cmd_path}")
            command = (
                [str(vpy), "-m", ENTRYPOINT_MODULES[entrypoint]]
                if sys.platform.startswith("win")
                else [str(cmd_path)]
            )
            if mode == "help":
                assert_help(command, entrypoint, cwd=tmpdir)
                print(f"[{entrypoint}] --help OK")
            elif mode == "missing-streamlit":
                assert_missing_streamlit(command, entrypoint, cwd=tmpdir)
                print(f"[{entrypoint}] missing-streamlit path OK")
            else:
                raise SmokeFailure(f"Unknown smoke mode: {mode}")
    print("\nSmoke check completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
