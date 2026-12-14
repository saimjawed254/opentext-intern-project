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
MIN_BILLING_RECORDS = 12
MAX_BILLING_RECORDS = 20
_MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def _require_non_empty_str(
    data: dict[str, Any],
    field_name: str,
    context: str = "",
) -> str:
    value = data.get(field_name)
    if not isinstance(value, str) or not value.strip():
        prefix = f"{context}: " if context else ""
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': expected a non-empty string, got {value!r}."
        )
    return value.strip()


def _parse_positive_number(
    value: Any,
    field_name: str,
    context: str = "",
) -> int | float:
    prefix = f"{context}: " if context else ""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': expected a positive number, got {value!r}."
        )
    if math.isnan(value) or math.isinf(value) or value <= 0:
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': must be greater than 0, got {value!r}."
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
        budget = _parse_positive_number(data.get("budget_inr_per_month"), "budget_inr_per_month")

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


@dataclass(frozen=True)
class BillingRecord:
    """Single synthetic monthly cloud billing line item."""

    month: str
    category: str
    service: str
    resource_id: str
    region: str
    usage_type: str
    usage_quantity: int | float
    unit: str
    cost_inr: int | float
    desc: str

    @classmethod
    def from_dict(cls, data: Any, index: int = 0) -> "BillingRecord":
        """Validate and build a BillingRecord from a parsed JSON object."""
        context = f"Record #{index + 1}"
        if not isinstance(data, dict):
            raise LLMResponseError(
                f"{context}: expected a JSON object, got {type(data).__name__}."
            )

        month = _require_non_empty_str(data, "month", context=context)
        if not _MONTH_PATTERN.match(month):
            raise LLMResponseError(
                f"{context}: Invalid 'month' {month!r}; expected YYYY-MM format."
            )

        category = _require_non_empty_str(data, "category", context=context).lower()
        if category not in REQUIRED_CLOUD_CATEGORIES:
            raise LLMResponseError(
                f"{context}: Invalid 'category' {category!r}; "
                f"expected one of {list(REQUIRED_CLOUD_CATEGORIES)}."
            )

        return cls(
            month=month,
            category=category,
            service=_require_non_empty_str(data, "service", context=context),
            resource_id=_require_non_empty_str(data, "resource_id", context=context),
            region=_require_non_empty_str(data, "region", context=context),
            usage_type=_require_non_empty_str(data, "usage_type", context=context),
            usage_quantity=_parse_positive_number(
                data.get("usage_quantity"), "usage_quantity", context=context
            ),
            unit=_require_non_empty_str(data, "unit", context=context),
            cost_inr=_parse_positive_number(
                data.get("cost_inr"), "cost_inr", context=context
            ),
            desc=_require_non_empty_str(data, "desc", context=context),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert billing record into a JSON-serializable dictionary."""
        return asdict(self)


def validate_billing_records(raw_data: Any) -> list[BillingRecord]:
    """Validate 12-20 synthetic billing records covering all 5 cloud categories."""
    if isinstance(raw_data, dict):
        if "records" not in raw_data:
            raise LLMResponseError("Missing required field 'records' in billing JSON output.")
        raw_records = raw_data["records"]
    else:
        raw_records = raw_data

    if not isinstance(raw_records, list):
        raise LLMResponseError(
            f"Invalid billing output: expected a list of records, got {type(raw_records).__name__}."
        )

    count = len(raw_records)
    if not MIN_BILLING_RECORDS <= count <= MAX_BILLING_RECORDS:
        raise LLMResponseError(
            f"Expected {MIN_BILLING_RECORDS}-{MAX_BILLING_RECORDS} billing records, got {count}."
        )

    records = [BillingRecord.from_dict(item, index=idx) for idx, item in enumerate(raw_records)]
    present_categories = {record.category for record in records}
    missing_categories = [
        cat for cat in REQUIRED_CLOUD_CATEGORIES if cat not in present_categories
    ]
    if missing_categories:
        raise LLMResponseError(
            "Billing records must cover all 5 categories; missing: "
            + ", ".join(missing_categories)
            + "."
        )

    return records
