"""Module 4: Export a self-contained, light-mode HTML cost optimization report."""

from datetime import datetime
from html import escape
from math import pi
from pathlib import Path
import re

from src.core.config import Settings
from src.core.models import (
    REQUIRED_CLOUD_CATEGORIES,
    BillingRecord,
    CostOptimizationReport,
    ProjectProfile,
    Recommendation,
    clean_number,
)
from src.pipeline.billing_generator import load_project_profile
from src.pipeline.cost_analyzer import load_mock_billing
from src.pipeline.recommender import load_cost_report

_CATEGORY_COLORS: dict[str, str] = {
    "compute": "#2563eb",
    "database": "#0891b2",
    "storage": "#059669",
    "networking": "#d97706",
    "monitoring": "#7c3aed",
}

_BUDGET_BASIS_LABELS: dict[str, str] = {
    "user_provided": "Client Specified",
    "llm_estimated": "Workload Benchmark",
}

_ORIGIN_TAG_PATTERN = re.compile(r"\s*\((inferred|user-specified)\)\s*$", re.IGNORECASE)

_LEVEL_CLASSES: dict[str, str] = {
    "low": "badge-low",
    "medium": "badge-medium",
    "high": "badge-high",
}

_REPORT_CSS = """
:root {
  --bg: #f8fafc;
  --surface: #ffffff;
  --surface-subtle: #f1f5f9;
  --border: #e2e8f0;
  --border-strong: #cbd5e1;
  --text: #0f172a;
  --text-secondary: #334155;
  --muted: #64748b;
  --primary: #2563eb;
  --primary-soft: #eff6ff;
  --primary-border: #bfdbfe;
  --green: #047857;
  --green-soft: #ecfdf5;
  --green-border: #a7f3d0;
  --amber: #b45309;
  --amber-soft: #fffbeb;
  --amber-border: #fde68a;
  --red: #b91c1c;
  --red-soft: #fef2f2;
  --red-border: #fecaca;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.55;
  padding: 28px 20px 56px;
  -webkit-font-smoothing: antialiased;
}
.container { max-width: 1160px; margin: 0 auto; }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 20px 22px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}
.hero {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-start;
  gap: 20px;
  margin-bottom: 18px;
  border-top: 3px solid var(--primary);
}
.hero-main { flex: 1 1 560px; }
.hero-aside {
  flex: 0 1 310px;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
  text-align: right;
}
.eyebrow {
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--primary);
  margin-bottom: 6px;
}
h1 { margin: 0 0 8px; font-size: 26px; font-weight: 700; letter-spacing: -0.02em; color: var(--text); line-height: 1.25; }
h2 { margin: 0 0 14px; font-size: 17px; font-weight: 600; color: var(--text); }
h3 { margin: 0 0 8px; font-size: 13px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
.lead { margin: 0 0 14px; color: var(--text-secondary); font-size: 15px; max-width: 760px; }
.meta-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  border: 1px solid var(--border);
  background: var(--surface-subtle);
  color: var(--text-secondary);
}
.pill strong { font-weight: 600; color: var(--text); }
.pill-primary { background: var(--primary-soft); border-color: var(--primary-border); color: #1d4ed8; font-weight: 600; }
.pill-green { background: var(--green-soft); border-color: var(--green-border); color: var(--green); font-weight: 600; }
.pill-amber { background: var(--amber-soft); border-color: var(--amber-border); color: var(--amber); font-weight: 600; }
.pill-red { background: var(--red-soft); border-color: var(--red-border); color: var(--red); font-weight: 600; }
.print-btn {
  cursor: pointer;
  background: var(--surface);
  color: var(--text-secondary);
  border: 1px solid var(--border-strong);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 12px;
  font-weight: 600;
}
.print-btn:hover { background: var(--surface-subtle); color: var(--text); }
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 14px;
  margin-bottom: 18px;
}
.kpi-card { padding: 16px 18px; }
.kpi-label { font-size: 12px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
.kpi-value { font-size: 23px; font-weight: 700; color: var(--text); margin: 6px 0 4px; font-variant-numeric: tabular-nums; letter-spacing: -0.01em; }
.kpi-value.savings { color: var(--green); }
.kpi-sub { font-size: 12.5px; color: var(--muted); }
.grid-2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 16px;
  margin-bottom: 18px;
}
.section { margin-bottom: 18px; }
.donut-wrap { display: flex; flex-wrap: wrap; align-items: center; gap: 24px; }
.legend { flex: 1; min-width: 220px; display: flex; flex-direction: column; gap: 10px; }
.legend-item { display: flex; align-items: center; justify-content: space-between; font-size: 13.5px; gap: 10px; padding-bottom: 6px; border-bottom: 1px solid var(--surface-subtle); }
.legend-item:last-child { border-bottom: none; padding-bottom: 0; }
.legend-left { display: flex; align-items: center; gap: 8px; text-transform: capitalize; color: var(--text-secondary); font-weight: 500; }
.swatch { width: 10px; height: 10px; border-radius: 3px; flex-shrink: 0; }
.bar-row { margin-bottom: 13px; }
.bar-row:last-child { margin-bottom: 0; }
.bar-head { display: flex; justify-content: space-between; align-items: center; font-size: 13.5px; margin-bottom: 5px; gap: 8px; color: var(--text-secondary); }
.bar-track { height: 8px; border-radius: 999px; background: var(--surface-subtle); overflow: hidden; }
.bar-fill { height: 100%; border-radius: 999px; background: var(--primary); }
.bar-fill.high { background: #d97706; }
.bar-fill.opt { background: #059669; }
.kv-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-top: 8px; }
.kv-box { background: var(--bg); border: 1px solid var(--border); border-radius: 10px; padding: 11px 13px; }
.kv-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
.kv-key { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
.kv-tag { font-size: 10.5px; font-weight: 600; color: var(--muted); background: var(--surface); border: 1px solid var(--border); border-radius: 999px; padding: 1px 7px; }
.kv-val { font-size: 13.5px; color: var(--text); margin-top: 4px; word-break: break-word; }
.section-head { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 14px; }
.section-head h2 { margin: 0; }
.filter-bar { display: flex; flex-wrap: wrap; gap: 7px; }
.filter-btn {
  cursor: pointer;
  background: var(--surface);
  color: var(--text-secondary);
  border: 1px solid var(--border-strong);
  border-radius: 999px;
  padding: 5px 12px;
  font-size: 12px;
  font-weight: 600;
}
.filter-btn:hover { border-color: var(--primary); color: var(--primary); }
.filter-btn.active { background: var(--primary); border-color: var(--primary); color: #ffffff; }
.rec-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); gap: 14px; }
.rec-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.rec-card.hidden { display: none; }
.rec-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.rec-head > div:first-child { min-width: 0; }
.rec-title { margin: 0 0 6px; font-size: 15px; font-weight: 600; color: var(--text); line-height: 1.35; }
.rec-savings {
  flex-shrink: 0;
  text-align: right;
  font-variant-numeric: tabular-nums;
  background: var(--green-soft);
  border: 1px solid var(--green-border);
  border-radius: 8px;
  padding: 6px 10px;
}
.rec-savings strong { display: block; color: var(--green); font-size: 14px; }
.rec-savings span { display: block; font-size: 11px; color: var(--text-secondary); margin-top: 1px; }
.rec-desc { margin: 0; font-size: 13.5px; color: var(--text-secondary); }
.rec-steps { margin: 0; padding-left: 18px; font-size: 12.5px; color: var(--text-secondary); }
.rec-steps li { margin-bottom: 4px; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 11px; font-weight: 600; text-transform: capitalize; border: 1px solid transparent; }
.badge-low { background: var(--green-soft); border-color: var(--green-border); color: var(--green); }
.badge-medium { background: var(--amber-soft); border-color: var(--amber-border); color: var(--amber); }
.badge-high { background: var(--red-soft); border-color: var(--red-border); color: var(--red); }
.table-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: 10px; }
table { width: 100%; border-collapse: collapse; font-size: 13px; }
th, td { padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--border); vertical-align: top; }
th { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); background: var(--surface-subtle); }
tbody tr:hover { background: #f8fafc; }
tbody tr:last-child td { border-bottom: none; }
td code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; background: var(--surface-subtle); color: var(--text-secondary); padding: 2px 6px; border-radius: 5px; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
tfoot td { font-weight: 700; color: var(--text); background: var(--surface-subtle); border-top: 1px solid var(--border-strong); border-bottom: none; }
.muted { color: var(--muted); }
.footer-note { text-align: center; margin-top: 22px; font-size: 12px; color: var(--muted); }
@media (max-width: 640px) {
  .hero-aside { align-items: flex-start; text-align: left; }
}
@page {
  size: auto;
  margin: 12mm;
}
@media print {
  body {
    background: #ffffff;
    padding: 0;
    font-size: 11px;
    line-height: 1.4;
    -webkit-print-color-adjust: exact;
    print-color-adjust: exact;
  }
  .container { max-width: none; width: 100%; }
  .card { box-shadow: none; padding: 12px 14px; border-radius: 8px; }
  .section { margin-bottom: 12px; }
  .hero { gap: 12px; margin-bottom: 12px; break-inside: avoid; page-break-inside: avoid; }
  h1 { font-size: 20px; margin-bottom: 5px; }
  h2 { font-size: 13.5px; margin-bottom: 9px; break-after: avoid; page-break-after: avoid; }
  h3 { font-size: 10.5px; margin-bottom: 5px; break-after: avoid; page-break-after: avoid; }
  .lead { font-size: 12px; margin-bottom: 8px; }
  .pill, .badge { font-size: 9.5px; padding: 2px 7px; }
  .kpi-grid { grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin-bottom: 12px; }
  .kpi-card { padding: 9px 10px; break-inside: avoid; page-break-inside: avoid; }
  .kpi-label { font-size: 9.5px; }
  .kpi-value { font-size: 15px; margin: 4px 0 2px; }
  .kpi-sub { font-size: 10px; }
  .grid-2 { grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }
  .grid-2 > .card { min-width: 0; break-inside: avoid; page-break-inside: avoid; }
  .donut-wrap { flex-wrap: nowrap; gap: 12px; }
  .donut-wrap svg { width: 132px; height: 132px; flex-shrink: 0; }
  .legend { min-width: 0; gap: 5px; }
  .legend-item { font-size: 10.5px; padding-bottom: 3px; }
  .bar-row { margin-bottom: 8px; break-inside: avoid; page-break-inside: avoid; }
  .bar-head { font-size: 10.5px; margin-bottom: 3px; }
  .kv-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .kv-box { padding: 8px 9px; break-inside: avoid; page-break-inside: avoid; }
  .kv-key { font-size: 9.5px; }
  .kv-val { font-size: 11px; }
  .rec-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .rec-card { padding: 10px 12px; gap: 6px; break-inside: avoid; page-break-inside: avoid; }
  .rec-title { font-size: 12px; margin-bottom: 4px; }
  .rec-savings { padding: 4px 7px; }
  .rec-savings strong { font-size: 11.5px; }
  .rec-savings span { font-size: 9.5px; }
  .rec-desc, .rec-steps { font-size: 10.5px; }
  .table-wrap { overflow: visible; border-radius: 6px; }
  table { width: 100%; table-layout: fixed; font-size: 9.5px; }
  thead { display: table-header-group; }
  tfoot { display: table-row-group; }
  tr { break-inside: avoid; page-break-inside: avoid; }
  th, td { padding: 6px 5px; overflow-wrap: anywhere; word-break: break-word; }
  th { font-size: 8.5px; }
  th:nth-child(1) { width: 13%; }
  th:nth-child(2) { width: 12%; }
  th:nth-child(3) { width: 10%; }
  th:nth-child(4) { width: 21%; }
  th:nth-child(5) { width: 10%; }
  th:nth-child(6) { width: 13%; }
  th:nth-child(7) { width: 11%; }
  th:nth-child(8) { width: 10%; }
  td code { font-size: 8.5px; padding: 1px 4px; word-break: break-all; }
  td .pill { font-size: 8.5px; padding: 1px 5px; }
  td.num, th.num { white-space: normal; }
  .filter-bar, .print-btn { display: none; }
}
""".strip()

