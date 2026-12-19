"""Unit tests for sequential CLI flow, `'m'` context menu, and timestamped project folders."""

import json
import os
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
from src.core.storage import discover_saved_projects


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_base_url="https://example.test/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        llm_timeout_seconds=10,
        llm_temperature=0.1,
        data_dir=tmp_path / "data",
    )


def _sample_profile(name: str = "Blog Platform", hosting: str = "AWS") -> dict[str, object]:
    return {
        "name": name,
        "budget_inr_per_month": 5000,
        "budget_source": "user_provided",
        "budget_note": "Extracted from user prompt.",
        "description": "A scalable Django blog platform.",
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


def test_read_multiline_description_stops_on_end() -> None:
    lines = iter(["Line one", "", "Line two", "END"])
    result = read_multiline_description(input_fn=lambda _: next(lines), output_fn=lambda _: None)
    assert result == "Line one\n\nLine two"


def test_read_multiline_description_stops_on_double_enter() -> None:
    lines = iter(["Build an app with React.", "", ""])
    result = read_multiline_description(input_fn=lambda _: next(lines), output_fn=lambda _: None)
    assert result == "Build an app with React."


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


def test_sequential_new_project_runs_without_midway_menus(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    session.post.side_effect = [
        _http_json_response(_sample_profile("Direct App")),
        _http_json_response({"records": _sample_billing_payload()}),
        _http_json_response(_sample_recs_payload()),
    ]

    # Direct idea -> confirm profile ("") -> Step 2 ("") -> Step 3 ("") -> Export HTML ("") -> exit ("")
    inputs = iter(["Build a direct CLI app", "END", "", "", "", "", ""])
    prompts: list[str] = []
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda p: (prompts.append(p), next(inputs))[1],
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 3
    assert "[Step 1/3]" in joined
    assert "[Step 2/3]" in joined
    assert "[Step 3/3]" in joined
    assert "Exported Cost Optimization Report: Direct App" in joined
    assert "=== All Files Saved: Direct App ===" in joined
    assert "--- Menu |" not in joined
    assert joined.count("Menu options:") == 1
    assert "for menu:" in "\n".join(prompts)
    assert "Goodbye!" in joined

    saved = discover_saved_projects(settings)
    assert len(saved) == 1
    assert saved[0].folder.name.startswith("direct-app_")
    assert saved[0].state == "report_ready"


def test_typing_m_after_step_1_and_step_2_shows_stage_aware_menu(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    session.post.side_effect = [
        _http_json_response(_sample_profile("Notes App", hosting="cloud-agnostic")),
        _http_json_response(_sample_profile("Notes App", hosting="GCP")),
        _http_json_response({"records": _sample_billing_payload()}),
        _http_json_response(_sample_recs_payload()),
    ]

    # Option 1 -> description -> confirm ("") -> 'm' (Step 1 menu) -> '2' (refine clarifications)
    # -> clarification -> confirm ("") -> '1' (Continue to Step 2) -> 'm' (Step 2 menu) -> '4' (Exit)
    inputs = iter([
        "1",
        "Rust notes app",
        "END",
        "",
        "m",
        "2",
        "Use GCP",
        "",
        "1",
        "m",
        "4",
    ])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 3
    assert "--- Menu | Notes App (Step 1/3 complete) ---" in joined
    assert "2. Refine project profile clarifications" in joined
    assert "--- Menu | Notes App (Step 2/3 complete) ---" in joined
    assert "1. Continue to Step 3 (Cost Analysis & Recommendations)" in joined
    assert "Export Report" in joined[: joined.find("--- Menu | Notes App (Step 2/3 complete) ---")]
    assert "Export Report" not in joined[joined.find("--- Menu | Notes App (Step 2/3 complete) ---"):]
    assert "Goodbye!" in joined

    saved = discover_saved_projects(settings)
    assert len(saved) == 1
    assert saved[0].state == "billing_ready"
    assert "Use GCP" in saved[0].settings.project_description_path.read_text(encoding="utf-8")


def test_option_3_at_startup_exits_cleanly_or_opens_completed_menu_on_m(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    proj_dir = settings.data_dir / "done-app_20261219-090000"
    proj_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "project_profile.json").write_text(json.dumps(_sample_profile("Done App")), encoding="utf-8")
    (proj_dir / "mock_billing.json").write_text(json.dumps(_sample_billing_payload()), encoding="utf-8")

    # Save valid complete report
    recs = _sample_recs_payload()["recommendations"]
    report_payload = {
        "project_name": "Done App",
        "analysis": {
            "total_monthly_cost": 4800,
            "budget": 5000,
            "budget_variance": -200,
            "service_costs": {
                "AWS-compute": 1200,
                "AWS-database": 1200,
                "AWS-storage": 800,
                "AWS-networking": 800,
                "AWS-monitoring": 800,
            },
            "high_cost_services": {"AWS-compute": 1200, "AWS-database": 1200},
            "is_over_budget": False,
        },
        "recommendations": recs,
        "summary": {
            "total_potential_savings": 1200,
            "savings_percentage": 25.0,
            "recommendations_count": 6,
            "high_impact_recommendations": 0,
        },
    }
    (proj_dir / "cost_optimization_report.json").write_text(json.dumps(report_payload), encoding="utf-8")

    session = Mock(spec=requests.Session)
    # Startup Option 3 -> select 1 ("Done App") -> Enter to exit immediately (no second 1-5 menu printed)
    outputs_exit: list[str] = []
    inputs_exit = iter(["3", "1", ""])
    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs_exit),
        output_fn=outputs_exit.append,
    )
    joined_exit = "\n".join(outputs_exit)
    assert "Completed projects:" in joined_exit
    assert "1. Done App" in joined_exit
    assert "--- Cost Optimization Report (6 recommendations) ---" in joined_exit
    assert "=== All Files Saved: Done App ===" in joined_exit
    assert "--- Menu |" not in joined_exit
    assert "Goodbye!" in joined_exit

    # Startup Option 3 -> select 1 -> 'e' exports HTML right away -> "" exits
    outputs_export: list[str] = []
    inputs_export = iter(["3", "1", "e", ""])
    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs_export),
        output_fn=outputs_export.append,
    )
    joined_export = "\n".join(outputs_export)
    assert "--- Exported Cost Optimization Report: Done App ---" in joined_export
    assert "=== All Files Saved: Done App ===" in joined_export
    assert (proj_dir / "cost_optimization_report.html").is_file()

    # Startup Option 3 -> select 1 -> 'm' opens Complete menu -> '2' (Export HTML) -> "" to exit
    outputs_menu: list[str] = []
    inputs_menu = iter(["3", "1", "m", "2", ""])
    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs_menu),
        output_fn=outputs_menu.append,
    )
    joined_menu = "\n".join(outputs_menu)
    assert "--- Menu | Done App (Complete) ---" in joined_menu
    assert "--- Exported Cost Optimization Report: Done App ---" in joined_menu
    assert (proj_dir / "cost_optimization_report.html").is_file()


