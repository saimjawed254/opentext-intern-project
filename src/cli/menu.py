"""Menu-driven CLI orchestrator (wired for Module 1: Profile Extraction & Module 2: Synthetic Billing)."""

import json
from typing import Callable

from src.core.config import Settings, load_settings
from src.core.exceptions import CostOptimizerError
from src.core.llm_client import LLMClient
from src.core.models import BillingRecord, ProjectProfile
from src.pipeline.billing_generator import generate_mock_billing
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


def print_billing_summary(
    profile: ProjectProfile,
    records: list[BillingRecord],
    settings: Settings,
    output_fn: OutputFn = print,
) -> None:
    """Display full itemized synthetic billing records, variance, and category totals."""
    total_cost = round(sum(r.cost_inr for r in records), 2)
    variance = round(total_cost - profile.budget_inr_per_month, 2)
    variance_pct = (
        round((abs(variance) / profile.budget_inr_per_month) * 100, 1)
        if profile.budget_inr_per_month
        else 0.0
    )
    if variance > 0:
        budget_status = f"OVER budget by INR {variance:.2f} (+{variance_pct}%)"
    elif variance < 0:
        budget_status = f"UNDER budget by INR {abs(variance):.2f} (-{variance_pct}%)"
    else:
        budget_status = "ON budget (INR 0.00 variance)"

    by_category: dict[str, float] = {}
    for record in records:
        by_category[record.category] = round(
            by_category.get(record.category, 0.0) + record.cost_inr, 2
        )

    month = records[0].month if records else "N/A"
    output_fn(f"\n=== Synthetic Billing Report ({len(records)} records | {month}) ===")
    output_fn(f"Project        : {profile.name}")
    output_fn(f"Monthly Budget : INR {profile.budget_inr_per_month} ({profile.budget_source})")
    output_fn(f"Total Billing  : INR {total_cost:.2f}")
    output_fn(f"Budget Status  : {budget_status}")
    output_fn("\nItemized Billing Records:")
    output_fn("-" * 80)
    for idx, record in enumerate(records, start=1):
        output_fn(
            f"{idx:>2}. [{record.category:<10}] {record.service:<34} | INR {record.cost_inr:>8.2f}"
        )
        output_fn(
            f"    Resource: {record.resource_id} | Region: {record.region} | "
            f"Usage: {record.usage_quantity} {record.unit} ({record.usage_type})"
        )
        output_fn(f"    Desc    : {record.desc}")
    output_fn("-" * 80)
    output_fn("Category Breakdown:")
    for category, subtotal in by_category.items():
        share = round((subtotal / total_cost) * 100, 1) if total_cost else 0.0
        output_fn(f"  - {category:<12}: INR {subtotal:>8.2f} ({share}%)")
    output_fn(f"\nSaved billing -> {settings.mock_billing_path}")
    output_fn("[Note] Full cost analysis & optimization recommendations will be added in Module 3.\n")


def handle_run_billing(
    settings: Settings,
    llm_client: LLMClient,
    output_fn: OutputFn = print,
) -> None:
    """Handle menu option 2 (currently Stage 2: generate synthetic billing from saved profile)."""
    output_fn("\nGenerating realistic synthetic billing via LLM...")
    profile, records = generate_mock_billing(
        llm_client=llm_client,
        settings=settings,
    )
    print_billing_summary(profile, records, settings, output_fn=output_fn)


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
        output_fn("2. Run Complete Cost Analysis (Synthetic Billing active; Analysis in Module 3)")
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
            try:
                handle_run_billing(
                    settings=settings,
                    llm_client=llm_client,
                    output_fn=output_fn,
                )
            except CostOptimizerError as exc:
                output_fn(f"\n[Error] {exc}\n")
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
