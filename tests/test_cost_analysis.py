"""Unit tests for Stage 3 deterministic cost analysis and LLM recommendations."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from src.core.config import Settings
from src.core.exceptions import CostAnalysisError, LLMResponseError
from src.core.llm_client import LLMClient
from src.core.models import (
    BillingRecord,
    CostOptimizationReport,
    ProjectProfile,
    validate_recommendations,
)
from src.pipeline.cost_analyzer import analyze_costs, summarize_recommendations
from src.pipeline.recommender import load_cost_report, run_complete_cost_analysis


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_base_url="https://example.test/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        llm_timeout_seconds=10,
        llm_temperature=0.1,
        data_dir=tmp_path / "samples",
    )


def _sample_profile_dict(budget: int = 3000) -> dict[str, object]:
    return {
        "name": "Ecommerce Market Analysis Tool",
        "budget_inr_per_month": budget,
        "budget_source": "user_provided",
        "budget_note": "Extracted from prompt.",
        "description": "Track top products monthly.",
        "tech_stack": {"frontend": "react", "backend": "nodejs", "database": "mongodb"},
        "non_functional_requirements": ["Cost efficiency"],
        "scale_assumptions": {
            "expected_users": "1k MAU (inferred)",
            "traffic_pattern": "steady web traffic",
            "hosting_preference": "AWS",
        },
        "cloud_components": {
            "compute": "EC2 instance",
            "database": "RDS MongoDB/PostgreSQL",
            "storage": "S3 bucket",
            "networking": "ALB + CloudFront",
            "monitoring": "CloudWatch",
        },
    }


def _sample_billing_dicts() -> list[dict[str, object]]:
    items = [
        ("compute", "EC2", 1200),
        ("compute", "EC2", 450),
        ("database", "RDS", 900),
        ("database", "RDS", 200),
        ("storage", "S3", 350),
        ("storage", "S3", 50),
        ("networking", "CloudFront", 500),
        ("networking", "ALB", 250),
        ("networking", "Route53", 50),
        ("monitoring", "CloudWatch", 150),
        ("monitoring", "CloudWatch", 100),
        ("compute", "Lambda", 300),
    ]
    return [
        {
            "month": "2026-12",
            "category": cat,
            "service": svc,
            "resource_id": f"{svc.lower()}-{idx + 1}",
            "region": "ap-south-1",
            "usage_type": "on-demand",
            "usage_quantity": 100,
            "unit": "hours",
            "cost_inr": cost,
            "desc": f"{svc} resource {idx + 1}",
        }
        for idx, (cat, svc, cost) in enumerate(items)
    ]


def _make_recommendations_raw(count: int = 6, single_provider: bool = False) -> list[dict[str, object]]:
    services = ["EC2", "RDS", "CloudFront", "S3", "Lambda", "CloudWatch", "ALB", "Route53"]
    providers_cycle = (
        [["AWS"]]
        if single_provider
        else [["AWS", "Open Source"], ["GCP", "Free Tier"], ["Azure", "AWS"]]
    )
    recs: list[dict[str, object]] = []
    for i in range(count):
        svc = services[i % len(services)]
        recs.append(
            {
                "title": f"Optimize {svc} #{i + 1}",
                "service": svc.lower() if i == 0 else svc,
                "current_cost": 9999,  # Deliberately wrong to verify Python grounds it
                "potential_savings": 200,
                "recommendation_type": "optimization",
                "description": f"Reduce {svc} spend safely.",
                "implementation_effort": "low",
                "risk_level": "low",
                "steps": [f"Audit {svc}", f"Apply change {i + 1}", "Monitor metrics"],
                "cloud_providers": providers_cycle[i % len(providers_cycle)],
            }
        )
    return recs


def test_analyze_costs_computes_exact_totals_and_high_cost_services() -> None:
    profile = ProjectProfile.from_dict(_sample_profile_dict(budget=3000))
    records = [BillingRecord.from_dict(item, index=i) for i, item in enumerate(_sample_billing_dicts())]

    analysis = analyze_costs(profile, records)
    assert analysis.total_monthly_cost == 4500
    assert analysis.budget == 3000
    assert analysis.budget_variance == 1500
    assert analysis.is_over_budget is True
    assert analysis.service_costs == {
        "EC2": 1650,
        "RDS": 1100,
        "CloudFront": 500,
        "S3": 400,
        "Lambda": 300,
        "ALB": 250,
        "CloudWatch": 250,
        "Route53": 50,
    }
    # >= 20% of 4500 = 900 -> EC2 (1650) and RDS (1100)
    assert analysis.high_cost_services == {"EC2": 1650, "RDS": 1100}


def test_validate_recommendations_grounds_cost_and_caps_savings() -> None:
    service_costs = {"EC2": 1650, "RDS": 1100, "CloudFront": 500, "S3": 400, "Lambda": 300, "CloudWatch": 250}
    raw = _make_recommendations_raw(6)
    raw[0]["potential_savings"] = 5000  # Exceeds EC2 cost of 1650

    recs = validate_recommendations({"recommendations": raw}, service_costs)
    assert len(recs) == 6
    assert recs[0].service == "EC2"
    assert recs[0].current_cost == 1650
    assert recs[0].potential_savings == 1650


@pytest.mark.parametrize("bad_count", [5, 11])
def test_validate_recommendations_enforces_6_to_10_count(bad_count: int) -> None:
    service_costs = {"EC2": 1650, "RDS": 1100, "CloudFront": 500, "S3": 400, "Lambda": 300, "CloudWatch": 250}
    with pytest.raises(LLMResponseError, match="6-10 recommendations"):
        validate_recommendations({"recommendations": _make_recommendations_raw(bad_count)}, service_costs)


def test_validate_recommendations_rejects_unknown_service_and_single_provider() -> None:
    service_costs = {"EC2": 1650, "RDS": 1100, "CloudFront": 500, "S3": 400, "Lambda": 300, "CloudWatch": 250}

    bad_service = _make_recommendations_raw(6)
    bad_service[0]["service"] = "NonExistentService"
    with pytest.raises(LLMResponseError, match="does not match any billed service"):
        validate_recommendations({"recommendations": bad_service}, service_costs)

    single_provider = _make_recommendations_raw(6, single_provider=True)
    with pytest.raises(LLMResponseError, match="multi-cloud"):
        validate_recommendations({"recommendations": single_provider}, service_costs)


def test_summarize_recommendations_caps_overlapping_service_savings() -> None:
    profile = ProjectProfile.from_dict(_sample_profile_dict(budget=3000))
    records = [BillingRecord.from_dict(item, index=i) for i, item in enumerate(_sample_billing_dicts())]
    analysis = analyze_costs(profile, records)

    raw = _make_recommendations_raw(6)
    # Two recommendations on EC2 (1650 total) each claiming 1000 savings -> capped at 1650
    raw[0]["service"] = "EC2"
    raw[0]["potential_savings"] = 1000
    raw[1]["service"] = "EC2"
    raw[1]["potential_savings"] = 1000
    recs = validate_recommendations({"recommendations": raw}, analysis.service_costs)

    summary = summarize_recommendations(recs, analysis)
    # EC2 capped at 1650 + 4 remaining recs * 200 = 2450
    assert summary.total_potential_savings == 2450
    assert summary.recommendations_count == 6
    assert summary.high_impact_recommendations == 2  # >= 10% of 4500 = 450


def test_run_complete_cost_analysis_reuses_existing_billing(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(json.dumps(_sample_profile_dict()), encoding="utf-8")
    settings.mock_billing_path.write_text(json.dumps(_sample_billing_dicts()), encoding="utf-8")

    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps({"recommendations": _make_recommendations_raw(6)})}}]
    }
    session = Mock(spec=requests.Session)
    session.post.return_value = response

    _, records, report, generated_new = run_complete_cost_analysis(
        llm_client=LLMClient(settings, session=session),
        settings=settings,
    )

    assert generated_new is False
    assert session.post.call_count == 1
    assert len(records) == 12
    assert isinstance(report, CostOptimizationReport)
    assert settings.cost_report_path.is_file()


def test_run_complete_cost_analysis_generates_billing_when_missing(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(json.dumps(_sample_profile_dict()), encoding="utf-8")

    billing_resp = Mock(spec=requests.Response)
    billing_resp.status_code = 200
    billing_resp.json.return_value = {
        "choices": [{"message": {"content": json.dumps({"records": _sample_billing_dicts()})}}]
    }
    recs_resp = Mock(spec=requests.Response)
    recs_resp.status_code = 200
    recs_resp.json.return_value = {
        "choices": [{"message": {"content": json.dumps({"recommendations": _make_recommendations_raw(7)})}}]
    }
    session = Mock(spec=requests.Session)
    session.post.side_effect = [billing_resp, recs_resp]

    _, _, report, generated_new = run_complete_cost_analysis(
        llm_client=LLMClient(settings, session=session),
        settings=settings,
    )

    assert generated_new is True
    assert session.post.call_count == 2
    assert report.summary.recommendations_count == 7
    assert settings.mock_billing_path.is_file()
    assert settings.cost_report_path.is_file()


def test_load_cost_report_missing_file_raises_clearly(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    with pytest.raises(CostAnalysisError, match="Run Option 2 first"):
        load_cost_report(settings.cost_report_path)