def test_startup_lists_multiple_incomplete_projects_and_resumes_selected_letter(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)

    proj_a_dir = settings.data_dir / "alpha-app_20261219-100000"
    proj_a_dir.mkdir(parents=True, exist_ok=True)
    (proj_a_dir / "project_profile.json").write_text(json.dumps(_sample_profile("Alpha App")), encoding="utf-8")

    proj_b_dir = settings.data_dir / "beta-app_20261219-110000"
    proj_b_dir.mkdir(parents=True, exist_ok=True)
    (proj_b_dir / "project_profile.json").write_text(json.dumps(_sample_profile("Beta App")), encoding="utf-8")
    (proj_b_dir / "mock_billing.json").write_text(json.dumps(_sample_billing_payload()), encoding="utf-8")

    os.utime(proj_b_dir / "project_profile.json", (1_700_000_100, 1_700_000_100))
    os.utime(proj_b_dir / "mock_billing.json", (1_700_000_100, 1_700_000_100))
    os.utime(proj_a_dir / "project_profile.json", (1_700_000_200, 1_700_000_200))

    session = Mock(spec=requests.Session)
    session.post.return_value = _http_json_response(_sample_recs_payload())

    # Pick [b] (Beta App at billing_ready) -> Enter to export HTML -> Enter to exit
    inputs = iter(["b", "", ""])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "[a] Alpha App | 2026-12-19 10:00 | Step 1/3 done | Next: Step 2 (Synthetic Billing)" in joined
    assert "[b] Beta App | 2026-12-19 11:00 | Step 2/3 done | Next: Step 3 (Cost Analysis)" in joined
    assert "Resuming 'Beta App'" in joined
    assert "[Step 3/3]" in joined
    assert session.post.call_count == 1
    assert (proj_b_dir / "cost_optimization_report.json").is_file()
    assert (proj_b_dir / "cost_optimization_report.html").is_file()