_FILTER_SCRIPT = """
(function () {
  var buttons = document.querySelectorAll('.filter-btn');
  var cards = document.querySelectorAll('.rec-card');
  buttons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var target = btn.getAttribute('data-provider');
      buttons.forEach(function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      cards.forEach(function (card) {
        if (target === 'ALL') {
          card.classList.remove('hidden');
          return;
        }
        var providers = (card.getAttribute('data-providers') || '').split('|');
        card.classList.toggle('hidden', providers.indexOf(target) === -1);
      });
    });
  });
})();
""".strip()


def _esc(value: object) -> str:
    return escape(str(value), quote=True)


def _fmt_inr(value: int | float) -> str:
    cleaned = clean_number(value)
    if isinstance(cleaned, int):
        return f"INR {cleaned:,}"
    return f"INR {cleaned:,.2f}"


def _format_enum_label(raw: str) -> str:
    cleaned = raw.replace("_", " ").replace("-", " ").strip()
    return cleaned.title() if cleaned else ""


def _split_origin_tag(text: str) -> tuple[str, str]:
    match = _ORIGIN_TAG_PATTERN.search(text)
    if not match:
        return text.strip(), ""
    clean_text = _ORIGIN_TAG_PATTERN.sub("", text).strip()
    tag = "Estimated" if match.group(1).lower() == "inferred" else "Specified"
    return clean_text, tag


