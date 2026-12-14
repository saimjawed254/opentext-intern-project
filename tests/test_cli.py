"""Unit tests for the interactive CLI menu, multi-line input, and confirmation loop."""

import json
from pathlib import Path
from unittest.mock import Mock

import requests

from src.cli.menu import read_multiline_description, run_cli
from src.core.config import Settings
from src.core.llm_client import LLMClient


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_base_url="https://example.test/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        llm_timeout_seconds=10,
        llm_temperature=0.1,
        data_dir=tmp_path / "samples",
    )


def _sample_profile(name: str = "Blog Platform", hosting: str = "AWS") -> dict[str, object]:
    return {
        "name": name,
        "budget_inr_per_month": 5000,
        "budget_source": "user_provided",
        "budget_note": "Extracted from user prompt.",
        "description": "A Django blog.",
        "tech_stack": {"backend": "django", "hosting": hosting.lower()},
        "non_functional_requirements": ["Cost efficiency"],
        "scale_assumptions": {
            "expected_users": "~1k-5k monthly active users (inferred)",
            "traffic_pattern": "read-heavy web traffic",
            "hosting_preference": hosting,
        },
        "cloud_components": {
            "compute": "Django app container (inferred)",
            "database": "Managed PostgreSQL (inferred)",
            "storage": "Object storage for media (inferred)",
            "networking": "HTTPS load balancer + CDN (inferred)",
            "monitoring": "Basic uptime and error logs (inferred)",
        },
    }


def test_read_multiline_description_stops_on_end() -> None:
    lines = iter(["Line one", "", "Line two", "END"])
    result = read_multiline_description(input_fn=lambda _: next(lines), output_fn=lambda _: None)
    assert result == "Line one\n\nLine two"


def test_read_multiline_description_stops_on_double_enter() -> None:
    lines = iter(["Build an app with React.", "", ""])
    result = read_multiline_description(input_fn=lambda _: next(lines), output_fn=lambda _: None)
    assert result == "Build an app with React."


def test_run_cli_option_1_confirms_on_enter(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps(_sample_profile())}}]
    }
    session = Mock(spec=requests.Session)
    session.post.return_value = response

    inputs = iter(["1", "A Django blog hosted on AWS. Budget 5k.", "END", "", "5"])
    outputs: list[str] = []

    run_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert '"name": "Blog Platform"' in joined
    assert "[Confirmed] Project profile finalized." in joined
    assert session.post.call_count == 1
    assert settings.project_description_path.is_file()
    assert settings.project_profile_path.is_file()


def test_run_cli_option_1_refines_when_user_adds_clarification(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    first_resp = Mock(spec=requests.Response)
    first_resp.status_code = 200
    first_resp.json.return_value = {
        "choices": [{"message": {"content": json.dumps(_sample_profile(hosting="cloud-agnostic"))}}]
    }
    second_resp = Mock(spec=requests.Response)
    second_resp.status_code = 200
    second_resp.json.return_value = {
        "choices": [{"message": {"content": json.dumps(_sample_profile(hosting="GCP"))}}]
    }

    session = Mock(spec=requests.Session)
    session.post.side_effect = [first_resp, second_resp]

    inputs = iter(["1", "A Django blog. Budget 5k.", "END", "Use GCP and ~10k users", "", "5"])
    outputs: list[str] = []

    run_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 2
    assert '"hosting_preference": "GCP"' in joined
    saved_desc = settings.project_description_path.read_text(encoding="utf-8")
    assert "Use GCP and ~10k users" in saved_desc


def test_run_cli_option_2_requires_profile_first(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    inputs = iter(["2", "3", "99", "5"])
    outputs: list[str] = []

    run_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "[Error]" in joined
    assert "Run Option 1 first" in joined
    assert "[Coming Soon]" in joined
    assert "[Invalid choice]" in joined
    assert "Goodbye!" in joined


def test_run_cli_option_2_generates_billing_summary(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(
        json.dumps(_sample_profile(), indent=2),
        encoding="utf-8",
    )

    cats = ["compute", "database", "storage", "networking", "monitoring"]
    billing_payload = {
        "records": [
            {
                "month": "2026-12",
                "category": cats[i % 5],
                "service": f"AWS-{cats[i % 5]}",
                "resource_id": f"res-{i + 1:02d}",
                "region": "ap-south-1",
                "usage_type": "on-demand",
                "usage_quantity": 100,
                "unit": "hours",
                "cost_inr": 400,
                "desc": f"Item {i + 1}",
            }
            for i in range(12)
        ]
    }
    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps(billing_payload)}}]
    }
    session = Mock(spec=requests.Session)
    session.post.return_value = response

    inputs = iter(["2", "5"])
    outputs: list[str] = []

    run_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "Synthetic Billing Report (12 records | 2026-12)" in joined
    assert "Total Billing  : INR 4800.00" in joined
    assert "UNDER budget by INR 200.00" in joined
    assert "res-01" in joined
    assert "Item 12" in joined
    assert settings.mock_billing_path.is_file()
