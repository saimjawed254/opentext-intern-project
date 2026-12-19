"""Shared JSON persistence, artifact discovery, and validated loading helpers."""

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any, Callable, TypeVar

from src.core.config import Settings
from src.core.exceptions import CostOptimizerError, LLMResponseError

T = TypeVar("T")
_TIMESTAMP_SUFFIX_RE = re.compile(r"_(\d{8})-(\d{6})(?:-\d+)?$")


@dataclass(frozen=True)
class SavedProject:
    """Summary metadata for a saved project workspace under `data/`."""

    name: str
    folder: Path
    settings: Settings
    state: str
    created_label: str
    updated_at: float


def write_json(payload: Any, output_path: Path) -> Path:
    """Serialize `payload` as formatted UTF-8 JSON, creating parent directories if needed."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False)
    output_path.write_text(serialized + "\n", encoding="utf-8")
    return output_path


def load_validated_json(
    file_path: Path,
    validator: Callable[[Any], T],
    error_cls: type[CostOptimizerError],
    label: str,
    missing_hint: str,
) -> T:
    """Read a JSON artifact from disk, validate it, and wrap errors in `error_cls`."""
    if not file_path.is_file():
        raise error_cls(f"{label} not found at {file_path}. {missing_hint}")

    try:
        raw_data = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise error_cls(f"{label} is not valid JSON ({file_path}): {exc.msg}.") from exc

    try:
        return validator(raw_data)
    except LLMResponseError as exc:
        raise error_cls(f"Saved {label.lower()} is invalid: {exc}") from exc


def detect_session_state(settings: Settings) -> str:
    """Detect the furthest completed pipeline stage in `settings.data_dir`."""
    if not settings.project_profile_path.is_file():
        return "empty"
    if not settings.mock_billing_path.is_file():
        return "profile_ready"
    if not settings.cost_report_path.is_file():
        return "billing_ready"
    return "report_ready"


def make_project_dir_name(project_name: str, now: datetime | None = None) -> str:
    """Build a filesystem-safe `<project-slug>_<YYYYMMDD-HHMMSS>` directory name."""
    slug = re.sub(r"[^a-z0-9]+", "-", project_name.strip().lower()).strip("-")
    slug = slug[:40].strip("-") or "project"
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return f"{slug}_{stamp}"


def allocate_project_dir(
    base_data_dir: Path,
    project_name: str,
    now: datetime | None = None,
) -> Path:
    """Allocate a unique timestamped directory inside `base_data_dir`."""
    base_name = make_project_dir_name(project_name, now=now)
    candidate = base_data_dir / base_name
    suffix = 2
    while candidate.exists():
        candidate = base_data_dir / f"{base_name}-{suffix}"
        suffix += 1
    return candidate


def _extract_timestamp_label(project_dir: Path, mtime: float) -> str:
    match = _TIMESTAMP_SUFFIX_RE.search(project_dir.name)
    if match:
        date_part, time_part = match.groups()
        return (
            f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:8]} "
            f"{time_part[:2]}:{time_part[2:4]}"
        )
    return datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M")


def _read_saved_project(project_settings: Settings) -> SavedProject | None:
    profile_path = project_settings.project_profile_path
    if not profile_path.is_file():
        return None
    try:
        raw = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    raw_name = raw.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else project_settings.data_dir.name

    state = detect_session_state(project_settings)
    artifact_paths = [
        p
        for p in (
            project_settings.project_profile_path,
            project_settings.mock_billing_path,
            project_settings.cost_report_path,
            project_settings.report_html_path,
        )
        if p.is_file()
    ]
    updated_at = max(p.stat().st_mtime for p in artifact_paths)
    return SavedProject(
        name=name,
        folder=project_settings.data_dir,
        settings=project_settings,
        state=state,
        created_label=_extract_timestamp_label(project_settings.data_dir, updated_at),
        updated_at=updated_at,
    )


def discover_saved_projects(base_settings: Settings) -> list[SavedProject]:
    """Return all saved project workspaces inside `base_settings.data_dir`, newest first."""
    root = base_settings.data_dir
    if not root.is_dir():
        return []

    projects: list[SavedProject] = []
    for entry in root.iterdir():
        if entry.is_dir():
            saved = _read_saved_project(base_settings.with_data_dir(entry))
            if saved is not None:
                projects.append(saved)

    # Also support legacy flat files directly in `data/` if present.
    legacy = _read_saved_project(base_settings)
    if legacy is not None:
        projects.append(legacy)

    projects.sort(key=lambda item: item.updated_at, reverse=True)
    return projects
