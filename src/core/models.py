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
MIN_RECOMMENDATIONS = 6
MAX_RECOMMENDATIONS = 10
VALID_LEVELS = frozenset({"low", "medium", "high"})
_MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def clean_number(value: int | float) -> int | float:
    """Return int for whole numbers or float rounded to 2 decimals."""
    if float(value).is_integer():
        return int(value)
    return round(float(value), 2)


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


def _parse_number(
    value: Any,
    field_name: str,
    context: str = "",
    min_value: float | None = None,
    strictly_positive: bool = False,
) -> int | float:
    prefix = f"{context}: " if context else ""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': expected a number, got {value!r}."
        )
    if math.isnan(value) or math.isinf(value):
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': must be finite, got {value!r}."
        )
    if strictly_positive and value <= 0:
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': must be greater than 0, got {value!r}."
        )
    if min_value is not None and value < min_value:
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': must be >= {min_value}, got {value!r}."
        )
    return clean_number(value)


def _parse_positive_number(
    value: Any,
    field_name: str,
    context: str = "",
) -> int | float:
    return _parse_number(value, field_name, context=context, strictly_positive=True)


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


def _normalize_str_list(
    data: dict[str, Any],
    field_name: str,
    min_items: int = 0,
    deduplicate: bool = True,
    context: str = "",
) -> list[str]:
    prefix = f"{context}: " if context else ""
    if field_name not in data:
        raise LLMResponseError(f"{prefix}Missing required field '{field_name}' in LLM output.")

    raw_items = data[field_name]
    if not isinstance(raw_items, list):
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': expected a JSON list, got {type(raw_items).__name__}."
        )

    cleaned: list[str] = []
    seen_lower: set[str] = set()
    for item in raw_items:
        if not isinstance(item, str) or not item.strip():
            raise LLMResponseError(
                f"{prefix}Invalid entry in '{field_name}': expected non-empty strings, got {item!r}."
            )
        text = item.strip()
        key = text.lower()
        if not deduplicate or key not in seen_lower:
            seen_lower.add(key)
            cleaned.append(text)

    if len(cleaned) < min_items:
        raise LLMResponseError(
            f"{prefix}Invalid '{field_name}': expected at least {min_items} item(s), got {len(cleaned)}."
        )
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
        nfrs = _normalize_str_list(data, "non_functional_requirements")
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


def _parse_cost_map(data: dict[str, Any], field_name: str) -> dict[str, int | float]:
    if field_name not in data or not isinstance(data[field_name], dict):
        raise LLMResponseError(f"Invalid '{field_name}': expected a JSON object.")
    return {
        _require_non_empty_str({"k": key}, "k"): _parse_number(
            val, f"{field_name}[{key!r}]", min_value=0
        )
        for key, val in data[field_name].items()
    }


