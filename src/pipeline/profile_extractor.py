"""Stage 1: Extract a structured ProjectProfile exclusively via LLM."""

from pathlib import Path

from src.core.config import Settings
from src.core.exceptions import ProfileExtractionError
from src.core.llm_client import LLMClient
from src.core.models import ProjectProfile
from src.core.storage import allocate_project_dir, write_json
from src.pipeline.prompts import PROFILE_SYSTEM_PROMPT, build_profile_user_prompt


def save_project_description(description: str, output_path: Path) -> Path:
    """Validate and save the raw plain-English project description to disk."""
    if not isinstance(description, str) or not description.strip():
        raise ProfileExtractionError("Project description cannot be empty.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(description.strip() + "\n", encoding="utf-8")
    return output_path


def save_project_profile(profile: ProjectProfile, output_path: Path) -> Path:
    """Serialize a validated ProjectProfile to formatted JSON on disk."""
    return write_json(profile.to_dict(), output_path)


def _run_extraction(
    description: str,
    llm_client: LLMClient,
    output_path: Path,
) -> ProjectProfile:
    profile = llm_client.chat_validated_json(
        system_prompt=PROFILE_SYSTEM_PROMPT,
        user_prompt=build_profile_user_prompt(description),
        validator=ProjectProfile.from_dict,
    )
    save_project_profile(profile, output_path)
    return profile


def extract_project_profile(
    description: str,
    llm_client: LLMClient,
    settings: Settings,
) -> ProjectProfile:
    """Save the project description, invoke the LLM, validate output, and write JSON.

    Extraction is performed exclusively by the LLM (no rule-based fallbacks).
    """
    save_project_description(description, settings.project_description_path)
    return _run_extraction(description, llm_client, settings.project_profile_path)


def extract_project_profile_to_new_folder(
    description: str,
    llm_client: LLMClient,
    base_settings: Settings,
) -> tuple[ProjectProfile, Settings]:
    """Extract a project profile via LLM and store artifacts in a new `<name>_<timestamp>` folder."""
    if not isinstance(description, str) or not description.strip():
        raise ProfileExtractionError("Project description cannot be empty.")

    profile = llm_client.chat_validated_json(
        system_prompt=PROFILE_SYSTEM_PROMPT,
        user_prompt=build_profile_user_prompt(description),
        validator=ProjectProfile.from_dict,
    )
    project_dir = allocate_project_dir(base_settings.data_dir, profile.name)
    project_settings = base_settings.with_data_dir(project_dir)
    save_project_description(description, project_settings.project_description_path)
    save_project_profile(profile, project_settings.project_profile_path)
    return profile, project_settings


def extract_profile_from_file(
    input_path: Path,
    llm_client: LLMClient,
    output_path: Path,
) -> ProjectProfile:
    """Read an existing project description file and extract its structured profile."""
    if not input_path.is_file():
        raise ProfileExtractionError(f"Project description file not found: {input_path}")

    description = input_path.read_text(encoding="utf-8")
    if not description.strip():
        raise ProfileExtractionError(f"Project description file is empty: {input_path}")

    return _run_extraction(description, llm_client, output_path)
