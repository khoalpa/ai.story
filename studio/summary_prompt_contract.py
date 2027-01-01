"""Discovery and validation for summary authoring prompts."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from studio.prompt_contract import (
    DEFAULT_PROMPTS_DIRECTORY,
    latest_prompt_path,
    prompt_directories,
)

SUMMARY_PROMPT_FILENAME = re.compile(
    r"^summary_prompt_v(\d+)\.(\d+)\.(\d+)\.txt$", re.IGNORECASE
)


def _filename_version(path: Path) -> tuple[int, int, int] | None:
    match = SUMMARY_PROMPT_FILENAME.match(path.name)
    return tuple(int(part) for part in match.groups()) if match else None  # type: ignore[return-value]


def _available_summary_prompt_paths(directory: Path) -> list[Path]:
    """Return semantic Summary prompt versions available in ``directory``."""
    if not directory.is_dir():
        return []
    return sorted((
        path for path in directory.iterdir()
        if path.is_file()
        if _filename_version(path) is not None
    ), key=lambda path: (summary_prompt_version(path), path.name))


CURRENT_SUMMARY_PROMPT_VERSION = (1, 1, 7)
CURRENT_SUMMARY_PROMPT_FILENAME = (
    f"summary_prompt_v{'.'.join(map(str, CURRENT_SUMMARY_PROMPT_VERSION))}.txt"
)
SUPPORTED_SUMMARY_PROMPT_VERSIONS = tuple((1, 1, patch) for patch in range(1, 8))
SUPPORTED_SUMMARY_PROMPT_FILENAMES = tuple(
    f"summary_prompt_v{'.'.join(map(str, version))}.txt"
    for version in SUPPORTED_SUMMARY_PROMPT_VERSIONS
)


@dataclass(frozen=True)
class SummaryPromptContract:
    path: Path
    version: tuple[int, int, int]
    sha256: str
    summary_schema_version: str
    story_projection_schema_version: str = "4.1.3"
    plain_script_format_version: str = "1.1.0"
    default_image_mode: str = "SCENE"

    @property
    def version_label(self) -> str:
        return ".".join(map(str, self.version))


def summary_prompt_version(path: Path) -> tuple[int, int, int]:
    match = SUMMARY_PROMPT_FILENAME.match(path.name)
    if match is None:
        raise ValueError(f"Tên summary prompt không hợp lệ: {path.name}")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def discover_summary_prompts(
    directory: Path = DEFAULT_PROMPTS_DIRECTORY,
) -> list[Path]:
    """Discover Summary prompts in semantic-version order.

    A newly dropped ``summary_prompt_vX.Y.Z.txt`` is intentionally included
    without requiring an edit to a hard-coded support list.
    """
    return _available_summary_prompt_paths(directory)


def discover_available_summary_prompts() -> list[Path]:
    """Discover supported summary prompts across source and installed locations."""
    paths: list[Path] = []
    seen_names: set[str] = set()
    for directory in prompt_directories():
        for path in discover_summary_prompts(directory):
            if path.name not in seen_names:
                paths.append(path)
                seen_names.add(path.name)
    return paths


def load_summary_prompt_contract(path: Path) -> SummaryPromptContract:
    version = summary_prompt_version(path)
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(f"Summary prompt không phải UTF-8 hợp lệ: {exc}") from exc
    version_label = ".".join(map(str, version))
    header = text.partition("\n")[0].rstrip("\r")
    if header not in (
        f"CHATGPT SUMMARY & ANALYSIS PACKAGE \u2014 v{version_label}",
        f"CHATGPT SUMMARY & ANALYSIS PACKAGE - v{version_label}",
    ):
        raise ValueError(f"Nội dung không phải summary prompt v{version_label}.")
    required = (
        "content.json", "narration.txt", "visual_plan.json", "manifest.json",
        "render_plan.json", "media_review.json", "BEGIN_CANONICAL_SCHEMAS",
    )
    missing = [literal for literal in required if literal not in text]
    if missing:
        raise ValueError("Summary prompt thiếu contract bắt buộc: " + ", ".join(missing))
    from studio.unified_package import prompt_schema_registry

    schemas = prompt_schema_registry(raw, "SUMMARY")
    schema_version = schemas["package.json"]["properties"]["schema_version"]["const"]
    return SummaryPromptContract(
        path, version, hashlib.sha256(raw).hexdigest(), summary_schema_version=schema_version,
    )


def current_summary_prompt_path(
    directory: Path | None = None,
) -> Path:
    """Return the latest valid Summary prompt, honoring prompt-directory priority."""
    directories = (directory,) if directory is not None else prompt_directories()
    path = latest_prompt_path(
        directory, discover_summary_prompts, summary_prompt_version, load_summary_prompt_contract,
    )
    if path is not None:
        return path
    searched = ", ".join(str(item) for item in directories)
    raise FileNotFoundError(
        "Không tìm thấy Summary prompt hợp lệ summary_prompt_v*.*.*.txt trong: "
        + searched
    )


__all__ = [
    "CURRENT_SUMMARY_PROMPT_FILENAME",
    "CURRENT_SUMMARY_PROMPT_VERSION",
    "SUMMARY_PROMPT_FILENAME",
    "SUPPORTED_SUMMARY_PROMPT_FILENAMES",
    "SummaryPromptContract",
    "current_summary_prompt_path",
    "discover_available_summary_prompts",
    "discover_summary_prompts",
    "load_summary_prompt_contract",
    "summary_prompt_version",
]
