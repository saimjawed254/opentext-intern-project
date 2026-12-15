"""Stage 2: Generate realistic, budget-aware synthetic cloud billing via LLM."""

from datetime import datetime
import json
from pathlib import Path

from src.core.config import Settings
from src.core.exceptions import BillingGenerationError
from src.core.llm_client import LLMClient
from src.core.models import BillingRecord, ProjectProfile, validate_billing_records
from src.core.storage import load_validated_json, write_json
from src.pipeline.prompts import BILLING_SYSTEM_PROMPT, build_billing_user_prompt


def load_project_profile(profile_path: Path) -> ProjectProfile:
    """Load and validate `project_profile.json` from disk."""
    return load_validated_json(
        file_path=profile_path,
        validator=ProjectProfile.from_dict,
        error_cls=BillingGenerationError,
        label="Project profile",
        missing_hint="Run Option 1 first.",
    )


def save_mock_billing(records: list[BillingRecord], output_path: Path) -> Path:
    """Serialize validated billing records as a JSON array to `mock_billing.json`."""
    return write_json([record.to_dict() for record in records], output_path)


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
