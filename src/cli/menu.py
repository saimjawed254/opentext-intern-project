"""Sequential CLI workflow with timestamped project folders and an on-demand context menu."""

import json
from string import ascii_lowercase
from typing import Callable

from src.core.config import Settings, load_settings
from src.core.exceptions import CostOptimizerError
from src.core.llm_client import LLMClient
from src.core.models import BillingRecord, CostOptimizationReport, ProjectProfile
from src.core.storage import (
    SavedProject,
    detect_session_state,
    discover_saved_projects,
)
from src.pipeline.billing_generator import generate_mock_billing, load_project_profile
from src.pipeline.profile_extractor import (
    extract_project_profile,
    extract_project_profile_to_new_folder,
)
from src.pipeline.recommender import load_cost_report, run_complete_cost_analysis
from src.pipeline.report_exporter import export_html_report

InputFn = Callable[[str], str]
OutputFn = Callable[[str], None]

_STAGE_DESCRIPTIONS: dict[str, str] = {
    "profile_ready": "Step 1/3 done | Next: Step 2 (Synthetic Billing)",
    "billing_ready": "Step 2/3 done | Next: Step 3 (Cost Analysis)",
    "report_ready": "Complete (Analysis & Report ready)",
}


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
    output_fn(f"\nProject folder    -> {settings.data_dir}")
    output_fn(f"Saved description -> {settings.project_description_path}")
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
    """Display synthetic billing JSON and category percentage breakdown."""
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
    """Display concise deterministic cost analysis summary (before full recommendations JSON)."""
    analysis = report.analysis
    summary = report.summary
    status = _format_budget_status(analysis.total_monthly_cost, analysis.budget)
    optimized_cost = round(analysis.total_monthly_cost - summary.total_potential_savings, 2)

    output_fn(f"\n--- Cost Analysis Summary: {report.project_name} ---")
    output_fn(f"Budget Status   : {status}")
    output_fn(
        f"Savings Target  : INR {summary.total_potential_savings:.2f} "
        f"({summary.savings_percentage:.2f}% off INR {analysis.total_monthly_cost:.2f} -> INR {optimized_cost:.2f})"
    )
    high_cost_str = ", ".join(
        f"{svc} (INR {cost})" for svc, cost in analysis.high_cost_services.items()
    )
    if high_cost_str:
        output_fn(f"Top Cost Drivers: {high_cost_str}")
    output_fn(f"Saved report    -> {settings.cost_report_path}")


def print_recommendations(
    report: CostOptimizationReport,
    output_fn: OutputFn = print,
) -> None:
    """Display full cost optimization report JSON."""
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
    """Remove stale billing and report files when regenerating earlier stages."""
    settings.mock_billing_path.unlink(missing_ok=True)
    settings.cost_report_path.unlink(missing_ok=True)
    settings.report_html_path.unlink(missing_ok=True)


def _prompt_yes_no(
    prompt: str,
    input_fn: InputFn,
    output_fn: OutputFn,
    default: bool = True,
) -> bool:
    while True:
        try:
            answer = input_fn(prompt).strip().lower()
        except EOFError:
            return False

        if answer == "":
            return default
        if answer in {"y", "yes"}:
            return True
        if answer in {"n", "no"}:
            return False
        output_fn("[Invalid choice] Please enter 'y' or 'n'.")


def _ask_continue_or_menu(prompt: str, input_fn: InputFn) -> str:
    """Return `'menu'` if user asks for the menu (`m`/`menu`), otherwise `'continue'`."""
    try:
        answer = input_fn(prompt).strip().lower()
    except EOFError:
        return "eof"
    if answer in {"m", "menu"}:
        return "menu"
    return "continue"


