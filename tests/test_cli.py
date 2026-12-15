"""Unit tests for the interactive CLI menu, multi-line input, and confirmation loop."""

import json
from pathlib import Path
from unittest.mock import Mock

import requests

from src.cli.menu import (
    detect_session_state,
    read_multiline_description,
    run_cli,
    run_continuous_cli,
)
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
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.mock_billing_path.write_text("[]", encoding="utf-8")
    settings.cost_report_path.write_text("{}", encoding="utf-8")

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
    assert not settings.mock_billing_path.exists()
    assert not settings.cost_report_path.exists()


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


def test_run_cli_missing_prerequisites_and_coming_soon(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    inputs = iter(["2", "3", "4", "99", "5"])
    outputs: list[str] = []

    run_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "Run Option 1 first" in joined
    assert "Run Option 2 first" in joined
    assert "[Coming Soon]" in joined
    assert "[Invalid choice]" in joined
    assert "Goodbye!" in joined


def test_run_cli_options_2_and_3_complete_analysis_and_view_all(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(
        json.dumps(_sample_profile(), indent=2),
        encoding="utf-8",
    )

    cats = ["compute", "database", "storage", "networking", "monitoring"]
    billing_records = [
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
    settings.mock_billing_path.write_text(json.dumps(billing_records), encoding="utf-8")

    recs_payload = {
        "recommendations": [
            {
                "title": f"Save on {cats[i % 5]} #{i + 1}",
                "service": f"AWS-{cats[i % 5]}",
                "current_cost": 800,
                "potential_savings": 200,
                "recommendation_type": "optimization",
                "description": f"Optimize {cats[i % 5]} usage.",
                "implementation_effort": "low",
                "risk_level": "low",
                "steps": ["Step A", "Step B"],
                "cloud_providers": ["AWS", "GCP"] if i % 2 == 0 else ["Azure", "Open Source"],
            }
            for i in range(6)
        ]
    }
    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps(recs_payload)}}]
    }
    session = Mock(spec=requests.Session)
    session.post.return_value = response

    inputs = iter(["2", "3", "5"])
    outputs: list[str] = []

    run_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 1
    assert "Reusing existing billing file" in joined
    assert "--- Cost Analysis: Blog Platform ---" in joined
    assert '"total_monthly_cost": 4800' in joined
    assert "off Synthetic Billing: INR 4800.00 -> INR 3600.00" in joined
    assert "--- Cost Optimization Report (6 recommendations) ---" in joined
    assert '"title": "Save on compute #6"' in joined
    assert settings.cost_report_path.is_file()


def _http_json_response(payload: dict[str, object]) -> Mock:
    response = Mock(spec=requests.Response)
    response.status_code = 200
    response.json.return_value = {"choices": [{"message": {"content": json.dumps(payload)}}]}
    return response


