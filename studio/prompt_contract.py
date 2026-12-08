"""Runtime projection of the latest canonical authoring prompt.

The prompt remains the normative source.  This module extracts the small,
deterministic subset that repository tooling can actually verify.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Mapping

PROMPT_FILENAME = re.compile(r"^story_prompt_v(\d+)\.(\d+)\.(\d+)\.txt$", re.IGNORECASE)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROMPTS_DIRECTORY = PROJECT_ROOT / "prompts"
PROMPTS_DIRECTORY_ENV = "AI_STUDIO_PROMPTS_DIR"
PROMPT_FILE_ENV = "AI_STUDIO_PROMPT_FILE"


def _filename_version(path: Path) -> tuple[int, int, int] | None:
    match = PROMPT_FILENAME.match(path.name)
    return tuple(int(part) for part in match.groups()) if match else None  # type: ignore[return-value]


def _available_prompt_paths(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted((
        path for path in directory.iterdir()
        if path.is_file()
        if _filename_version(path) is not None
    ), key=lambda path: (_version(path), path.name))


CURRENT_PROMPT_VERSION = (1, 1, 1)
CURRENT_PROMPT_FILENAME = "story_prompt_v1.1.1.txt"
SUPPORTED_PROMPT_VERSIONS = (CURRENT_PROMPT_VERSION,)
SUPPORTED_PROMPT_FILENAMES = tuple(
    f"story_prompt_v{'.'.join(map(str, version))}.txt" for version in SUPPORTED_PROMPT_VERSIONS
)
# Compatibility aliases retained for callers that mean "the active prompt".
SUPPORTED_PROMPT_VERSION = CURRENT_PROMPT_VERSION
SUPPORTED_PROMPT_FILENAME = CURRENT_PROMPT_FILENAME


@dataclass(frozen=True)
class PromptContract:
    path: Path
    version: tuple[int, int, int]
    sha256: str
    image_basenames: tuple[str, ...]
    landscape_size: tuple[int, int]
    portrait_size: tuple[int, int]
    story_validation_schema_version: str
    package_quality_schema_version: str
    series_anchor_schema_version: str
    story_quality_commitment_schema_version: str
    environment_whitelist: tuple[str, ...]
    workflow_manifest_schema_version: str | None = None
    workflow_package_stages: tuple[str, ...] = ()
    workflow_package_purposes: tuple[str, ...] = ()
    workflow_operation_modes: tuple[str, ...] = ()
    workflow_mutation_statuses: tuple[str, ...] = ()
    video_prompt_schema_version: str | None = None
    story_schema_version: str | None = None
    video_prompt_file_name: str = "video_prompts.json"
    video_prompt_derivative_targets: tuple[str, ...] = ()
    video_aspect_ratios: tuple[str, ...] = ()
    video_coverage_modes: tuple[str, ...] = ()
    video_clip_durations: tuple[int, ...] = ()
    video_audio_modes: tuple[str, ...] = ()
    video_continuity_modes: tuple[str, ...] = ()
    video_generation_modes: tuple[str, ...] = ()
    video_prompt_languages: tuple[str, ...] = ()
    video_capability_statuses: tuple[str, ...] = ()
    video_transition_types: tuple[str, ...] = ()
    video_prompt_default_config: Mapping[str, Any] | None = None
    video_prompt_target_word_min: int = 90
    video_prompt_target_word_max: int = 180
    video_prompt_hard_max_words: int = 240
    video_audio_prompt_hard_max_words: int = 60
    video_avoid_item_max_count: int = 12
    video_max_character_references_per_clip: int = 3
    artifact_path_format_registry: Mapping[str, Any] | None = None
    current_public_schema_registry: Mapping[str, Any] | None = None
    current_enum_registry: Mapping[str, Any] | None = None
    current_config_registry: Mapping[str, Any] | None = None
    character_pack_version: str | None = None
    supports_character_image_pack: bool = False
    image_prompt_version: str | None = None
    image_prompt_file_name: str = "image_prompts.json"

    @property
    def version_label(self) -> str:
        return ".".join(str(part) for part in self.version)


def _version(path: Path) -> tuple[int, int, int]:
    match = PROMPT_FILENAME.match(path.name)
    if match is None:
        raise ValueError(f"Tên prompt không hợp lệ: {path.name}")
    return tuple(int(part) for part in match.groups())  # type: ignore[return-value]


def prompt_version_tuple(value: object) -> tuple[int, int, int] | None:
    """Parse a semantic prompt label without accepting malformed values."""
    normalized = normalize_prompt_version_label(value)
    if normalized is None:
        return None
    parts = normalized.split(".")
    return tuple(int(part) for part in parts)  # type: ignore[return-value]


def normalize_prompt_version_label(value: object) -> str | None:
    """Return canonical ``X.Y.Z``, accepting a legacy leading ``v`` marker."""
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if candidate[:1].lower() == "v":
        candidate = candidate[1:]
    parts = candidate.split(".")
    return candidate if len(parts) == 3 and all(part.isdigit() for part in parts) else None


def is_v5_prompt_version(value: object) -> bool:
    version = prompt_version_tuple(value)
    return version is not None and version >= (5, 0, 0)


def uses_image_prompt_v11(value: object) -> bool:
    version = prompt_version_tuple(value)
    return version is not None and version >= (5, 2, 0)


def uses_unrestricted_image_prompt_encoding(value: object) -> bool:
    """Return whether the prompt revision removed the T5-512 encoding gate."""
    version = prompt_version_tuple(value)
    return version is not None and version >= (5, 2, 2)


def discover_canonical_prompts(directory: Path = DEFAULT_PROMPTS_DIRECTORY) -> list[Path]:
    """Return every supported canonical prompt discovered in ``directory``."""
    if not directory.is_dir():
        return []
    return _available_prompt_paths(directory)


def prompt_directories() -> tuple[Path, ...]:
    candidates: list[Path] = []
    configured = os.environ.get(PROMPTS_DIRECTORY_ENV, "").strip()
    if configured:
        candidates.append(Path(configured).expanduser())
    candidates.extend((Path.cwd() / "prompts", DEFAULT_PROMPTS_DIRECTORY,
                       Path(sys.prefix) / "share" / "ai-story" / "prompts"))
    unique: list[Path] = []
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved not in unique:
            unique.append(resolved)
    return tuple(unique)


def latest_prompt_path(
    directory: Path | None,
    discover: Callable[[Path], list[Path]],
    version: Callable[[Path], tuple[int, int, int]],
    load: Callable[[Path], object],
) -> Path | None:
    directories = (directory,) if directory is not None else prompt_directories()
    configured = os.environ.get(PROMPTS_DIRECTORY_ENV, "").strip()
    if directory is None and configured:
        preferred = discover(directories[0])
    else:
        preferred = []
    candidates = sorted(
        (path for root in directories for path in discover(root)),
        key=version,
        reverse=True,
    )
    if not (preferred or candidates):
        return None
    path = max(preferred, key=version) if preferred else candidates[0]
    try:
        load(path)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Incompatible prompt {path}: {exc}") from exc
    return path


def canonical_prompt_path(directory: Path | None = None) -> Path:
    if directory is None:
        configured_file = os.environ.get(PROMPT_FILE_ENV, "").strip()
        if configured_file:
            path = Path(configured_file).expanduser().resolve()
            if not path.is_file():
                raise FileNotFoundError(f"Không tìm thấy tệp prompt đã chọn: {path}")
            load_prompt_contract(path)
            return path
    directories = (directory,) if directory is not None else prompt_directories()
    latest = latest_prompt_path(directory, discover_canonical_prompts, _version, load_prompt_contract)
    if latest is not None:
        return latest
    searched = ", ".join(str(item) for item in directories)
    raise FileNotFoundError(
        f"Không tìm thấy story_prompt_v*.*.*.txt trong: {searched}. "
        f"Có thể đặt {PROMPTS_DIRECTORY_ENV}."
    )


def prompt_contract_for_version(version_label: str, *, directory: Path | None = None) -> PromptContract:
    """Load an explicitly supported prompt contract without upgrading it."""
    normalized = normalize_prompt_version_label(version_label)
    if normalized is None:
        raise ValueError(f"Phiên bản prompt không hợp lệ: {version_label!r}")
    version_label = normalized
    filename = f"story_prompt_v{version_label}.txt"
    if directory is not None:
        return load_prompt_contract(directory / filename)
    for candidate in prompt_directories():
        path = candidate / filename
        try:
            return load_prompt_contract(path)
        except FileNotFoundError:
            continue
    raise ValueError(f"Story prompt contract is unavailable: {filename}")


def load_prompt_contract(path: Path | None = None) -> PromptContract:
    resolved = (path or canonical_prompt_path()).resolve()
    version = _version(resolved)
    raw = resolved.read_bytes()
    text = raw.decode("utf-8-sig")
    version_label = ".".join(map(str, version))
    if not text.startswith(f"CHATGPT AUDIO STORY PACKAGE — v{version_label}"):
        raise ValueError(f"Nội dung prompt không phải hợp đồng v{version_label}")
    from studio.unified_package import prompt_schema_registry

    schemas = prompt_schema_registry(raw, "STORY")
    workflow_schema_version = schemas["package.json"]["properties"]["schema_version"]["const"]
    basenames = (
        "cover.png", "greeting.png", "opening.png", "introduction.png",
        "development.png", "climax.png", "falling.png", "ending.png",
        "farewell.png", "outro.png",
    )
    return PromptContract(
        path=resolved, version=version,
        sha256=hashlib.sha256(raw).hexdigest(), image_basenames=basenames,
        landscape_size=(0, 0), portrait_size=(0, 0),
        story_validation_schema_version=workflow_schema_version,
        package_quality_schema_version="4.1.3",
        series_anchor_schema_version="4.1.3",
        story_quality_commitment_schema_version="4.1.3",
        environment_whitelist=(
            "GREETING", "OPENING", "INTRODUCTION", "DEVELOPMENT",
            "CLIMAX", "FALLING", "ENDING", "FAREWELL",
        ),
        workflow_manifest_schema_version=workflow_schema_version,
        workflow_package_stages=("STAGE1", "STAGE2", "STAGE3"),
        workflow_package_purposes=(), workflow_operation_modes=(),
        workflow_mutation_statuses=(), video_prompt_schema_version="4.1.3",
        story_schema_version="4.1.3", video_prompt_file_name="video_prompts.json",
        video_prompt_derivative_targets=(), video_aspect_ratios=("16:9", "9:16"),
        video_coverage_modes=("KEY_SCENES", "FULL_STORY"),
        video_clip_durations=(), video_audio_modes=(), video_continuity_modes=(),
        video_generation_modes=(), video_prompt_languages=(),
        video_capability_statuses=(), video_transition_types=(),
        video_prompt_default_config=MappingProxyType({}),
        artifact_path_format_registry=MappingProxyType({}),
        current_public_schema_registry=MappingProxyType({}),
        current_enum_registry=MappingProxyType({}),
        current_config_registry=MappingProxyType({}),
        character_pack_version=None,
        supports_character_image_pack=False,
        image_prompt_version=None,
    )


__all__ = [
    "CURRENT_PROMPT_FILENAME", "CURRENT_PROMPT_VERSION", "DEFAULT_PROMPTS_DIRECTORY", "PROJECT_ROOT",
    "PROMPT_FILE_ENV", "SUPPORTED_PROMPT_FILENAME", "SUPPORTED_PROMPT_FILENAMES",
    "SUPPORTED_PROMPT_VERSION", "SUPPORTED_PROMPT_VERSIONS", "PromptContract", "canonical_prompt_path",
    "discover_canonical_prompts", "is_v5_prompt_version", "load_prompt_contract", "normalize_prompt_version_label", "prompt_contract_for_version",
    "prompt_directories", "prompt_version_tuple", "uses_image_prompt_v11", "uses_unrestricted_image_prompt_encoding",
]
