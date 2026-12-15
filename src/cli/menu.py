"""Continuous, checkpoint-resumable CLI workflow (with optional `--menu` fallback)."""

import json
from typing import Callable

from src.core.config import Settings, load_settings
from src.core.exceptions import CostOptimizerError
from src.core.llm_client import LLMClient
from src.core.models import BillingRecord, CostOptimizationReport, ProjectProfile
from src.pipeline.billing_generator import generate_mock_billing, load_project_profile
from src.pipeline.cost_analyzer import load_mock_billing
from src.pipeline.profile_extractor import extract_project_profile
from src.pipeline.recommender import load_cost_report, run_complete_cost_analysis

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]


def read_multiline_description(
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
    initial_line: str | None = None,
) -> str:
    """Collect a multi-line project description from the terminal.

    Stops when the user types `END` on its own line or presses Enter twice consecutively.
    """
    if initial_line is None:
        output_fn("\nEnter or paste your project description.")
        output_fn("Type 'END' on a new line (or press Enter twice) to submit:\n")
        lines: list[str] = []
    else:
        output_fn("(Continue typing, or type 'END' / press Enter twice to submit)")
        lines = [initial_line]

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


def _format_budget_status(total_cost: float, budget: float) -> str:
    variance = round(total_cost - budget, 2)
    variance_pct = round((abs(variance) / budget) * 100, 1) if budget else 0.0
    if variance > 0:
        return f"OVER budget by INR {variance:.2f} (+{variance_pct}%)"
    if variance < 0:
        return f"UNDER budget by INR {abs(variance):.2f} (-{variance_pct}%)"
    return "ON budget (INR 0.00 variance)"


def print_billing_summary(
    profile: ProjectProfile,
    records: list[BillingRecord],
    settings: Settings,
    output_fn: OutputFn = print,
) -> None:
    """Display PDF-style synthetic billing JSON and category percentage breakdown."""
    total_cost = round(sum(r.cost_inr for r in records), 2)
    budget_status = _format_budget_status(total_cost, profile.budget_inr_per_month)

    by_category_cost: dict[str, float] = {}
    for record in records:
        by_category_cost[record.category] = round(
            by_category_cost.get(record.category, 0.0) + record.cost_inr, 2
        )

    month = records[0].month if records else "N/A"
    output_fn(f"\n--- Synthetic Billing ({len(records)} records | {month}) ---")
    output_fn(f"Project        : {profile.name}")
    output_fn(f"Monthly Budget : INR {profile.budget_inr_per_month} ({profile.budget_source})")
    output_fn(f"Total Billing  : INR {total_cost:.2f} ({budget_status})\n")
    output_fn(
        json.dumps([record.to_dict() for record in records], indent=2, ensure_ascii=False)
    )
    output_fn("\nCategory Percentage Breakdown:")
    for category, subtotal in by_category_cost.items():
        share = round((subtotal / total_cost) * 100, 1) if total_cost else 0.0
        output_fn(f"  - {category.capitalize():<12}: INR {subtotal:>8.2f} ({share}%)")
    output_fn(f"\nSaved billing -> {settings.mock_billing_path}\n")


