"""Stage 2: Generate realistic, budget-aware synthetic cloud billing via LLM."""

from datetime import datetime
import json
from pathlib import Path

from src.core.config import Settings
from src.core.exceptions import BillingGenerationError, LLMResponseError
from src.core.llm_client import LLMClient
from src.core.models import BillingRecord, ProjectProfile, validate_billing_records
from src.pipeline.prompts import BILLING_SYSTEM_PROMPT, build_billing_user_prompt


def load_project_profile(profile_path: Path) -> ProjectProfile:
    """Load and validate `project_profile.json` from disk."""
    if not profile_path.is_file():
        raise BillingGenerationError(
            f"Project profile not found at {profile_path}. Run Option 1 first."
        )

    try:
        raw_data = json.loads(profile_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise BillingGenerationError(
            f"Project profile file is not valid JSON ({profile_path}): {exc.msg}."
        ) from exc

    try:
        return ProjectProfile.from_dict(raw_data)
    except LLMResponseError as exc:
        raise BillingGenerationError(f"Saved project profile is invalid: {exc}") from exc


def save_mock_billing(records: list[BillingRecord], output_path: Path) -> Path:
    """Serialize validated billing records as a JSON array to `mock_billing.json`."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(
        [record.to_dict() for record in records],
        indent=2,
        ensure_ascii=False,
    )
    output_path.write_text(serialized + "\n", encoding="utf-8")
    return output_path


def generate_mock_billing(
    llm_client: LLMClient,
    settings: Settings,
    profile: ProjectProfile | None = None,
    billing_month: str | None = None,
) -> tuple[ProjectProfile, list[BillingRecord]]:
    """Generate 12-20 synthetic billing records from `profile` or `project_profile.json`."""
    active_profile = profile or load_project_profile(settings.project_profile_path)
    target_month = billing_month or datetime.now().strftime("%Y-%m")
    profile_json = json.dumps(active_profile.to_dict(), indent=2, ensure_ascii=False)

    raw_response = llm_client.chat_json(
        system_prompt=BILLING_SYSTEM_PROMPT,
        user_prompt=build_billing_user_prompt(profile_json, target_month),
    )
    records = validate_billing_records(raw_response)
    save_mock_billing(records, settings.mock_billing_path)
    return active_profile, records
