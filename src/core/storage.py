"""Shared JSON persistence and validated artifact loading helpers."""

import json
from pathlib import Path
from typing import Any, Callable, TypeVar

from src.core.exceptions import CostOptimizerError, LLMResponseError

T = TypeVar("T")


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
