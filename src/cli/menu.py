"""Menu-driven CLI orchestrator (currently wired for Module 1: Profile Extraction)."""

import json
from typing import Callable

from src.core.config import Settings, load_settings
from src.core.exceptions import CostOptimizerError
from src.core.llm_client import LLMClient
from src.core.models import ProjectProfile
from src.pipeline.profile_extractor import extract_project_profile

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]


def read_multiline_description(
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
) -> str:
    """Collect a multi-line project description from the terminal.

    Stops when the user types `END` on its own line or presses Enter twice consecutively.
    """
    output_fn("\nEnter or paste your project description.")
    output_fn("Type 'END' on a new line (or press Enter twice) to submit:\n")

    lines: list[str] = []
    consecutive_empty = 0

    while True:
        try:
            line = input_fn("")
        except EOFError:
            break

        if line.strip().upper() == "END":
            break

        if line.strip() == "":
            consecutive_empty += 1
            if consecutive_empty >= 2:
                break
            lines.append("")
        else:
            consecutive_empty = 0
            lines.append(line)

    while lines and lines[-1] == "":
        lines.pop()

    return "\n".join(lines).strip()


def print_project_profile(
    profile: ProjectProfile,
    settings: Settings,
    output_fn: OutputFn = print,
) -> None:
    """Display the extracted project profile and saved file paths."""
    output_fn("\n--- Extracted Project Profile ---")
    output_fn(json.dumps(profile.to_dict(), indent=2, ensure_ascii=False))
    output_fn(f"\nSaved description -> {settings.project_description_path}")
    output_fn(f"Saved profile     -> {settings.project_profile_path}\n")


def handle_enter_description(
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
) -> None:
    """Handle menu option 1: collect description, extract profile, and allow assumption refinement."""
    description = read_multiline_description(input_fn=input_fn, output_fn=output_fn)
    if not description:
        output_fn("\n[Notice] No description entered. Returning to menu.\n")
        return

    output_fn("\nExtracting project profile via LLM...")
    profile = extract_project_profile(description, llm_client, settings)
    print_project_profile(profile, settings, output_fn=output_fn)

    while True:
        try:
            clarification = input_fn(
                "Accept these assumptions? Press Enter to confirm, "
                "or type clarifications (e.g., users, database, cloud): "
            ).strip()
        except EOFError:
            break

        if not clarification:
            output_fn("\n[Confirmed] Project profile finalized.\n")
            break

        description = f"{description}\n\nAdditional clarifications:\n- {clarification}"
        output_fn("\nUpdating project profile with your clarifications...")
        profile = extract_project_profile(description, llm_client, settings)
        print_project_profile(profile, settings, output_fn=output_fn)


def run_cli(
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
) -> None:
    """Run the interactive menu loop."""
    while True:
        output_fn("=== AI-Powered Cloud Cost Optimizer ===")
        output_fn("1. Enter a new project description")
        output_fn("2. Run Complete Cost Analysis (Coming in Module 2 & 3)")
        output_fn("3. View Recommendations (Coming in Module 3)")
        output_fn("4. Export Report (Coming in Module 4)")
        output_fn("5. Exit")

        try:
            choice = input_fn("\nSelect an option (1-5): ").strip()
        except EOFError:
            output_fn("\nExiting.")
            break

        if choice == "1":
            try:
                handle_enter_description(
                    settings=settings,
                    llm_client=llm_client,
                    input_fn=input_fn,
                    output_fn=output_fn,
                )
            except CostOptimizerError as exc:
                output_fn(f"\n[Error] {exc}\n")
        elif choice == "2":
            output_fn("\n[Coming Soon] Synthetic billing & cost analysis will be added next.\n")
        elif choice == "3":
            output_fn("\n[Coming Soon] Optimization recommendations will be added in Module 3.\n")
        elif choice == "4":
            output_fn("\n[Coming Soon] Report export will be added in Module 4.\n")
        elif choice in {"5", "0", "q", "exit"}:
            output_fn("\nGoodbye!")
            break
        else:
            output_fn("\n[Invalid choice] Please enter a number from 1 to 5.\n")


def main() -> int:
    """CLI entry point called by `cost_optimizer.py`."""
    try:
        settings = load_settings(require_api_key=True)
    except CostOptimizerError as exc:
        print(f"[Configuration Error] {exc}")
        return 1

    llm_client = LLMClient(settings)
    run_cli(settings=settings, llm_client=llm_client)
    return 0
