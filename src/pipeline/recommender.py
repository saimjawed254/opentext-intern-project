"""Stage 3b: Generate and persist multi-cloud cost optimization recommendations."""

import json
from pathlib import Path

from src.core.config import Settings
from src.core.exceptions import CostAnalysisError
from src.core.llm_client import LLMClient
from src.core.models import (
    BillingRecord,
    CostOptimizationReport,
    ProjectProfile,
    validate_recommendations,
)
from src.core.storage import load_validated_json, write_json
from src.pipeline.billing_generator import generate_mock_billing, load_project_profile
from src.pipeline.cost_analyzer import (
    analyze_costs,
    load_mock_billing,
    summarize_recommendations,
)
from src.pipeline.prompts import (
    RECOMMENDATION_SYSTEM_PROMPT,
    build_recommendation_user_prompt,
)


def save_cost_report(report: CostOptimizationReport, output_path: Path) -> Path:
    """Serialize a validated CostOptimizationReport to JSON on disk."""
    return write_json(report.to_dict(), output_path)


def load_cost_report(report_path: Path) -> CostOptimizationReport:
    """Load and validate `cost_optimization_report.json` from disk."""
    return load_validated_json(
        file_path=report_path,
        validator=CostOptimizationReport.from_dict,
        error_cls=CostAnalysisError,
        label="Cost optimization report",
        missing_hint="Run Option 2 first.",
    )


def run_complete_cost_analysis(
    llm_client: LLMClient,
    settings: Settings,
) -> tuple[ProjectProfile, list[BillingRecord], CostOptimizationReport, bool]:
    """Run Stage 2 (reusing existing billing if present) + Stage 3 analysis & recommendations.

    Returns:
        `(profile, records, report, generated_new_billing)`
    """
    profile = load_project_profile(settings.project_profile_path)

    if settings.mock_billing_path.is_file():
        records = load_mock_billing(settings.mock_billing_path)
        generated_new_billing = False
    else:
        _, records = generate_mock_billing(
            llm_client=llm_client,
            settings=settings,
            profile=profile,
        )
        generated_new_billing = True

    analysis = analyze_costs(profile, records)

    profile_json = json.dumps(profile.to_dict(), indent=2, ensure_ascii=False)
    analysis_json = json.dumps(analysis.to_dict(), indent=2, ensure_ascii=False)
    billing_json = json.dumps([r.to_dict() for r in records], indent=2, ensure_ascii=False)

    recommendations = llm_client.chat_validated_json(
        system_prompt=RECOMMENDATION_SYSTEM_PROMPT,
        user_prompt=build_recommendation_user_prompt(
            profile_json=profile_json,
            analysis_json=analysis_json,
            billing_json=billing_json,
            allowed_services=list(analysis.service_costs.keys()),
        ),
        validator=lambda raw: validate_recommendations(raw, analysis.service_costs),
    )
    summary = summarize_recommendations(recommendations, analysis)

    report = CostOptimizationReport(
        project_name=profile.name,
        analysis=analysis,
        recommendations=recommendations,
        summary=summary,
    )
    save_cost_report(report, settings.cost_report_path)
    return profile, records, report, generated_new_billing
