"""Unit tests for Module 4 self-contained HTML report export."""

import json
from pathlib import Path

import pytest

from src.core.config import Settings
from src.core.exceptions import CostAnalysisError
from src.pipeline.report_exporter import export_html_report


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_base_url="https://example.test/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        llm_timeout_seconds=10,
        llm_temperature=0.1,
        data_dir=tmp_path / "data",
    )


def _write_sample_artifacts(settings: Settings, project_name: str = "Demo App") -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    profile = {
        "name": project_name,
        "budget_inr_per_month": 5000,
        "budget_source": "user_provided",
        "budget_note": "Provided by user.",
        "description": "A multi-cloud test application.",
        "tech_stack": {"backend": "FastAPI", "database": "PostgreSQL"},
        "non_functional_requirements": ["High availability"],
        "scale_assumptions": {
            "expected_users": "5,000 MAU (inferred)",
            "traffic_pattern": "steady weekday load",
            "hosting_preference": "AWS (user-specified)",
        },
        "cloud_components": {
            "compute": "Container API (inferred)",
            "database": "Managed PostgreSQL (user-specified)",
            "storage": "Object storage (inferred)",
            "networking": "HTTPS ALB & CDN (inferred)",
            "monitoring": "Metrics & Logs (inferred)",
        },
    }
    cats = ["compute", "database", "storage", "networking", "monitoring"]
    billing = [
        {
            "month": "2026-12",
            "category": cats[i % 5],
            "service": f"Service-{cats[i % 5]}",
            "resource_id": f"res-{i + 1:02d}",
            "region": "ap-south-1",
            "usage_type": "on-demand",
            "usage_quantity": 100,
            "unit": "hours",
            "cost_inr": 500,
            "desc": f"Workload item {i + 1}",
        }
        for i in range(12)
    ]
    report = {
        "project_name": project_name,
        "analysis": {
            "total_monthly_cost": 6000,
            "budget": 5000,
            "budget_variance": 1000,
            "service_costs": {
                "Service-compute": 1500,
                "Service-database": 1500,
                "Service-storage": 1000,
                "Service-networking": 1000,
                "Service-monitoring": 1000,
            },
            "high_cost_services": {
                "Service-compute": 1500,
                "Service-database": 1500,
            },
            "is_over_budget": True,
        },
        "recommendations": [
            {
                "title": f"Optimize {cats[i % 5]} #{i + 1}",
                "service": f"Service-{cats[i % 5]}",
                "current_cost": 1500 if (i % 5) < 2 else 1000,
                "potential_savings": 300,
                "recommendation_type": "optimization",
                "description": f"Reduce {cats[i % 5]} spend cleanly.",
                "implementation_effort": "low",
                "risk_level": "low",
                "steps": ["Audit utilization", "Apply right-sized tier"],
                "cloud_providers": ["AWS", "GCP"] if i % 2 == 0 else ["Open Source", "Free Tier"],
            }
            for i in range(6)
        ],
        "summary": {
            "total_potential_savings": 1800,
            "savings_percentage": 30.0,
            "recommendations_count": 6,
            "high_impact_recommendations": 0,
        },
    }

    settings.project_profile_path.write_text(json.dumps(profile), encoding="utf-8")
    settings.mock_billing_path.write_text(json.dumps(billing), encoding="utf-8")
    settings.cost_report_path.write_text(json.dumps(report), encoding="utf-8")


def test_export_html_report_renders_dashboard_and_escapes_html(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    _write_sample_artifacts(settings, project_name="<script>alert('xss')</script> FinOps App")

    report, html_path = export_html_report(settings)

    assert html_path == settings.report_html_path
    assert html_path.is_file()
    content = html_path.read_text(encoding="utf-8")

    assert "<!DOCTYPE html>" in content
    assert "&lt;script&gt;alert(&#x27;xss&#x27;)&lt;/script&gt; FinOps App" in content
    assert "<script>alert('xss')</script>" not in content
    assert "Cloud Cost Optimization Report" in content
    assert "Client Specified" in content
    assert "INR 6,000" in content
    assert "INR 1,800" in content
    assert "Open Source" in content
    assert "Optimize compute #1" in content
    for leaked in ("(inferred)", "(user-specified)", "user_provided", "llm_estimated", "Synthetic", "AI-Powered"):
        assert leaked not in content
    assert report.summary.recommendations_count == 6


def test_export_html_report_missing_report_raises_clearly(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    with pytest.raises(CostAnalysisError, match="Run Option 2 first"):
        export_html_report(settings)