def _refine_profile_loop(
    description: str,
    llm_client: LLMClient,
    project_settings: Settings,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    while True:
        try:
            clarification = input_fn(
                "Accept these assumptions? Press Enter to confirm, "
                "or type clarifications (e.g., users, database, cloud): "
            ).strip()
        except EOFError:
            return

        if not clarification:
            output_fn("\n[Confirmed] Project profile finalized.\n")
            return

        description = f"{description}\n\nAdditional clarifications:\n- {clarification}"
        output_fn("\nUpdating project profile with your clarifications...")
        profile = extract_project_profile(description, llm_client, project_settings)
        _clear_downstream_artifacts(project_settings)
        print_project_profile(profile, project_settings, output_fn=output_fn)


def _run_step_1_new_project(
    base_settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn,
    output_fn: OutputFn,
    initial_line: str | None = None,
) -> Settings | None:
    description = read_multiline_description(
        input_fn=input_fn,
        output_fn=output_fn,
        initial_line=initial_line,
    )
    if not description:
        output_fn("\n[Notice] No description entered.\n")
        return None

    output_fn("\n[Step 1/3] Extracting project profile via LLM...")
    profile, project_settings = extract_project_profile_to_new_folder(
        description=description,
        llm_client=llm_client,
        base_settings=base_settings,
    )
    print_project_profile(profile, project_settings, output_fn=output_fn)
    _refine_profile_loop(description, llm_client, project_settings, input_fn, output_fn)
    return project_settings


def _run_step_2(
    project_settings: Settings,
    llm_client: LLMClient,
    output_fn: OutputFn,
) -> None:
    output_fn("[Step 2/3] Generating realistic synthetic billing via LLM...")
    profile, records = generate_mock_billing(llm_client=llm_client, settings=project_settings)
    print_billing_summary(profile, records, project_settings, output_fn=output_fn)


def _run_step_3(
    project_settings: Settings,
    llm_client: LLMClient,
    output_fn: OutputFn,
) -> CostOptimizationReport:
    output_fn("[Step 3/3] Analyzing costs and generating multi-cloud recommendations via LLM...")
    _, _, report, _ = run_complete_cost_analysis(llm_client=llm_client, settings=project_settings)
    print_cost_analysis(report, project_settings, output_fn=output_fn)
    print_recommendations(report, output_fn=output_fn)
    return report


def _print_saved_files_summary(
    project_settings: Settings,
    project_name: str,
    output_fn: OutputFn,
) -> None:
    """Print a final summary listing all saved artifacts in the project folder."""
    output_fn(f"=== All Files Saved: {project_name} ===")
    output_fn(f"  Project Folder : {project_settings.data_dir}")
    if project_settings.project_description_path.is_file():
        output_fn(f"  Description    : {project_settings.project_description_path}")
    if project_settings.project_profile_path.is_file():
        output_fn(f"  Profile        : {project_settings.project_profile_path}")
    if project_settings.mock_billing_path.is_file():
        output_fn(f"  Billing        : {project_settings.mock_billing_path}")
    if project_settings.cost_report_path.is_file():
        output_fn(f"  Report (JSON)  : {project_settings.cost_report_path}")
    if project_settings.report_html_path.is_file():
        output_fn(f"  Report (HTML)  : {project_settings.report_html_path}")
    output_fn("")


def _export_and_print_summary(
    project_settings: Settings,
    output_fn: OutputFn,
) -> None:
    report, html_path = export_html_report(project_settings)
    summary = report.summary
    optimized_cost = round(report.analysis.total_monthly_cost - summary.total_potential_savings, 2)
    output_fn(f"\n--- Exported Cost Optimization Report: {report.project_name} ---")
    output_fn(
        f"Savings Summary : INR {summary.total_potential_savings:.2f} "
        f"({summary.savings_percentage:.2f}% off INR {report.analysis.total_monthly_cost:.2f} -> INR {optimized_cost:.2f})"
    )
    output_fn(f"HTML Report     -> {html_path}\n")
    _print_saved_files_summary(project_settings, report.project_name, output_fn)


def _run_sequential_project(
    project_settings: Settings,
    base_settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn,
    output_fn: OutputFn,
    just_finished_step_1: bool = False,
    offer_export_first: bool = False,
) -> None:
    """Advance a project sequentially (`1 -> 2 -> 3 -> Export HTML`), opening context menu on `'m'`."""
    active = project_settings

    while True:
        state = detect_session_state(active)

        if state == "profile_ready":
            if just_finished_step_1:
                just_finished_step_1 = False
                nav = _ask_continue_or_menu(
                    "Press Enter to continue to Step 2 (Billing), or 'm' for menu: ",
                    input_fn,
                )
                if nav == "eof":
                    output_fn("\n[Paused] Progress saved.\n")
                    return
                if nav == "menu":
                    next_action = _open_context_menu(active, base_settings, llm_client, input_fn, output_fn)
                    if next_action is None:
                        return
                    active, just_finished_step_1 = next_action
                    continue

            _run_step_2(active, llm_client, output_fn)
            state = "billing_ready"

        if state == "billing_ready":
            nav = _ask_continue_or_menu(
                "Press Enter to continue to Step 3 (Analysis), or 'm' for menu: ",
                input_fn,
            )
            if nav == "eof":
                output_fn("\n[Paused] Progress saved.\n")
                return
            if nav == "menu":
                next_action = _open_context_menu(active, base_settings, llm_client, input_fn, output_fn)
                if next_action is None:
                    return
                active, just_finished_step_1 = next_action
                continue

            _run_step_3(active, llm_client, output_fn)
            offer_export_first = True
            state = "report_ready"

        if state == "report_ready":
            if offer_export_first or not active.report_html_path.is_file():
                offer_export_first = False
                nav = _ask_continue_or_menu(
                    "Press Enter to export HTML report, or 'm' for menu: ",
                    input_fn,
                )
                if nav == "eof":
                    report = load_cost_report(active.cost_report_path)
                    _print_saved_files_summary(active, report.project_name, output_fn)
                    return
                if nav == "menu":
                    next_action = _open_context_menu(active, base_settings, llm_client, input_fn, output_fn)
                    if next_action is None:
                        return
                    active, just_finished_step_1 = next_action
                    continue
                _export_and_print_summary(active, output_fn)

            nav = _ask_continue_or_menu(
                "Done! Press Enter to exit, or 'm' for menu: ",
                input_fn,
            )
            if nav != "menu":
                output_fn("\nGoodbye!")
                return
            next_action = _open_context_menu(active, base_settings, llm_client, input_fn, output_fn)
            if next_action is None:
                return
            active, just_finished_step_1 = next_action


def _open_context_menu(
    active: Settings,
    base_settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> tuple[Settings, bool] | None:
    """Display ONLY actions valid at the project's current checkpoint.

    Returns:
        `(project_settings, just_finished_step_1)` to continue sequential flow,
        or `None` when the user exits.
    """
    while True:
        state = detect_session_state(active)
        profile = load_project_profile(active.project_profile_path)

        if state == "profile_ready":
            output_fn(f"\n--- Menu | {profile.name} (Step 1/3 complete) ---")
            output_fn("  1. Continue to Step 2 (Synthetic Billing)")
            output_fn("  2. Refine project profile clarifications")
            output_fn("  3. Start a new project")
            output_fn("  4. Exit")
            choice = _read_menu_choice(4, input_fn, output_fn)
            if choice is None or choice == "4":
                output_fn("\nGoodbye!")
                return None
            if choice == "1":
                return active, False
            if choice == "2":
                existing_desc = (
                    active.project_description_path.read_text(encoding="utf-8").strip()
                    if active.project_description_path.is_file()
                    else profile.description
                )
                _refine_profile_loop(existing_desc, llm_client, active, input_fn, output_fn)
                continue
            if choice == "3":
                new_settings = _run_step_1_new_project(base_settings, llm_client, input_fn, output_fn)
                if new_settings is not None:
                    return new_settings, True
                continue

        elif state == "billing_ready":
            output_fn(f"\n--- Menu | {profile.name} (Step 2/3 complete) ---")
            output_fn("  1. Continue to Step 3 (Cost Analysis & Recommendations)")
            output_fn("  2. Regenerate Synthetic Billing (Step 2)")
            output_fn("  3. Start a new project")
            output_fn("  4. Exit")
            choice = _read_menu_choice(4, input_fn, output_fn)
            if choice is None or choice == "4":
                output_fn("\nGoodbye!")
                return None
            if choice == "1":
                _run_step_3(active, llm_client, output_fn)
                return active, False
            if choice == "2":
                _clear_downstream_artifacts(active)
                _run_step_2(active, llm_client, output_fn)
                return active, False
            if choice == "3":
                new_settings = _run_step_1_new_project(base_settings, llm_client, input_fn, output_fn)
                if new_settings is not None:
                    return new_settings, True
                continue

        else:  # report_ready
            output_fn(f"\n--- Menu | {profile.name} (Complete) ---")
            output_fn("  1. View Recommendations (JSON)")
            output_fn("  2. Export Report (HTML)")
            output_fn("  3. Re-run Cost Analysis (Step 3)")
            output_fn("  4. Regenerate Billing & Analysis (Steps 2-3)")
            output_fn("  5. Start a new project")
            output_fn("  6. Exit")
            choice = _read_menu_choice(6, input_fn, output_fn)
            if choice is None or choice == "6":
                output_fn("\nGoodbye!")
                return None
            if choice == "1":
                report = load_cost_report(active.cost_report_path)
                print_recommendations(report, output_fn=output_fn)
                return active, False
            if choice == "2":
                _export_and_print_summary(active, output_fn)
                return active, False
            if choice == "3":
                _run_step_3(active, llm_client, output_fn)
                return active, False
            if choice == "4":
                _clear_downstream_artifacts(active)
                _run_step_2(active, llm_client, output_fn)
                return active, False
            if choice == "5":
                new_settings = _run_step_1_new_project(base_settings, llm_client, input_fn, output_fn)
                if new_settings is not None:
                    return new_settings, True
                continue


def _read_menu_choice(
    max_option: int,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> str | None:
    while True:
        try:
            raw = input_fn(f"\nSelect an option (1-{max_option}): ").strip().lower()
        except EOFError:
            return None
        if raw in {"q", "quit", "exit"}:
            return str(max_option)
        if raw.isdigit() and 1 <= int(raw) <= max_option:
            return raw
        output_fn(f"[Invalid choice] Enter a number from 1 to {max_option}.")


def _incomplete_shortcut_map(projects: list[SavedProject]) -> dict[str, SavedProject]:
    incomplete = [p for p in projects if p.state in {"profile_ready", "billing_ready"}]
    return {
        letter: project
        for letter, project in zip(ascii_lowercase, incomplete)
    }


def _select_project_from_list(
    candidates: list[SavedProject],
    heading: str,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> Settings | None:
    if not candidates:
        return None

    output_fn(f"\n{heading}")
    for idx, project in enumerate(candidates, start=1):
        stage_text = _STAGE_DESCRIPTIONS.get(project.state, project.state)
        output_fn(f"  {idx}. {project.name} ({project.created_label}) - {stage_text}")

    while True:
        try:
            raw = input_fn(f"Select project (1-{len(candidates)}, or Enter to cancel): ").strip()
        except EOFError:
            return None
        if not raw:
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(candidates):
            return candidates[int(raw) - 1].settings
        output_fn(f"[Invalid choice] Enter a number from 1 to {len(candidates)}.")


def _startup_menu_tags(
    projects: list[SavedProject],
    active_settings: Settings | None = None,
) -> tuple[str, str]:
    """Build concise inline status hints for options 2, 3, and 4."""
    if not projects:
        return " (needs Option 1)", " (needs Option 2)"

    incomplete = [p for p in projects if p.state in {"profile_ready", "billing_ready"}]
    completed = [p for p in projects if p.state == "report_ready"]

    if active_settings is not None:
        state = detect_session_state(active_settings)
        if state == "profile_ready":
            opt2_tag = " (next: Step 2)"
        elif state == "billing_ready":
            opt2_tag = " (next: Step 3)"
        elif state == "report_ready":
            opt2_tag = ""
        else:
            opt2_tag = ""
        opt34_tag = "" if state == "report_ready" else " (needs Step 3)"
        return opt2_tag, opt34_tag

    opt2_tag = " (select active project)" if incomplete else ""
    opt34_tag = "" if completed else " (needs Step 3)"
    return opt2_tag, opt34_tag


def _print_startup_screen(
    projects: list[SavedProject],
    shortcut_map: dict[str, SavedProject],
    output_fn: OutputFn,
    active_settings: Settings | None = None,
) -> None:
    output_fn("=== AI-Powered Cloud Cost Optimizer ===")
    if shortcut_map:
        total_incomplete = sum(
            1 for p in projects if p.state in {"profile_ready", "billing_ready"}
        )
        output_fn("\nActive / Incomplete Projects (type letter to resume):")
        for letter, project in shortcut_map.items():
            stage_text = _STAGE_DESCRIPTIONS.get(project.state, project.state)
            output_fn(f"  [{letter}] {project.name} | {project.created_label} | {stage_text}")
        if total_incomplete > len(shortcut_map):
            remaining = total_incomplete - len(shortcut_map)
            output_fn(f"  ... and {remaining} more (use Option 2 to browse all)")

    opt2_tag, opt34_tag = _startup_menu_tags(projects, active_settings=active_settings)
    output_fn("\nMenu options:")
    output_fn("  1. Enter new project description.")
    output_fn(f"  2. Run Complete Cost Analysis.{opt2_tag}")
    output_fn(f"  3. View Recommendations.{opt34_tag}")
    output_fn(f"  4. Export Report.{opt34_tag}")
    output_fn("  5. Exit.")


def _handle_completed_startup_action(
    target_settings: Settings,
    action: str,
    base_settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> None:
    """Execute View (3) or Export (4) on a completed project, offering export/menu or clean exit."""
    report = load_cost_report(target_settings.cost_report_path)
    if action == "3":
        print_recommendations(report, output_fn=output_fn)
        _print_saved_files_summary(target_settings, report.project_name, output_fn)
        try:
            next_input = (
                input_fn("Type 'e' to export HTML report, 'm' for menu, or press Enter to exit: ")
                .strip()
                .lower()
            )
        except EOFError:
            next_input = ""
        if next_input in {"e", "export"}:
            _export_and_print_summary(target_settings, output_fn)
            nav = _ask_continue_or_menu("All done! Press Enter to exit, or type 'm' for menu: ", input_fn)
            if nav != "menu":
                output_fn("\nGoodbye!")
                return
        elif next_input in {"m", "menu"}:
            pass
        else:
            output_fn("\nGoodbye!")
            return
    else:
        _export_and_print_summary(target_settings, output_fn)
        nav = _ask_continue_or_menu("Done! Press Enter to exit, or 'm' for menu: ", input_fn)
        if nav != "menu":
            output_fn("\nGoodbye!")
            return

    next_action = _open_context_menu(target_settings, base_settings, llm_client, input_fn, output_fn)
    if next_action is None:
        return
    active, just_finished_step_1 = next_action
    _run_sequential_project(
        project_settings=active,
        base_settings=base_settings,
        llm_client=llm_client,
        input_fn=input_fn,
        output_fn=output_fn,
        just_finished_step_1=just_finished_step_1,
    )


def _resume_project(
    project_settings: Settings,
    base_settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn,
    output_fn: OutputFn,
) -> bool:
    """Resume an incomplete project or ask before overwriting a completed project. Returns True if run finished."""
    state = detect_session_state(project_settings)
    profile = load_project_profile(project_settings.project_profile_path)
    stage_text = _STAGE_DESCRIPTIONS.get(state, state)

    offer_export = False
    if state == "report_ready":
        if not _prompt_yes_no(
            f"\nReport already exists for '{profile.name}'. Re-run analysis? [y/N]: ",
            input_fn=input_fn,
            output_fn=output_fn,
            default=False,
        ):
            output_fn("")
            return False
        _run_step_3(project_settings, llm_client, output_fn)
        offer_export = True
    else:
        output_fn(f"\nResuming '{profile.name}' ({stage_text}) -> {project_settings.data_dir}")
        if state == "profile_ready":
            _run_step_2(project_settings, llm_client, output_fn)
        elif state == "billing_ready":
            _run_step_3(project_settings, llm_client, output_fn)
            offer_export = True

    _run_sequential_project(
        project_settings=project_settings,
        base_settings=base_settings,
        llm_client=llm_client,
        input_fn=input_fn,
        output_fn=output_fn,
        just_finished_step_1=False,
        offer_export_first=offer_export,
    )
    return True


def run_continuous_cli(
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
) -> None:
    """Startup prompt leading cleanly into sequential pipeline execution."""
    projects = discover_saved_projects(settings)
    shortcut_map = _incomplete_shortcut_map(projects)
    _print_startup_screen(projects, shortcut_map, output_fn)

    try:
        while True:
            if shortcut_map:
                prompt = (
                    "\nSelect (1-5), type an incomplete project letter, "
                    "or start typing a new project description: "
                )
            else:
                prompt = (
                    "\nSelect (1-5), or start typing your project description "
                    "(finish with 'END' or double Enter): "
                )

            try:
                raw_input = input_fn(prompt)
            except EOFError:
                output_fn("\nGoodbye!")
                return

            cmd = raw_input.strip().lower()
            if cmd in {"5", "0", "q", "quit", "exit"}:
                output_fn("\nGoodbye!")
                return

            if cmd in shortcut_map:
                _resume_project(
                    project_settings=shortcut_map[cmd].settings,
                    base_settings=settings,
                    llm_client=llm_client,
                    input_fn=input_fn,
                    output_fn=output_fn,
                )
                return

            if cmd == "1" or cmd == "" or len(raw_input.strip().split()) >= 2:
                initial_line = None if cmd in {"1", ""} else raw_input
                project_settings = _run_step_1_new_project(
                    base_settings=settings,
                    llm_client=llm_client,
                    input_fn=input_fn,
                    output_fn=output_fn,
                    initial_line=initial_line,
                )
                if project_settings is not None:
                    _run_sequential_project(
                        project_settings=project_settings,
                        base_settings=settings,
                        llm_client=llm_client,
                        input_fn=input_fn,
                        output_fn=output_fn,
                        just_finished_step_1=True,
                    )
                    return
                continue

            if cmd == "2":
                if not projects:
                    output_fn("\n[Locked] No saved project found. Run Option 1 first.")
                    continue
                incomplete = [p for p in projects if p.state in {"profile_ready", "billing_ready"}]
                target = _select_project_from_list(
                    incomplete or projects,
                    heading="Active projects:" if incomplete else "Saved completed projects:",
                    input_fn=input_fn,
                    output_fn=output_fn,
                )
                if target is None:
                    continue
                if _resume_project(
                    project_settings=target,
                    base_settings=settings,
                    llm_client=llm_client,
                    input_fn=input_fn,
                    output_fn=output_fn,
                ):
                    return
                continue

            if cmd in {"3", "4"}:
                if not projects:
                    output_fn("\n[Locked] No project found. Run Option 1 and Option 2 first.")
                    continue
                completed = [p for p in projects if p.state == "report_ready"]
                target = _select_project_from_list(
                    completed or projects,
                    heading="Completed projects:" if completed else "Saved projects:",
                    input_fn=input_fn,
                    output_fn=output_fn,
                )
                if target is None:
                    continue

                state = detect_session_state(target)
                if state == "report_ready":
                    _handle_completed_startup_action(
                        target_settings=target,
                        action=cmd,
                        base_settings=settings,
                        llm_client=llm_client,
                        input_fn=input_fn,
                        output_fn=output_fn,
                    )
                    return

                profile = load_project_profile(target.project_profile_path)
                action_word = "view recommendations" if cmd == "3" else "export report"
                if state == "billing_ready":
                    output_fn(
                        f"\n[Locked] Cannot {action_word} for '{profile.name}' yet "
                        "(stopped after Step 2; Step 3 has not run)."
                    )
                    if _prompt_yes_no(
                        f"Run Step 3 now so you can {action_word}? [Y/n]: ",
                        input_fn=input_fn,
                        output_fn=output_fn,
                        default=True,
                    ):
                        _run_step_3(target, llm_client, output_fn)
                        if cmd == "4":
                            _export_and_print_summary(target, output_fn)
                            _run_sequential_project(target, settings, llm_client, input_fn, output_fn)
                        else:
                            _run_sequential_project(target, settings, llm_client, input_fn, output_fn, offer_export_first=True)
                        return
                else:
                    output_fn(
                        f"\n[Locked] Cannot {action_word} for '{profile.name}' yet. "
                        "Run Option 2 first."
                    )
                continue

            output_fn("\n[Invalid choice] Enter 1-5, an incomplete project letter, or your project idea.")
    except KeyboardInterrupt:
        output_fn("\n\n[Paused] Progress saved. Re-run to resume from Incomplete Projects.")
    except CostOptimizerError as exc:
        output_fn(f"\n[Error] {exc}\n")


def run_cli(
    settings: Settings,
    llm_client: LLMClient,
    input_fn: InputFn = input,
    output_fn: OutputFn = print,
) -> None:
    """Classic repeating numbered menu loop (invoked via `--menu`)."""
    active_settings: Settings | None = None

    while True:
        projects = discover_saved_projects(settings)
        shortcut_map = _incomplete_shortcut_map(projects)
        _print_startup_screen(projects, shortcut_map, output_fn, active_settings=active_settings)

        try:
            choice = input_fn("\nSelect an option (1-5 or incomplete letter): ").strip().lower()
        except EOFError:
            output_fn("\nGoodbye!")
            return

        try:
            if choice in {"5", "0", "q", "quit", "exit"}:
                output_fn("\nGoodbye!")
                return
            if choice in shortcut_map:
                _resume_project(shortcut_map[choice].settings, settings, llm_client, input_fn, output_fn)
                active_settings = shortcut_map[choice].settings
                continue
            if choice == "1":
                new_proj = _run_step_1_new_project(settings, llm_client, input_fn, output_fn)
                if new_proj is not None:
                    active_settings = new_proj
                    _run_sequential_project(new_proj, settings, llm_client, input_fn, output_fn, just_finished_step_1=True)
                continue
            if choice == "2":
                target = active_settings if (active_settings and detect_session_state(active_settings) != "empty") else _select_project_from_list(
                    projects, "Select project:", input_fn, output_fn
                )
                if target is None:
                    output_fn("\n[Locked] No project found. Run Option 1 first.\n")
                else:
                    _resume_project(target, settings, llm_client, input_fn, output_fn)
                    active_settings = target
                continue
            if choice in {"3", "4"}:
                completed = [p for p in projects if p.state == "report_ready"]
                target = active_settings if (active_settings and detect_session_state(active_settings) == "report_ready") else _select_project_from_list(
                    completed or projects, "Select project:", input_fn, output_fn
                )
                if target is None:
                    output_fn("\n[Locked] No project found. Run Option 1 and Option 2 first.\n")
                elif detect_session_state(target) == "report_ready":
                    if choice == "3":
                        print_recommendations(load_cost_report(target.cost_report_path), output_fn=output_fn)
                    else:
                        _export_and_print_summary(target, output_fn)
                    active_settings = target
                else:
                    profile = load_project_profile(target.project_profile_path)
                    output_fn(f"\n[Locked] Complete Step 3 for '{profile.name}' first (Option 2).\n")
                continue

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
