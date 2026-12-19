"""Application configuration loaded from environment variables and `.env`."""

from dataclasses import dataclass, replace
import os
from pathlib import Path

from dotenv import load_dotenv

from src.core.exceptions import ConfigurationError

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "openai/gpt-oss-20b"
PLACEHOLDER_KEYS = {
    "",
    "your_groq_api_key_here",
    "your_gemini_api_key_here",
    "your_api_key_here",
    "hf_your_token_here",
}


@dataclass(frozen=True)
class Settings:
    """Runtime settings for LLM access and artifact storage."""

    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_timeout_seconds: int
    llm_temperature: float
    data_dir: Path
    llm_reasoning_effort: str = ""

    @property
    def project_description_path(self) -> Path:
        """Path to the raw plain-English project description file."""
        return self.data_dir / "project_description.txt"

    @property
    def project_profile_path(self) -> Path:
        """Path to the extracted project profile JSON file."""
        return self.data_dir / "project_profile.json"

    @property
    def mock_billing_path(self) -> Path:
        """Path to the generated synthetic billing JSON file."""
        return self.data_dir / "mock_billing.json"

    @property
    def cost_report_path(self) -> Path:
        """Path to the generated cost optimization report JSON file."""
        return self.data_dir / "cost_optimization_report.json"

    @property
    def report_html_path(self) -> Path:
        """Path to the exported self-contained HTML cost optimization report."""
        return self.data_dir / "cost_optimization_report.html"

    def with_data_dir(self, data_dir: Path) -> "Settings":
        """Return a copy of Settings scoped to a specific project directory."""
        return replace(self, data_dir=data_dir)


def _parse_int(value: str, env_name: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise ConfigurationError(f"{env_name} must be an integer, got {value!r}.") from exc


def _parse_float(value: str, env_name: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise ConfigurationError(f"{env_name} must be a number, got {value!r}.") from exc


def load_settings(require_api_key: bool = True, env_file: Path | None = None) -> Settings:
    """Load and validate configuration from `.env` and process environment.

    Args:
        require_api_key: When True, fail fast if `LLM_API_KEY` is missing or placeholder.
        env_file: Optional explicit path to a `.env` file (defaults to `<root>/.env`).
    """
    target_env = env_file if env_file is not None else PROJECT_ROOT / ".env"
    load_dotenv(dotenv_path=target_env, override=False)

    base_url = os.getenv("LLM_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")
    if not base_url:
        raise ConfigurationError("LLM_BASE_URL cannot be empty.")

    api_key = os.getenv("LLM_API_KEY", "").strip()
    if require_api_key and api_key in PLACEHOLDER_KEYS:
        raise ConfigurationError(
            "LLM_API_KEY is missing or still set to a placeholder. "
            "Copy `.env.example` to `.env` and set your API key."
        )

    model = os.getenv("LLM_MODEL", DEFAULT_MODEL).strip()
    if not model:
        raise ConfigurationError("LLM_MODEL cannot be empty.")

    timeout_seconds = _parse_int(os.getenv("LLM_TIMEOUT_SECONDS", "20"), "LLM_TIMEOUT_SECONDS")
    if timeout_seconds <= 0:
        raise ConfigurationError("LLM_TIMEOUT_SECONDS must be greater than 0.")

    temperature = _parse_float(os.getenv("LLM_TEMPERATURE", "0.1"), "LLM_TEMPERATURE")
    if not 0.0 <= temperature <= 2.0:
        raise ConfigurationError("LLM_TEMPERATURE must be between 0.0 and 2.0.")

    raw_data_dir = os.getenv("DATA_DIR", "data").strip() or "data"
    data_path = Path(raw_data_dir)
    if not data_path.is_absolute():
        data_path = PROJECT_ROOT / data_path

    reasoning_effort = os.getenv("LLM_REASONING_EFFORT", "").strip().lower()

    return Settings(
        llm_base_url=base_url,
        llm_api_key=api_key,
        llm_model=model,
        llm_timeout_seconds=timeout_seconds,
        llm_temperature=temperature,
        data_dir=data_path,
        llm_reasoning_effort=reasoning_effort,
    )