def _format_budget_note(profile: ProjectProfile) -> str:
    note = profile.budget_note.strip()
    if profile.budget_source == "llm_estimated" and "llm" in note.lower():
        return "Standard monthly INR benchmark estimated from workload scale and architecture."
    return note


def _compute_category_breakdown(records: list[BillingRecord]) -> list[tuple[str, float, float]]:
    totals = {cat: 0.0 for cat in REQUIRED_CLOUD_CATEGORIES}
    for record in records:
        totals[record.category] = totals.get(record.category, 0.0) + record.cost_inr

    grand_total = sum(totals.values())
    rows: list[tuple[str, float, float]] = []
    for category, cost in sorted(totals.items(), key=lambda item: item[1], reverse=True):
        pct = round((cost / grand_total) * 100, 1) if grand_total > 0 else 0.0
        rows.append((category, clean_number(cost), pct))
    return rows


def _render_donut_svg(breakdown: list[tuple[str, float, float]], total_cost: float) -> str:
    cx, cy, r = 90, 90, 66
    circumference = 2 * pi * r
    offset = 0.0
    segments: list[str] = []

    for category, cost, _ in breakdown:
        if cost <= 0 or total_cost <= 0:
            continue
        fraction = cost / total_cost
        dash = max(0.0, fraction * circumference - 1.5)
        color = _CATEGORY_COLORS.get(category, "#64748b")
        angle_deg = (offset / circumference) * 360 - 90
        segments.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="transparent" '
            f'stroke="{color}" stroke-width="22" '
            f'stroke-dasharray="{dash:.2f} {circumference:.2f}" '
            f'transform="rotate({angle_deg:.2f} {cx} {cy})"></circle>'
        )
        offset += fraction * circumference

    return (
        f'<svg width="180" height="180" viewBox="0 0 180 180" role="img" aria-label="Monthly spend by category">'
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="transparent" stroke="#e2e8f0" stroke-width="22"></circle>'
        f'{"".join(segments)}'
        f'<text x="{cx}" y="{cy - 4}" text-anchor="middle" fill="#64748b" font-size="11" font-weight="600">MONTHLY</text>'
        f'<text x="{cx}" y="{cy + 16}" text-anchor="middle" fill="#0f172a" font-size="13.5" font-weight="700">'
        f'{_esc(_fmt_inr(total_cost))}</text>'
        f"</svg>"
    )


