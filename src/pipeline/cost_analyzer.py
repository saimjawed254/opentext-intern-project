"""Stage 3a: Deterministic cost aggregation, variance, and savings summary."""

from pathlib import Path

from src.core.exceptions import CostAnalysisError
from src.core.models import (
    BillingRecord,
    CostAnalysis,
    ProjectProfile,
    Recommendation,
    ReportSummary,
    clean_number,
    validate_billing_records,
)
from src.core.storage import load_validated_json

HIGH_COST_SHARE_THRESHOLD = 0.20
HIGH_IMPACT_SHARE_THRESHOLD = 0.10


def load_mock_billing(billing_path: Path) -> list[BillingRecord]:
    """Load and validate `mock_billing.json` from disk."""
    return load_validated_json(
        file_path=billing_path,
        validator=validate_billing_records,
        error_cls=CostAnalysisError,
        label="Billing file",
        missing_hint="Generate billing first.",
    )


def analyze_costs(
    profile: ProjectProfile,
    records: list[BillingRecord],
) -> CostAnalysis:
    """Compute exact total cost, per-service costs, variance, and high-cost services."""
    if not records:
        raise CostAnalysisError("Cannot analyze costs with an empty billing record list.")

    raw_service_totals: dict[str, float] = {}
    for record in records:
        raw_service_totals[record.service] = raw_service_totals.get(record.service, 0.0) + record.cost_inr

    sorted_services = sorted(
        raw_service_totals.items(),
        key=lambda item: item[1],
        reverse=True,
    )
    service_costs = {service: clean_number(cost) for service, cost in sorted_services}

    total_monthly_cost = clean_number(sum(raw_service_totals.values()))
    budget = clean_number(profile.budget_inr_per_month)
    budget_variance = clean_number(total_monthly_cost - budget)
    is_over_budget = total_monthly_cost > budget

    high_cost_services = {
        service: cost
        for service, cost in service_costs.items()
        if total_monthly_cost > 0 and (cost / total_monthly_cost) >= HIGH_COST_SHARE_THRESHOLD
    }
    if not high_cost_services and service_costs:
        top_service, top_cost = next(iter(service_costs.items()))
        high_cost_services = {top_service: top_cost}

    return CostAnalysis(
        total_monthly_cost=total_monthly_cost,
        budget=budget,
        budget_variance=budget_variance,
        service_costs=service_costs,
        high_cost_services=high_cost_services,
        is_over_budget=is_over_budget,
    )


def summarize_recommendations(
    recommendations: list[Recommendation],
    analysis: CostAnalysis,
) -> ReportSummary:
    """Compute realistic total potential savings, percentage, and impact count.

    Caps combined savings per service at that service's actual monthly cost so
    overlapping recommendations on the same service never exceed 100% of spend.
    """
    savings_by_service: dict[str, float] = {}
    for rec in recommendations:
        savings_by_service[rec.service] = (
            savings_by_service.get(rec.service, 0.0) + rec.potential_savings
        )

    capped_total_savings = sum(
        min(raw_savings, analysis.service_costs.get(service, raw_savings))
        for service, raw_savings in savings_by_service.items()
    )
    total_potential_savings = clean_number(capped_total_savings)

    total_cost = analysis.total_monthly_cost
    savings_percentage = round((total_potential_savings / total_cost) * 100, 2) if total_cost > 0 else 0.0

    high_impact_threshold = total_cost * HIGH_IMPACT_SHARE_THRESHOLD
    high_impact_count = sum(
        1
        for rec in recommendations
        if total_cost > 0 and rec.potential_savings >= high_impact_threshold
    )

    return ReportSummary(
        total_potential_savings=total_potential_savings,
        savings_percentage=savings_percentage,
        recommendations_count=len(recommendations),
        high_impact_recommendations=high_impact_count,
    )