def test_option_4_at_billing_ready_prompts_step_3_and_classic_menu_loops(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    proj_dir = settings.data_dir / "paused-app_20261219-120000"
    proj_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "project_profile.json").write_text(json.dumps(_sample_profile("Paused App")), encoding="utf-8")
    (proj_dir / "mock_billing.json").write_text(json.dumps(_sample_billing_payload()), encoding="utf-8")

    session = Mock(spec=requests.Session)
    session.post.return_value = _http_json_response(_sample_recs_payload())

    # In --menu mode: Option 4 -> select 1 (blocked), then Option 2 -> select 1 -> Step 3 -> Export("") -> Done(""), then Option 4 exports, then Exit
    inputs = iter(["4", "1", "2", "1", "", "", "4", "5"])
    outputs: list[str] = []

    run_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "[Locked] Complete Step 3 for 'Paused App' first (Option 2)." in joined
    assert session.post.call_count == 1
    assert "--- Exported Cost Optimization Report: Paused App ---" in joined
    assert "Goodbye!" in joined


def test_option_2_on_completed_project_confirms_before_rerunning(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    proj_dir = settings.data_dir / "done-app_20261219-090000"
    proj_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "project_profile.json").write_text(json.dumps(_sample_profile("Done App")), encoding="utf-8")
    (proj_dir / "mock_billing.json").write_text(json.dumps(_sample_billing_payload()), encoding="utf-8")
    (proj_dir / "cost_optimization_report.json").write_text(
        json.dumps({
            "project_name": "Done App",
            "analysis": {
                "total_monthly_cost": 4800,
                "budget": 5000,
                "budget_variance": -200,
                "service_costs": {"AWS-compute": 1200, "AWS-database": 1200, "AWS-storage": 800, "AWS-networking": 800, "AWS-monitoring": 800},
                "high_cost_services": {"AWS-compute": 1200, "AWS-database": 1200},
                "is_over_budget": False,
            },
            "recommendations": _sample_recs_payload()["recommendations"],
            "summary": {"total_potential_savings": 1200, "savings_percentage": 25.0, "recommendations_count": 6, "high_impact_recommendations": 0},
        }),
        encoding="utf-8",
    )

    session = Mock(spec=requests.Session)
    # Startup Option 2 -> select 1 -> Enter cancels without calling LLM -> Option 5 exits
    inputs = iter(["2", "1", "", "5"])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert session.post.call_count == 0
    assert "Goodbye!" in joined


def test_startup_caps_incomplete_shortcuts_at_26_and_notes_overflow(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    for i in range(28):
        proj_dir = settings.data_dir / f"proj-{i:02d}_20261219-10{i:02d}00"
        proj_dir.mkdir(parents=True, exist_ok=True)
        profile_path = proj_dir / "project_profile.json"
        profile_path.write_text(json.dumps(_sample_profile(f"Proj {i:02d}")), encoding="utf-8")
        ts = 1_700_000_000 + i * 10
        os.utime(profile_path, (ts, ts))

    session = Mock(spec=requests.Session)
    inputs = iter(["5"])
    outputs: list[str] = []

    run_continuous_cli(
        settings=settings,
        llm_client=LLMClient(settings, session=session),
        input_fn=lambda _: next(inputs),
        output_fn=outputs.append,
    )

    joined = "\n".join(outputs)
    assert "[a] Proj 27 |" in joined
    assert "[z] Proj 02 |" in joined
    assert "Proj 01" not in joined
    assert "Proj 00" not in joined
    assert "... and 2 more (use Option 2 to browse all)" in joined