def _render_comparison_bars(
    budget: float,
    current_cost: float,
    optimized_cost: float,
) -> str:
    ceiling = max(budget, current_cost, optimized_cost, 1.0)
    rows = [
        ("Target Monthly Budget", budget, "opt" if current_cost <= budget else ""),
        ("Current Monthly Spend", current_cost, "high" if current_cost > budget else ""),
        ("Projected Optimized Spend", optimized_cost, "opt"),
    ]
    blocks: list[str] = []
    for label, amount, cls in rows:
        width = min(100.0, max(2.0, (amount / ceiling) * 100.0))
        blocks.append(
            f'<div class="bar-row">'
            f'<div class="bar-head"><span>{_esc(label)}</span><strong>{_esc(_fmt_inr(amount))}</strong></div>'
            f'<div class="bar-track"><div class="bar-fill {cls}" style="width: {width:.1f}%"></div></div>'
            f"</div>"
        )
    return "".join(blocks)


def _render_service_bars(
    service_costs: dict[str, int | float],
    high_cost_services: dict[str, int | float],
    total_cost: float,
) -> str:
    items: list[str] = []
    for service, cost in service_costs.items():
        share = round((cost / total_cost) * 100, 1) if total_cost > 0 else 0.0
        is_high = service in high_cost_services
        badge = ' <span class="pill pill-amber">Top Cost Driver</span>' if is_high else ""
        fill_cls = "high" if is_high else ""
        items.append(
            f'<div class="bar-row">'
            f'<div class="bar-head"><span>{_esc(service)}{badge}</span>'
            f'<span><strong>{_esc(_fmt_inr(cost))}</strong> <span class="muted">({share}%)</span></span></div>'
            f'<div class="bar-track"><div class="bar-fill {fill_cls}" style="width: {min(share, 100.0):.1f}%"></div></div>'
            f"</div>"
        )
    return "".join(items)