def print_cost_analysis(
    report: CostOptimizationReport,
    settings: Settings,
    output_fn: OutputFn = print,
) -> None:
    """Display PDF-style cost analysis JSON and savings target summary."""
    analysis = report.analysis
    summary = report.summary
    status = _format_budget_status(analysis.total_monthly_cost, analysis.budget)
    optimized_cost = round(analysis.total_monthly_cost - summary.total_potential_savings, 2)

    output_fn(f"\n--- Cost Analysis: {report.project_name} ---")
    output_fn(f"Budget Status : {status}")
    output_fn(
        f"Savings       : INR {summary.total_potential_savings:.2f} "
        f"({summary.savings_percentage:.2f}% off Synthetic Billing: "
        f"INR {analysis.total_monthly_cost:.2f} -> INR {optimized_cost:.2f})\n"
    )
    output_fn(
        json.dumps(
            {
                "project_name": report.project_name,
                "analysis": analysis.to_dict(),
                "summary": summary.to_dict(),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    output_fn(f"\nSaved report -> {settings.cost_report_path}\n")


def print_recommendations(
    report: CostOptimizationReport,
    output_fn: OutputFn = print,
) -> None:
    """Display full PDF-style cost optimization report JSON (Pages 3-6)."""
    summary = report.summary
    total_billing = report.analysis.total_monthly_cost
    optimized_billing = round(total_billing - summary.total_potential_savings, 2)

    output_fn(
        f"\n--- Cost Optimization Report ({summary.recommendations_count} recommendations) ---"
    )
    output_fn(
        f"Synthetic Billing: INR {total_billing:.2f} -> Optimized: INR {optimized_billing:.2f} "
        f"(-{summary.savings_percentage:.2f}% / INR {summary.total_potential_savings:.2f} saved) | "
        f"Budget: INR {report.analysis.budget:.2f}\n"
    )
    output_fn(json.dumps(report.to_dict(), indent=2, ensure_ascii=False))
    output_fn("")


def _clear_downstream_artifacts(settings: Settings) -> None:
    """Remove stale billing and report files when a brand-new project profile is entered."""
    settings.mock_billing_path.unlink(missing_ok=True)
    settings.cost_report_path.unlink(missing_ok=True)


def detect_session_state(settings: Settings) -> str:
    """Detect the furthest completed stage saved on disk."""
    if not settings.project_profile_path.is_file():
        return "empty"
    if not settings.mock_billing_path.is_file():
        return "profile_ready"
    if not settings.cost_report_path.is_file():
        return "billing_ready"
    return "report_ready"


def _describe_saved_session(settings: Settings, state: str, output_fn: OutputFn) -> None:
    project_name = "Saved project"
    try:
        project_name = load_project_profile(settings.project_profile_path).name
    except CostOptimizerError:
        pass

    saved_parts = ["Profile"]
    if state in {"billing_ready", "report_ready"}:
        saved_parts.append("Billing")
    if state == "report_ready":
        saved_parts.append("Report")

    folder = settings.data_dir.name or str(settings.data_dir)
    output_fn(f"\n[Saved in {folder}/: {project_name} | {', '.join(saved_parts)}]")


def handle_enter_description(
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
    initial_line: str | None = None,
) -> ProjectProfile | None:
    """Step 1: Collect description, extract profile, and allow assumption refinement."""
    description = read_multiline_description(
        input_fn=input_fn,
        output_fn=output_fn,
        initial_line=initial_line,
    )
    if not description:
        output_fn("\n[Notice] No description entered.\n")
        return None

    output_fn("\n[Step 1/3] Extracting project profile via LLM...")
    profile = extract_project_profile(description, llm_client, settings)
    _clear_downstream_artifacts(settings)
    print_project_profile(profile, settings, output_fn=output_fn)

    while True:
        try:
            clarification = input_fn(
                "Accept these assumptions? Press Enter to continue, "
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
        _clear_downstream_artifacts(settings)
        print_project_profile(profile, settings, output_fn=output_fn)

    return profile


def _confirm_proceed_to_step_3(
    input_fn: InputFn,
    output_fn: OutputFn,
) -> bool:
    while True:
        try:
            answer = (
                input_fn(
                    "Press Enter to proceed to Step 3 (Cost Analysis & Recommendations), "
                    "or type 'n' to stop here [Y/n]: "
                )
                .strip()
                .lower()
            )
        except EOFError:
            return False

        if answer in {"", "y", "yes"}:
            return True
        if answer in {"n", "no"}:
            return False
        output_fn("[Invalid choice] Enter 'y' to run Step 3 or 'n' to stop here.")


def _run_from_stage(
    state: str,
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
    initial_line: str | None = None,
) -> None:
    """Execute the pipeline from `state`, confirming with the user before Step 3."""
    if state == "empty":
        profile = handle_enter_description(
            settings=settings,
            llm_client=llm_client,
            input_fn=input_fn,
            output_fn=output_fn,
            initial_line=initial_line,
        )
        if profile is None:
            return
        state = "profile_ready"

    if state == "profile_ready":
        output_fn("[Step 2/3] Generating realistic synthetic billing via LLM...")
        profile, records = generate_mock_billing(llm_client=llm_client, settings=settings)
        print_billing_summary(profile, records, settings, output_fn=output_fn)
        if not _confirm_proceed_to_step_3(input_fn, output_fn):
            output_fn(
                "\n[Paused] Synthetic billing is saved. "
                "Re-run and type 'r' anytime to resume at Step 3.\n"
            )
            return
        state = "billing_ready"
    elif state == "billing_ready":
        profile = load_project_profile(settings.project_profile_path)
        records = load_mock_billing(settings.mock_billing_path)
        print_billing_summary(profile, records, settings, output_fn=output_fn)

    if state == "billing_ready":
        output_fn("[Step 3/3] Analyzing costs and generating multi-cloud recommendations via LLM...")
        _, _, report, _ = run_complete_cost_analysis(llm_client=llm_client, settings=settings)
        print_cost_analysis(report, settings, output_fn=output_fn)
        print_recommendations(report, output_fn=output_fn)
        return

    if state == "report_ready":
        output_fn("\nLoading completed session report...")
        report = load_cost_report(settings.cost_report_path)
        print_cost_analysis(report, settings, output_fn=output_fn)
        print_recommendations(report, output_fn=output_fn)


def _print_main_menu(output_fn: OutputFn) -> None:
    output_fn("Menu options:")
    output_fn("  1. Enter new project description.")
    output_fn("  2. Run Complete Cost Analysis.")
    output_fn("  3. View Recommendations.")
    output_fn("  4. Export Report.")
    output_fn("  5. Exit.")


def _handle_menu_choice(
    choice: str,
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> bool:
    """Handle numbered menu options 1-5. Returns False when the user chooses to exit."""
    if choice == "1":
        handle_enter_description(
            settings=settings,
            llm_client=llm_client,
            input_fn=input_fn,
            output_fn=output_fn,
        )
    elif choice == "2":
        handle_run_complete_analysis(
            settings=settings,
            llm_client=llm_client,
            output_fn=output_fn,
        )
    elif choice == "3":
        handle_view_recommendations(
            settings=settings,
            output_fn=output_fn,
        )
    elif choice == "4":
        output_fn("\n[Coming Soon] Report export will be added in Module 4.\n")
    elif choice in {"5", "0", "q", "quit", "exit"}:
        output_fn("\nGoodbye!")
        return False
    return True


def run_continuous_cli(
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
) -> None:
    """Run startup menu with continuous flow, direct idea typing, and checkpoint resume."""
    output_fn("=== AI-Powered Cloud Cost Optimizer ===")
    _print_main_menu(output_fn)
    state = detect_session_state(settings)

    try:
        if state != "empty":
            _describe_saved_session(settings, state, output_fn)
            output_fn(
                "Select (1-5), type 'r' to resume saved step, "
                "or start typing a new project idea:"
            )
        else:
            output_fn(
                "\nSelect (1-5), or start typing your project description "
                "(finish with 'END' or double Enter):"
            )

        while True:
            try:
                first_line = input_fn("")
            except EOFError:
                output_fn("\nGoodbye!")
                return

            cmd = first_line.strip().lower()
            if cmd in {"1", "2", "3", "4", "5", "0", "q", "quit", "exit"}:
                try:
                    keep_running = _handle_menu_choice(
                        choice=cmd,
                        settings=settings,
                        llm_client=llm_client,
                        input_fn=input_fn,
                        output_fn=output_fn,
                    )
                except CostOptimizerError as exc:
                    output_fn(f"\n[Error] {exc}\n")
                    keep_running = True

                if not keep_running:
                    return
                _print_main_menu(output_fn)
                output_fn("\nSelect an option (1-5):")
                continue

            if state != "empty" and cmd in {"r", "resume", "c", "continue"}:
                _run_from_stage(
                    state=state,
                    settings=settings,
                    llm_client=llm_client,
                    input_fn=input_fn,
                    output_fn=output_fn,
                )
                return

            initial_line = first_line if first_line.strip() else None
            _run_from_stage(
                state="empty",
                settings=settings,
                llm_client=llm_client,
                input_fn=input_fn,
                output_fn=output_fn,
                initial_line=initial_line,
            )
            return
    except KeyboardInterrupt:
        output_fn("\n\n[Paused] Progress saved. Re-run and type 'r' to continue from your last step.")
    except CostOptimizerError as exc:
        output_fn(f"\n[Error] {exc}")
        output_fn("[Tip] Re-run and type 'r' to resume from your last saved step or start fresh.\n")


def handle_run_complete_analysis(
    settings: Settings,
    llm_client: LLMClient,
    output_fn: OutputFn = print,
) -> None:
    """Menu option 2 handler: reuse or generate billing, analyze costs, and generate recommendations."""
    if settings.mock_billing_path.is_file():
        output_fn(f"\nReusing existing billing file -> {settings.mock_billing_path}")
        output_fn("Running cost analysis and generating multi-cloud recommendations via LLM...")
    else:
        output_fn("\nGenerating synthetic billing and running complete cost analysis via LLM...")

    profile, records, report, generated_new_billing = run_complete_cost_analysis(
        llm_client=llm_client,
        settings=settings,
    )
    if generated_new_billing:
        print_billing_summary(profile, records, settings, output_fn=output_fn)
    print_cost_analysis(report, settings, output_fn=output_fn)


def handle_view_recommendations(
    settings: Settings,
    output_fn: OutputFn = print,
) -> None:
    """Menu option 3 handler: load saved report and display all recommendations."""
    report = load_cost_report(settings.cost_report_path)
    print_recommendations(report, output_fn=output_fn)


def run_cli(
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
) -> None:
    """Optional menu-driven CLI loop (invoked via `--menu`)."""
    while True:
        output_fn("=== AI-Powered Cloud Cost Optimizer ===")
        _print_main_menu(output_fn)

        try:
            choice = input_fn("\nSelect an option (1-5): ").strip().lower()
        except EOFError:
            output_fn("\nExiting.")
            break

        try:
            keep_running = _handle_menu_choice(
                choice=choice,
                settings=settings,
                llm_client=llm_client,
                input_fn=input_fn,
                output_fn=output_fn,
            )
            if not keep_running:
                break
            if choice not in {"1", "2", "3", "4"}:
                output_fn("\n[Invalid choice] Please enter a number from 1 to 5.\n")
        except CostOptimizerError as exc:
            output_fn(f"\n[Error] {exc}\n")


def main(use_menu: bool = False) -> int:
    """CLI entry point called by `cost_optimizer.py`."""
    try:
        settings = load_settings(require_api_key=True)
    except CostOptimizerError as exc:
        print(f"[Configuration Error] {exc}")
        return 1

    llm_client = LLMClient(settings)
    if use_menu:
        run_cli(settings=settings, llm_client=llm_client)
    else:
        run_continuous_cli(settings=settings, llm_client=llm_client)
    return 0
