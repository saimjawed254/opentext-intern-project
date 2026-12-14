"""Unit tests for Stage 2 synthetic billing validation and generation."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from src.core.config import Settings
from src.core.exceptions import BillingGenerationError, LLMResponseError
from src.core.llm_client import LLMClient
from src.core.models import BillingRecord, ProjectProfile, validate_billing_records
from src.pipeline.billing_generator import (
    generate_mock_billing,
    load_project_profile,
)


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_base_url="https://example.test/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        llm_timeout_seconds=10,
        llm_temperature=0.1,
        data_dir=tmp_path / "samples",
    )


def _sample_profile_dict() -> dict[str, object]:
    return {
        "name": "Ecommerce Market Analysis Tool",
        "budget_inr_per_month": 3000,
        "budget_source": "user_provided",
        "budget_note": "Extracted from prompt.",
        "description": "Track highest-selling products each month.",
        "tech_stack": {"frontend": "react", "backend": "nodejs", "database": "mongodb"},
        "non_functional_requirements": ["Cost efficiency"],
        "scale_assumptions": {
            "expected_users": "1k MAU (inferred)",
            "traffic_pattern": "steady web traffic",
            "hosting_preference": "AWS",
        },
        "cloud_components": {
            "compute": "EC2 instance",
            "database": "MongoDB",
            "storage": "S3 bucket",
            "networking": "Nginx & ALB",
            "monitoring": "CloudWatch",
        },
    }


def _make_records(count: int = 14, omit_category: str | None = None) -> list[dict[str, object]]:
    categories = ["compute", "database", "storage", "networking", "monitoring"]
    if omit_category:
        categories = [c for c in categories if c != omit_category]

    records: list[dict[str, object]] = []
    for i in range(count):
        cat = categories[i % len(categories)]
        records.append(
            {
                "month": "2026-12",
                "category": cat,
                "service": f"Service-{cat}",
                "resource_id": f"res-{cat}-{i + 1:02d}",
                "region": "ap-south-1",
                "usage_type": "on-demand",
                "usage_quantity": 100 + i,
                "unit": "hours" if cat == "compute" else "GB",
                "cost_inr": 250,
                "desc": f"{cat} workload item {i + 1}",
            }
        )
    return records


def test_validate_billing_records_accepts_14_records_and_rejects_alias() -> None:
    records_raw = _make_records(14)
    records = validate_billing_records({"records": records_raw})
    assert len(records) == 14
    assert isinstance(records[0], BillingRecord)

    aliased = _make_records(14)
    aliased[1]["category"] = "db"
    with pytest.raises(LLMResponseError, match="Invalid 'category'"):
        validate_billing_records({"records": aliased})


@pytest.mark.parametrize("bad_count", [11, 21])
def test_validate_billing_records_enforces_12_to_20_range(bad_count: int) -> None:
    with pytest.raises(LLMResponseError, match="12-20 billing records"):
        validate_billing_records({"records": _make_records(bad_count)})


def test_validate_billing_records_requires_all_5_categories() -> None:
    with pytest.raises(LLMResponseError, match="monitoring"):
        validate_billing_records({"records": _make_records(14, omit_category="monitoring")})


def test_billing_record_rejects_bad_month_or_zero_cost() -> None:
    bad_month = _make_records(12)
    bad_month[0]["month"] = "2026/12"
    with pytest.raises(LLMResponseError, match="YYYY-MM"):
        validate_billing_records({"records": bad_month})

    zero_cost = _make_records(12)
    zero_cost[0]["cost_inr"] = 0
    with pytest.raises(LLMResponseError, match="cost_inr"):
        validate_billing_records({"records": zero_cost})


def test_load_project_profile_missing_file_raises_clearly(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    with pytest.raises(BillingGenerationError, match="Run Option 1 first"):
        load_project_profile(settings.project_profile_path)


def test_generate_mock_billing_loads_profile_and_saves_json_array(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(
        json.dumps(_sample_profile_dict(), indent=2),
        encoding="utf-8",
    )

    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps({"records": _make_records(15)})}}]
    }
    session = Mock(spec=requests.Session)
    session.post.return_value = response

    profile, records = generate_mock_billing(
        llm_client=LLMClient(settings, session=session),
        settings=settings,
        billing_month="2026-12",
    )

    assert isinstance(profile, ProjectProfile)
    assert len(records) == 15
    assert settings.mock_billing_path.is_file()

    saved = json.loads(settings.mock_billing_path.read_text(encoding="utf-8"))
    assert isinstance(saved, list)
    assert len(saved) == 15
    assert saved[0]["month"] == "2026-12"