def _render_kv_boxes(items: dict[str, str], format_keys: bool = False) -> str:
    boxes: list[str] = []
    for raw_key, raw_val in items.items():
        label = raw_key.replace("_", " ").title() if format_keys else raw_key
        clean_val, tag = _split_origin_tag(raw_val)
        tag_html = f'<span class="kv-tag">{_esc(tag)}</span>' if tag else ""
        boxes.append(
            f'<div class="kv-box">'
            f'<div class="kv-head"><span class="kv-key">{_esc(label)}</span>{tag_html}</div>'
            f'<div class="kv-val">{_esc(clean_val)}</div>'
            f"</div>"
        )
    return "".join(boxes)


def _render_recommendations(recommendations: list[Recommendation]) -> tuple[str, str]:
    providers_ordered: list[str] = []
    seen_providers: set[str] = set()
    for rec in recommendations:
        for provider in rec.cloud_providers:
            if provider not in seen_providers:
                seen_providers.add(provider)
                providers_ordered.append(provider)

    filter_buttons = [
        '<button type="button" class="filter-btn active" data-provider="ALL">All Providers</button>'
    ]
    for provider in providers_ordered:
        filter_buttons.append(
            f'<button type="button" class="filter-btn" data-provider="{_esc(provider)}">{_esc(provider)}</button>'
        )

    cards: list[str] = []
    for rec in recommendations:
        after_cost = max(0.0, rec.current_cost - rec.potential_savings)
        effort_cls = _LEVEL_CLASSES.get(rec.implementation_effort, "badge-medium")
        risk_cls = _LEVEL_CLASSES.get(rec.risk_level, "badge-medium")
        provider_pills = "".join(
            f'<span class="pill {"pill-green" if provider in {"Open Source", "Free Tier"} else "pill-primary"}">{_esc(provider)}</span>'
            for provider in rec.cloud_providers
        )
        step_items = "".join(f"<li>{_esc(step)}</li>" for step in rec.steps)
        provider_attr = _esc("|".join(rec.cloud_providers))

        cards.append(
            f'<article class="rec-card" data-providers="{provider_attr}">'
            f'<div class="rec-head">'
            f'<div><div class="rec-title">{_esc(rec.title)}</div>'
            f'<div class="meta-row">'
            f'<span class="pill">{_esc(rec.service)}</span>'
            f'<span class="pill">{_esc(_format_enum_label(rec.recommendation_type))}</span>'
            f"</div></div>"
            f'<div class="rec-savings"><strong>-{_esc(_fmt_inr(rec.potential_savings))}/mo</strong>'
            f'<span>{_esc(_fmt_inr(rec.current_cost))} &rarr; {_esc(_fmt_inr(after_cost))}</span></div>'
            f"</div>"
            f'<div class="meta-row">'
            f'<span class="badge {effort_cls}">Effort: {_esc(rec.implementation_effort)}</span>'
            f'<span class="badge {risk_cls}">Risk: {_esc(rec.risk_level)}</span>'
            f"{provider_pills}"
            f"</div>"
            f'<p class="rec-desc">{_esc(rec.description)}</p>'
            f'<ol class="rec-steps">{step_items}</ol>'
            f"</article>"
        )

    return "".join(filter_buttons), "".join(cards)