@dataclass(frozen=True)
class CostAnalysis:
    """Deterministic monthly cost breakdown and budget variance."""

    total_monthly_cost: int | float
    budget: int | float
    budget_variance: int | float
    service_costs: dict[str, int | float]
    high_cost_services: dict[str, int | float]
    is_over_budget: bool

    @classmethod
    def from_dict(cls, data: Any) -> "CostAnalysis":
        """Validate and construct CostAnalysis from a JSON dictionary."""
        if not isinstance(data, dict):
            raise LLMResponseError("Invalid 'analysis': expected a JSON object.")
        if not isinstance(data.get("is_over_budget"), bool):
            raise LLMResponseError("Invalid 'analysis.is_over_budget': expected a boolean.")
        return cls(
            total_monthly_cost=_parse_number(
                data.get("total_monthly_cost"), "analysis.total_monthly_cost", min_value=0
            ),
            budget=_parse_positive_number(data.get("budget"), "analysis.budget"),
            budget_variance=_parse_number(
                data.get("budget_variance"), "analysis.budget_variance"
            ),
            service_costs=_parse_cost_map(data, "service_costs"),
            high_cost_services=_parse_cost_map(data, "high_cost_services"),
            is_over_budget=data["is_over_budget"],
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert analysis into a JSON-serializable dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class Recommendation:
    """Single actionable multi-cloud or open-source cost optimization item."""

    title: str
    service: str
    current_cost: int | float
    potential_savings: int | float
    recommendation_type: str
    description: str
    implementation_effort: str
    risk_level: str
    steps: list[str]
    cloud_providers: list[str]

    @classmethod
    def from_dict(
        cls,
        data: Any,
        index: int = 0,
        service_costs: dict[str, int | float] | None = None,
    ) -> "Recommendation":
        """Validate and build a Recommendation, optionally grounding it in billing service costs."""
        context = f"Recommendation #{index + 1}"
        if not isinstance(data, dict):
            raise LLMResponseError(
                f"{context}: expected a JSON object, got {type(data).__name__}."
            )

        raw_service = _require_non_empty_str(data, "service", context=context)
        if service_costs is not None:
            lookup = {name.lower(): name for name in service_costs}
            matched = lookup.get(raw_service.lower())
            if matched is None:
                raise LLMResponseError(
                    f"{context}: service {raw_service!r} does not match any billed service "
                    f"({', '.join(service_costs.keys())})."
                )
            service = matched
            current_cost = service_costs[matched]
        else:
            service = raw_service
            current_cost = _parse_positive_number(
                data.get("current_cost"), "current_cost", context=context
            )

        potential_savings = _parse_positive_number(
            data.get("potential_savings"), "potential_savings", context=context
        )
        if potential_savings > current_cost:
            potential_savings = current_cost

        effort = _require_non_empty_str(data, "implementation_effort", context=context).lower()
        if effort not in VALID_LEVELS:
            raise LLMResponseError(
                f"{context}: Invalid 'implementation_effort' {effort!r}; "
                f"expected one of {sorted(VALID_LEVELS)}."
            )

        risk = _require_non_empty_str(data, "risk_level", context=context).lower()
        if risk not in VALID_LEVELS:
            raise LLMResponseError(
                f"{context}: Invalid 'risk_level' {risk!r}; "
                f"expected one of {sorted(VALID_LEVELS)}."
            )

        return cls(
            title=_require_non_empty_str(data, "title", context=context),
            service=service,
            current_cost=current_cost,
            potential_savings=potential_savings,
            recommendation_type=_require_non_empty_str(
                data, "recommendation_type", context=context
            ).lower(),
            description=_require_non_empty_str(data, "description", context=context),
            implementation_effort=effort,
            risk_level=risk,
            steps=_normalize_str_list(data, "steps", min_items=1, deduplicate=False, context=context),
            cloud_providers=_normalize_str_list(
                data, "cloud_providers", min_items=1, deduplicate=True, context=context
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert recommendation into a JSON-serializable dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class ReportSummary:
    """Aggregated savings summary for the cost optimization report."""

    total_potential_savings: int | float
    savings_percentage: float
    recommendations_count: int
    high_impact_recommendations: int

    @classmethod
    def from_dict(cls, data: Any) -> "ReportSummary":
        """Validate and construct ReportSummary from a JSON dictionary."""
        if not isinstance(data, dict):
            raise LLMResponseError("Invalid 'summary': expected a JSON object.")
        count = data.get("recommendations_count")
        high_impact = data.get("high_impact_recommendations")
        if isinstance(count, bool) or not isinstance(count, int) or count < 0:
            raise LLMResponseError(
                f"Invalid 'summary.recommendations_count': expected non-negative int, got {count!r}."
            )
        if isinstance(high_impact, bool) or not isinstance(high_impact, int) or high_impact < 0:
            raise LLMResponseError(
                f"Invalid 'summary.high_impact_recommendations': expected non-negative int, got {high_impact!r}."
            )
        return cls(
            total_potential_savings=_parse_number(
                data.get("total_potential_savings"), "summary.total_potential_savings", min_value=0
            ),
            savings_percentage=float(
                _parse_number(data.get("savings_percentage"), "summary.savings_percentage", min_value=0)
            ),
            recommendations_count=count,
            high_impact_recommendations=high_impact,
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert summary into a JSON-serializable dictionary."""
        return asdict(self)


@dataclass(frozen=True)
class CostOptimizationReport:
    """Full Stage 3 output saved as `cost_optimization_report.json`."""

    project_name: str
    analysis: CostAnalysis
    recommendations: list[Recommendation]
    summary: ReportSummary

    @classmethod
    def from_dict(cls, data: Any) -> "CostOptimizationReport":
        """Validate and reconstruct a CostOptimizationReport from JSON."""
        if not isinstance(data, dict):
            raise LLMResponseError("Expected a JSON object for cost optimization report.")
        raw_recs = data.get("recommendations")
        if not isinstance(raw_recs, list) or not (
            MIN_RECOMMENDATIONS <= len(raw_recs) <= MAX_RECOMMENDATIONS
        ):
            raise LLMResponseError(
                f"Expected {MIN_RECOMMENDATIONS}-{MAX_RECOMMENDATIONS} recommendations."
            )
        return cls(
            project_name=_require_non_empty_str(data, "project_name"),
            analysis=CostAnalysis.from_dict(data.get("analysis")),
            recommendations=[
                Recommendation.from_dict(item, index=idx) for idx, item in enumerate(raw_recs)
            ],
            summary=ReportSummary.from_dict(data.get("summary")),
        )

    def to_dict(self) -> dict[str, Any]:
        """Convert the full report into a JSON-serializable dictionary."""
        return {
            "project_name": self.project_name,
            "analysis": self.analysis.to_dict(),
            "recommendations": [rec.to_dict() for rec in self.recommendations],
            "summary": self.summary.to_dict(),
        }


def validate_recommendations(
    raw_data: Any,
    service_costs: dict[str, int | float],
) -> list[Recommendation]:
    """Validate 6-10 multi-cloud recommendations grounded in actual billed services."""
    if isinstance(raw_data, dict):
        if "recommendations" not in raw_data:
            raise LLMResponseError(
                "Missing required field 'recommendations' in recommendations JSON output."
            )
        raw_recs = raw_data["recommendations"]
    else:
        raw_recs = raw_data

    if not isinstance(raw_recs, list):
        raise LLMResponseError(
            f"Invalid recommendations output: expected a list, got {type(raw_recs).__name__}."
        )

    count = len(raw_recs)
    if not MIN_RECOMMENDATIONS <= count <= MAX_RECOMMENDATIONS:
        raise LLMResponseError(
            f"Expected {MIN_RECOMMENDATIONS}-{MAX_RECOMMENDATIONS} recommendations, got {count}."
        )

    recommendations = [
        Recommendation.from_dict(item, index=idx, service_costs=service_costs)
        for idx, item in enumerate(raw_recs)
    ]

    distinct_providers = {
        provider.lower()
        for rec in recommendations
        for provider in rec.cloud_providers
    }
    if len(distinct_providers) < 2:
        raise LLMResponseError(
            "Recommendations must include multi-cloud or open-source/free-tier alternatives "
            f"(found only: {sorted(distinct_providers)})."
        )

    return recommendations