def _sample_billing_payload() -> list[dict[str, object]]:
    cats = ["compute", "database", "storage", "networking", "monitoring"]
    return [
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


def _sample_recs_payload() -> dict[str, object]:
    cats = ["compute", "database", "storage", "networking", "monitoring"]
    return {
        "recommendations": [
            {
                "title": f"Save on {cats[i % 5]} #{i + 1}",
                "service": f"AWS-{cats[i % 5]}",
                "current_cost": 800,
                "potential_savings": 200,
                "recommendation_type": "optimization",
                "description": f"Optimize {cats[i % 5]} usage.",
                "implementation_effort": "low",
                "risk_level": "low",
                "steps": ["Step A", "Step B"],
                "cloud_providers": ["AWS", "GCP"] if i % 2 == 0 else ["Azure", "Open Source"],
            }
            for i in range(6)
        ]
    }


def test_detect_session_state_progression(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    assert detect_session_state(settings) == "empty"

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(json.dumps(_sample_profile()), encoding="utf-8")
    assert detect_session_state(settings) == "profile_ready"

    settings.mock_billing_path.write_text(json.dumps(_sample_billing_payload()), encoding="utf-8")
    assert detect_session_state(settings) == "billing_ready"

    settings.cost_report_path.write_text("{}", encoding="utf-8")
    assert detect_session_state(settings) == "report_ready"


def test_run_continuous_cli_fresh_session_runs_all_three_stages(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    session.post.side_effect = [
        _http_json_response(_sample_profile()),
        _http_json_response({"records": _sample_billing_payload()}),
        _http_json_response(_sample_recs_payload()),
    ]

    # Step 1 description -> END -> Enter (confirm profile) -> 'y' (proceed to Step 3)
    inputs = iter(["A Django blog hosted on AWS. Budget 5k.", "END", "", "y"])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 3
    assert "[Step 1/3]" in joined
    assert "[Step 2/3]" in joined
    assert "[Step 3/3]" in joined
    assert '"resource_id": "res-01"' in joined
    assert "Category Percentage Breakdown:" in joined
    assert "--- Cost Optimization Report (6 recommendations) ---" in joined
    assert settings.project_profile_path.is_file()
    assert settings.mock_billing_path.is_file()
    assert settings.cost_report_path.is_file()


def test_run_continuous_cli_stops_after_step_2_when_user_declines_step_3(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    session.post.side_effect = [
        _http_json_response(_sample_profile()),
        _http_json_response({"records": _sample_billing_payload()}),
    ]

    inputs = iter(["A Django blog hosted on AWS. Budget 5k.", "END", "", "n"])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 2
    assert "[Step 2/3]" in joined
    assert "[Paused]" in joined
    assert "[Step 3/3]" not in joined
    assert settings.mock_billing_path.is_file()
    assert not settings.cost_report_path.exists()


def test_run_continuous_cli_resumes_from_profile_ready_with_r(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(json.dumps(_sample_profile()), encoding="utf-8")

    session = Mock(spec=requests.Session)
    session.post.side_effect = [
        _http_json_response({"records": _sample_billing_payload()}),
        _http_json_response(_sample_recs_payload()),
    ]

    inputs = iter(["r", ""])  # 'r' to resume, Enter to proceed to Step 3
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "[Saved in " in joined
    assert session.post.call_count == 2
    assert "[Step 1/3]" not in joined
    assert "[Step 2/3]" in joined
    assert "[Step 3/3]" in joined


def test_run_continuous_cli_defaults_to_new_session_and_supports_exit(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(json.dumps(_sample_profile("Old App")), encoding="utf-8")
    settings.mock_billing_path.write_text(json.dumps(_sample_billing_payload()), encoding="utf-8")

    session = Mock(spec=requests.Session)
    quit_outputs: list[str] = []
    quit_inputs = iter(["q"])
    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(quit_inputs),
        output_fn=quit_outputs.append,
    )
    assert session.post.call_count == 0
    assert "Goodbye!" in "\n".join(quit_outputs)

    session.post.side_effect = [
        _http_json_response(_sample_profile("New App")),
        _http_json_response({"records": _sample_billing_payload()}),
        _http_json_response(_sample_recs_payload()),
    ]
    # Pressing Enter at existing-session prompt defaults to starting a new project
    new_inputs = iter(["", "New app description", "END", "", "y"])
    new_outputs: list[str] = []
    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(new_inputs),
        output_fn=new_outputs.append,
    )
    assert session.post.call_count == 3
    assert '"name": "New App"' in "\n".join(new_outputs)


def test_run_continuous_cli_accepts_direct_idea_typing_at_startup(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.project_profile_path.write_text(json.dumps(_sample_profile("Old App")), encoding="utf-8")

    session = Mock(spec=requests.Session)
    session.post.side_effect = [
        _http_json_response(_sample_profile("Direct App")),
        _http_json_response({"records": _sample_billing_payload()}),
        _http_json_response(_sample_recs_payload()),
    ]
    # User starts typing the project idea directly without pressing Enter first;
    # Enter at Step 3 gate proceeds to Step 3 by default.
    inputs = iter(["Build a direct CLI app", "END", "", ""])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 3
    assert '"name": "Direct App"' in joined
    assert "[Step 3/3]" in joined
    assert settings.project_description_path.read_text(encoding="utf-8").strip() == "Build a direct CLI app"


def test_run_continuous_cli_shows_menu_and_handles_numbered_options(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    session.post.side_effect = [
        _http_json_response(_sample_profile("Menu App")),
        _http_json_response({"records": _sample_billing_payload()}),
        _http_json_response(_sample_recs_payload()),
    ]

    inputs = iter(["1", "A menu app", "END", "", "2", "3", "4", "5"])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "1. Enter new project description." in joined
    assert "2. Run Complete Cost Analysis." in joined
    assert "3. View Recommendations." in joined
    assert "4. Export Report." in joined
    assert session.post.call_count == 3
    assert '"name": "Menu App"' in joined
    assert "--- Cost Optimization Report (6 recommendations) ---" in joined
    assert "[Coming Soon]" in joined
    assert "Goodbye!" in joined