def _render_billing_rows(records: list[BillingRecord], total_cost: float) -> tuple[str, str]:
    rows: list[str] = []
    for rec in records:
        qty = clean_number(rec.usage_quantity)
        qty_str = f"{qty:,}" if isinstance(qty, int) else f"{qty:,.2f}"
        rows.append(
            "<tr>"
            f'<td><code>{_esc(rec.resource_id)}</code></td>'
            f"<td>{_esc(rec.service)}</td>"
            f'<td><span class="pill">{_esc(_format_enum_label(rec.category))}</span></td>'
            f"<td>{_esc(rec.desc)}</td>"
            f"<td>{_esc(rec.region)}</td>"
            f"<td>{_esc(rec.usage_type)}</td>"
            f'<td class="num">{_esc(qty_str)} {_esc(rec.unit)}</td>'
            f'<td class="num"><strong>{_esc(_fmt_inr(rec.cost_inr))}</strong></td>'
            "</tr>"
        )
    footer = (
        f'<tfoot><tr><td colspan="7">Total Monthly Spend ({len(records)} line items)</td>'
        f'<td class="num">{_esc(_fmt_inr(total_cost))}</td></tr></tfoot>'
    )
    return "".join(rows), footer


def render_html_report(
    profile: ProjectProfile,
    records: list[BillingRecord],
    report: CostOptimizationReport,
) -> str:
    """Render a self-contained light-mode HTML cost optimization report."""
    analysis = report.analysis
    summary = report.summary
    optimized_cost = max(0.0, round(analysis.total_monthly_cost - summary.total_potential_savings, 2))
    variance = analysis.budget_variance
    variance_pct = round((abs(variance) / analysis.budget) * 100, 1) if analysis.budget else 0.0
    if analysis.is_over_budget:
        variance_label = f"Over Budget (+{variance_pct}%)"
        variance_pill = "pill-red"
    else:
        variance_label = f"Within Budget (-{variance_pct}%)"
        variance_pill = "pill-green"

    budget_basis = _BUDGET_BASIS_LABELS.get(
        profile.budget_source,
        _format_enum_label(profile.budget_source),
    )
    budget_note = _format_budget_note(profile)
    high_impact_word = "item" if summary.high_impact_recommendations == 1 else "items"

    billing_month = records[0].month if records else "N/A"
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    breakdown = _compute_category_breakdown(records)
    donut_svg = _render_donut_svg(breakdown, analysis.total_monthly_cost)
    legend_html = "".join(
        f'<div class="legend-item">'
        f'<span class="legend-left"><span class="swatch" style="background:{_CATEGORY_COLORS.get(cat, "#64748b")}"></span>{_esc(cat)}</span>'
        f'<span><strong>{_esc(_fmt_inr(cost))}</strong> <span class="muted">({pct}%)</span></span>'
        f"</div>"
        for cat, cost, pct in breakdown
    )

    tech_pills = "".join(
        f'<span class="pill"><strong>{_esc(_format_enum_label(role))}:</strong> {_esc(val)}</span>'
        for role, val in profile.tech_stack.items()
    )
    nfr_pills = (
        "".join(f'<span class="pill pill-primary">{_esc(nfr)}</span>' for nfr in profile.non_functional_requirements)
        or '<span class="muted">None specified</span>'
    )
    scale_boxes = _render_kv_boxes(profile.scale_assumptions, format_keys=True)
    component_boxes = _render_kv_boxes(profile.cloud_components, format_keys=True)

    filter_buttons_html, rec_cards_html = _render_recommendations(report.recommendations)
    billing_rows_html, billing_footer_html = _render_billing_rows(records, analysis.total_monthly_cost)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{_esc(report.project_name)} — Cloud Cost Optimization Report</title>
  <style>{_REPORT_CSS}</style>
