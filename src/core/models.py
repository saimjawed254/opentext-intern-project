"""Validated data models for the AI-Powered Cloud Cost Optimizer."""

from dataclasses import asdict, dataclass
import math
import re
from typing import Any, Iterable

from src.core.exceptions import LLMResponseError

VALID_BUDGET_SOURCES = frozenset({"user_provided", "llm_estimated"})
REQUIRED_CLOUD_CATEGORIES = (
    "compute",
    "database",
    "storage",
    "networking",
    "monitoring",
)


def _require_non_empty_str(data: dict[str, Any], field_name: str) -> str:
    value = data.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise LLMResponseError(
            f"Invalid '{field_name}': expected a non-empty string, got {value!r}."
        )
    return value.strip()


def _parse_positive_budget(value: Any) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LLMResponseError(
            f"Invalid 'budget_inr_per_month': expected a positive number, got {value!r}."
        )
    if math.isnan(value) or math.isinf(value) or value <= 0:
        raise LLMResponseError(
            f"Invalid 'budget_inr_per_month': must be greater than 0, got {value!r}."
        )
    if float(value).is_integer():
        return int(value)
    return round(float(value), 2)


def _normalize_str_dict(
    data: dict[str, Any],
    field_name: str,
    required_keys: Iterable[str] = (),
) -> dict[str, str]:
    if field_name not in data:
        raise LLMResponseError(f"Missing required field '{field_name}' in LLM output.")

    raw_mapping = data[field_name]
    if not isinstance(raw_mapping, dict):
        raise LLMResponseError(
            f"Invalid '{field_name}': expected a JSON object, got {type(raw_mapping).__name__}."
        )

    normalized: dict[str, str] = {}
    for raw_key, raw_val in raw_mapping.items():
        if not isinstance(raw_key, str) or not raw_key.strip():
            raise LLMResponseError(
                f"Invalid '{field_name}' key {raw_key!r}: keys must be non-empty strings."
            )
        if not isinstance(raw_val, str) or not raw_val.strip():
            raise LLMResponseError(
                f"Invalid '{field_name}[{raw_key!r}]': values must be non-empty strings, got {raw_val!r}."
            )
        clean_key = re.sub(r"[\s\-]+", "_", raw_key.strip().lower())
        normalized[clean_key] = raw_val.strip()

    missing = [key for key in required_keys if key not in normalized]
    if missing:
        raise LLMResponseError(
            f"Missing required keys in '{field_name}': {', '.join(missing)}."
        )
    return normalized


def _normalize_nfrs(data: dict[str, Any]) -> list[str]:
    if "non_functional_requirements" not in data:
        raise LLMResponseError(
            "Missing required field 'non_functional_requirements' in LLM output."
        )

    raw_nfrs = data["non_functional_requirements"]
    if not isinstance(raw_nfrs, list):
        raise LLMResponseError(
            f"Invalid 'non_functional_requirements': expected a JSON list, got {type(raw_nfrs).__name__}."
        )

    cleaned: list[str] = []
    seen_lower: set[str] = set()
    for item in raw_nfrs:
        if not isinstance(item, str) or not item.strip():
            raise LLMResponseError(
                f"Invalid entry in 'non_functional_requirements': expected non-empty strings, got {item!r}."
            )
        text = item.strip()
        key = text.lower()
        if key not in seen_lower:
            seen_lower.add(key)
            cleaned.append(text)
    return cleaned


@dataclass(frozen=True)
class ProjectProfile:
    """Structured representation of a plain-English project description."""

    name: str
    budget_inr_per_month: int | float
    budget_source: str
    budget_note: str
    description: str
    tech_stack: dict[str, str]
    non_functional_requirements: list[str]
    scale_assumptions: dict[str, str]
    cloud_components: dict[str, str]

    @classmethod
    def from_dict(cls, data: Any) -> "ProjectProfile":
        """Validate and build a ProjectProfile from parsed LLM JSON output."""
        if not isinstance(data, dict):
            raise LLMResponseError(
                f"Expected a JSON object for project profile, got {type(data).__name__}."
            )

        name = _require_non_empty_str(data, "name")
        budget = _parse_positive_budget(data.get("budget_inr_per_month"))

        budget_source = _require_non_empty_str(data, "budget_source")
        if budget_source not in VALID_BUDGET_SOURCES:
            raise LLMResponseError(
                f"Invalid 'budget_source': expected one of {sorted(VALID_BUDGET_SOURCES)}, "
                f"got {budget_source!r}."
            )

        budget_note = _require_non_empty_str(data, "budget_note")
        description = _require_non_empty_str(data, "description")
        tech_stack = _normalize_str_dict(data, "tech_stack")
        nfrs = _normalize_nfrs(data)
        scale_assumptions = _normalize_str_dict(
            data,
            "scale_assumptions",
            required_keys=("expected_users", "traffic_pattern", "hosting_preference"),
        )
        cloud_components = _normalize_str_dict(
            data,
            "cloud_components",
            required_keys=REQUIRED_CLOUD_CATEGORIES,
        )

        return cls(
            name=name,
            budget_inr_per_month=budget,
            budget_source=budget_source,
            budget_note=budget_note,
            description=description,
            tech_stack=tech_stack,
            non_functional_requirements=nfrs,
            scale_assumptions=scale_assumptions,
            cloud_components=cloud_components,
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert profile into a JSON-serializable dictionary."""
        return asdict(self)
