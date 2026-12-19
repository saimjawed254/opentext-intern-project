"""Unit tests for configuration, LLM client, and project profile extraction."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from src.core.config import PROJECT_ROOT, Settings, load_settings
from src.core.exceptions import (
    ConfigurationError,
    LLMRequestError,
    LLMResponseError,
    ProfileExtractionError,
)
from src.core.llm_client import LLMClient, parse_json_content
from src.core.models import ProjectProfile
from src.pipeline.profile_extractor import extract_profile_from_file, extract_project_profile


def test_project_root_resolves_repo_root() -> None:
    assert (PROJECT_ROOT / "cost_optimizer.py").is_file()


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        llm_base_url="https://example.test/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        llm_timeout_seconds=10,
        llm_temperature=0.1,
        data_dir=tmp_path / "samples",
    )


def _mock_http_response(status_code: int, payload: dict) -> Mock:
    response = Mock(spec=requests.Response)
    response.status_code = status_code
    response.json.return_value = payload
    response.text = json.dumps(payload)
    return response


def test_load_settings_missing_api_key_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_API_KEY=your_gemini_api_key_here\n", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="LLM_API_KEY"):
        load_settings(require_api_key=True, env_file=env_file)


def test_parse_json_content_strips_markdown_fences() -> None:
    raw = '```json\n{"name": "Demo", "budget_inr_per_month": 3000}\n```'
    parsed = parse_json_content(raw)
    assert parsed == {"name": "Demo", "budget_inr_per_month": 3000}


def test_parse_json_content_invalid_json_raises_clearly() -> None:
    with pytest.raises(LLMResponseError, match="not valid JSON"):
        parse_json_content("Here is your profile: not valid json")


def _valid_profile_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": "Ecommerce Tool",
        "budget_inr_per_month": 3000,
        "budget_source": "user_provided",
        "budget_note": "Extracted from monthly budget of 3000 INR.",
        "description": "Track top products monthly.",
        "tech_stack": {"Front End": "React", "back-end": "Node.js"},
        "non_functional_requirements": ["Scalability", "scalability", " Cost efficiency "],
        "scale_assumptions": {
            "expected_users": "~1k-5k monthly active users (inferred)",
            "traffic_pattern": "steady web traffic",
            "hosting_preference": "AWS (user-specified)",
        },
        "cloud_components": {
            "compute": "Node.js API server (inferred container/VM)",
            "database": "MongoDB (user-specified)",
            "storage": "Object storage for static assets (inferred)",
            "networking": "Nginx reverse proxy & HTTPS traffic (user-specified)",
            "monitoring": "Basic uptime and API logs (inferred)",
        },
    }
    payload.update(overrides)
    return payload


def test_project_profile_normalizes_tech_stack_and_nfrs() -> None:
    profile = ProjectProfile.from_dict(
        _valid_profile_payload(
            name="  Ecommerce Tool  ",
            budget_inr_per_month=3000.0,
        )
    )

    assert profile.name == "Ecommerce Tool"
    assert profile.budget_inr_per_month == 3000
    assert isinstance(profile.budget_inr_per_month, int)
    assert profile.tech_stack == {"front_end": "React", "back_end": "Node.js"}
    assert profile.non_functional_requirements == ["Scalability", "Cost efficiency"]
    assert set(profile.cloud_components) == {
        "compute",
        "database",
        "storage",
        "networking",
        "monitoring",
    }


@pytest.mark.parametrize(
    "bad_payload",
    [
        [],
        {"name": "", "budget_inr_per_month": 3000},
        _valid_profile_payload(budget_inr_per_month=0),
        _valid_profile_payload(budget_source="unknown_source"),
        _valid_profile_payload(
            cloud_components={
                "compute": "API",
                "database": "DB",
                "storage": "S3",
                "networking": "LB",
            }
        ),
        _valid_profile_payload(
            scale_assumptions={"expected_users": "1k"}
        ),
    ],
)
def test_project_profile_rejects_invalid_payloads(bad_payload: object) -> None:
    with pytest.raises(LLMResponseError):
        ProjectProfile.from_dict(bad_payload)


def test_extract_project_profile_saves_files_with_estimated_budget(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    llm_payload = _valid_profile_payload(
        name="Internal Support Portal",
        budget_inr_per_month=12000,
        budget_source="llm_estimated",
        budget_note=(
            "Budget was not mentioned in the description; generated a standard "
            "monthly INR budget estimate for this kind of task."
        ),
        description="An internal ticket portal using React, FastAPI, and PostgreSQL.",
        tech_stack={"frontend": "React", "backend": "FastAPI", "database": "PostgreSQL"},
        non_functional_requirements=["Reliability"],
    )
    session = Mock(spec=requests.Session)
    session.post.return_value = _mock_http_response(
        200,
        {"choices": [{"message": {"content": json.dumps(llm_payload)}}]},
    )

    client = LLMClient(settings, session=session)
    profile = extract_project_profile(
        "Build an internal ticket portal using React, FastAPI, and PostgreSQL for reliability.",
        client,
        settings,
    )

    assert profile.budget_source == "llm_estimated"
    assert settings.project_description_path.is_file()
    assert settings.project_profile_path.is_file()

    saved_json = json.loads(settings.project_profile_path.read_text(encoding="utf-8"))
    assert saved_json["name"] == "Internal Support Portal"
    assert saved_json["budget_inr_per_month"] == 12000
    assert "cloud_components" in saved_json
    assert "scale_assumptions" in saved_json


def test_extract_project_profile_empty_input_fails_before_llm_call(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    client = LLMClient(settings, session=session)

    with pytest.raises(ProfileExtractionError, match="cannot be empty"):
        extract_project_profile("   \n  ", client, settings)

    session.post.assert_not_called()


def test_extract_profile_from_file_and_http_error(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    desc_path = tmp_path / "desc.txt"
    desc_path.write_text("Simple blog with Django and SQLite, budget 2k/month.", encoding="utf-8")

    session = Mock(spec=requests.Session)
    session.post.return_value = _mock_http_response(
        401, {"error": {"message": "Invalid API key"}}
    )
    client = LLMClient(settings, session=session)

    with pytest.raises(LLMRequestError, match=r"HTTP 401.*Invalid API key"):
        extract_profile_from_file(desc_path, client, settings.project_profile_path)
    assert session.post.call_count == 1


def test_chat_validated_json_retries_with_stricter_instructions_on_validation_error(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path)
    invalid_resp = _mock_http_response(
        200,
        {"choices": [{"message": {"content": '{"name": "", "budget_inr_per_month": 0}'}}]},
    )
    valid_resp = _mock_http_response(
        200,
        {"choices": [{"message": {"content": json.dumps(_valid_profile_payload())}}]},
    )

    session = Mock(spec=requests.Session)
    session.post.side_effect = [invalid_resp, valid_resp]

    client = LLMClient(settings, session=session)
    profile = extract_project_profile("Ecommerce tool with React and Node.js, budget 3k.", client, settings)

    assert profile.name == "Ecommerce Tool"
    assert session.post.call_count == 2
    retry_payload = session.post.call_args_list[1].kwargs["json"]
    retry_user_prompt = retry_payload["messages"][1]["content"]
    assert "RETRY WITH STRICTER INSTRUCTIONS" in retry_user_prompt


def test_chat_validated_json_fails_after_exhausting_retry(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    bad_resp_1 = _mock_http_response(200, {"choices": [{"message": {"content": "not json"}}]})
    bad_resp_2 = _mock_http_response(200, {"choices": [{"message": {"content": "still not json"}}]})

    session = Mock(spec=requests.Session)
    session.post.side_effect = [bad_resp_1, bad_resp_2]

    client = LLMClient(settings, session=session)
    with pytest.raises(LLMResponseError, match="not valid JSON"):
        extract_project_profile("Build a notes app", client, settings)
    assert session.post.call_count == 2


def test_llm_client_fails_immediately_on_timeout_and_503(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)

    timeout_session = Mock(spec=requests.Session)
    timeout_session.post.side_effect = requests.Timeout("read timed out")
    with pytest.raises(LLMRequestError, match="timed out after 10s"):
        LLMClient(settings, session=timeout_session).chat_json("sys", "user")
    assert timeout_session.post.call_count == 1

    busy_session = Mock(spec=requests.Session)
    busy_session.post.return_value = _mock_http_response(503, {"error": {"message": "High demand"}})
    with pytest.raises(LLMRequestError, match=r"HTTP 503.*High demand"):
        LLMClient(settings, session=busy_session).chat_json("sys", "user")
    assert busy_session.post.call_count == 1


def test_llm_client_includes_reasoning_effort_only_when_configured(tmp_path: Path) -> None:
    base_settings = _make_settings(tmp_path)
    session = Mock(spec=requests.Session)
    session.post.return_value = _mock_http_response(
        200, {"choices": [{"message": {"content": '{"ok": true}'}}]}
    )

    LLMClient(base_settings, session=session).chat_json("sys", "user")
    assert "reasoning_effort" not in session.post.call_args.kwargs["json"]

    reasoning_settings = Settings(
        llm_base_url=base_settings.llm_base_url,
        llm_api_key=base_settings.llm_api_key,
        llm_model="openai/gpt-oss-20b",
        llm_timeout_seconds=10,
        llm_temperature=0.1,
        data_dir=base_settings.data_dir,
        llm_reasoning_effort="low",
    )
    LLMClient(reasoning_settings, session=session).chat_json("sys", "user")
    assert session.post.call_args.kwargs["json"]["reasoning_effort"] == "low"