</head>
<body>
  <div class="container">
    <section class="card hero">
      <div class="hero-main">
        <div class="eyebrow">Cloud Cost Optimization Report</div>
        <h1>{_esc(report.project_name)}</h1>
        <p class="lead">{_esc(profile.description)}</p>
        <div class="meta-row">
          <span class="pill pill-primary">Billing Period: {_esc(billing_month)}</span>
          <span class="pill">Budget Basis: {_esc(budget_basis)}</span>
          <span class="pill">Prepared: {_esc(generated_at)}</span>
        </div>
      </div>
      <div class="hero-aside">
        <div class="meta-row" style="justify-content:flex-end">
          <span class="pill {variance_pill}">{_esc(variance_label)}</span>
          <button type="button" class="print-btn" onclick="window.print()">Print / Save PDF</button>
        </div>
        <div class="kpi-sub">{_esc(budget_note)}</div>
      </div>
    </section>

    <section class="kpi-grid">
      <div class="card kpi-card">
        <div class="kpi-label">Monthly Budget</div>
        <div class="kpi-value">{_esc(_fmt_inr(analysis.budget))}</div>
        <div class="kpi-sub">{_esc(budget_basis)}</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Monthly Cloud Spend</div>
        <div class="kpi-value">{_esc(_fmt_inr(analysis.total_monthly_cost))}</div>
        <div class="kpi-sub">{len(records)} active resources</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Budget Variance</div>
        <div class="kpi-value">{_esc(_fmt_inr(abs(variance)))}</div>
        <div class="kpi-sub">{_esc(variance_label)}</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Optimized Spend</div>
        <div class="kpi-value savings">{_esc(_fmt_inr(optimized_cost))}</div>
        <div class="kpi-sub">Projected post-optimization total</div>
      </div>
      <div class="card kpi-card">
        <div class="kpi-label">Potential Savings</div>
        <div class="kpi-value savings">{_esc(_fmt_inr(summary.total_potential_savings))}</div>
        <div class="kpi-sub">{summary.savings_percentage:.2f}% of spend &middot; {summary.high_impact_recommendations} high-impact {high_impact_word}</div>
      </div>
    </section>

    <section class="card section">
      <h2>Spend vs. Budget Comparison</h2>
      {_render_comparison_bars(analysis.budget, analysis.total_monthly_cost, optimized_cost)}
    </section>

    <section class="grid-2">
      <div class="card">
        <h2>Spend by Cloud Category</h2>
        <div class="donut-wrap">
          {donut_svg}
          <div class="legend">{legend_html}</div>
        </div>
      </div>
      <div class="card">
        <h2>Service Cost Breakdown</h2>
        {_render_service_bars(analysis.service_costs, analysis.high_cost_services, analysis.total_monthly_cost)}
      </div>
    </section>

    <section class="card section">
      <h2>Architecture &amp; Workload Assumptions</h2>
      <div style="margin-bottom:14px">
        <h3>Tech Stack</h3>
        <div class="meta-row">{tech_pills}</div>
      </div>
      <div style="margin-bottom:16px">
        <h3>Non-Functional Requirements</h3>
        <div class="meta-row">{nfr_pills}</div>
      </div>
      <h3>Scale Profile</h3>
      <div class="kv-grid" style="margin-bottom:16px">{scale_boxes}</div>
      <h3>Infrastructure Mapping</h3>
      <div class="kv-grid">{component_boxes}</div>
    </section>

    <section class="card section">
      <div class="section-head">
        <h2>Optimization Recommendations ({summary.recommendations_count})</h2>
        <div class="filter-bar">{filter_buttons_html}</div>
      </div>
      <div class="rec-grid">{rec_cards_html}</div>
    </section>

    <section class="card section">
      <h2>Monthly Billing Breakdown ({len(records)} line items)</h2>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Resource ID</th>
              <th>Service</th>
              <th>Category</th>
              <th>Description</th>
              <th>Region</th>
              <th>Usage Type</th>
              <th class="num">Usage</th>
              <th class="num">Cost</th>
            </tr>
          </thead>
          <tbody>{billing_rows_html}</tbody>
          {billing_footer_html}
        </table>
      </div>
    </section>

    <div class="footer-note">
      Cloud Cost Optimization Report &middot; {_esc(report.project_name)} &middot; Billing Period {_esc(billing_month)}
    </div>
  </div>
  <script>{_FILTER_SCRIPT}</script>
</body>
</html>
"""


def export_html_report(
    settings: Settings,
    output_path: Path | None = None,
) -> tuple[CostOptimizationReport, Path]:
    """Load saved artifacts and export a self-contained HTML optimization report."""
    report = load_cost_report(settings.cost_report_path)
    profile = load_project_profile(settings.project_profile_path)
    records = load_mock_billing(settings.mock_billing_path)

    target_path = output_path or settings.report_html_path
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(render_html_report(profile, records, report), encoding="utf-8")
    return report, target_path
