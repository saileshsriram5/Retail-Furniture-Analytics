"""Per-SKU root-cause diagnosis + recommendation.

Claude receives ONLY the aggregated facts for one SKU (return rate vs. store
average, reason mix, timing, carrier/route concentration, sample comments) and
returns a structured verdict. With no API key, a rule-based fallback derives a
verdict from the same stats so the returns table still populates.
"""
from __future__ import annotations

import json

from app.config import get_settings
from app.data import SkuAggregate

settings = get_settings()

# Diagnosis categories the UI colors: logistics | quality_defect | expectation | fit | other
SYSTEM_PROMPT = """\
You are a furniture-returns analyst. For ONE product (SKU) you are given its \
return statistics and a sample of customer comments. Diagnose the single most \
likely ROOT CAUSE of its returns and recommend a concrete fix.

Distinguish these root-cause categories:
- "logistics": damage/handling in shipping — often clustered in the first few \
days after delivery and concentrated on one carrier/route.
- "quality_defect": the product fails or wears out AFTER use — returns cluster \
many days after delivery ("wobbles after weeks"). Treat as higher priority: it \
points at the manufacturer or a bad batch, not your operations.
- "expectation": the listing misleads on size/appearance ("too big for my \
room", "color different") — a content fix, not shipping or quality.
- "fit": doesn't physically fit the customer's space/door.
- "other": anything else, or signal too weak to call.

Base the diagnosis strictly on the numbers and comments given — cite them (e.g. \
"92% shipped via one route, all within 3 days"). If the signal is weak, say so.

Return ONLY a JSON object, no prose, with keys:
  "category": one of logistics|quality_defect|expectation|fit|other
  "priority": one of high|medium|low
  "diagnosis": one or two sentences citing the data
  "recommendation": one concrete action"""


def _facts(agg: SkuAggregate, store_rate: float) -> str:
    carrier, route, share = agg.top_carrier_route
    sample = "; ".join(f'"{c}"' for c in agg.comments[:8])
    return (
        f"Product: {agg.product_name} (SKU {agg.sku})\n"
        f"Return rate: {agg.return_rate:.0%} vs store average {store_rate:.0%} "
        f"({agg.return_count} of {agg.units_sold} units)\n"
        f"Reasons: {agg.reasons}\n"
        f"Days after delivery: min {agg.days_min}, max {agg.days_max}, avg {agg.days_avg}\n"
        f"Carrier/route concentration: {int(share * 100)}% via {carrier} on {route}\n"
        f"Dispositions: {agg.dispositions}\n"
        f"Sample comments: {sample}"
    )


def _fallback(agg: SkuAggregate, store_rate: float) -> dict:
    """Rule-based verdict from the stats when Claude is unavailable."""
    top_reason = max(agg.reasons, key=agg.reasons.get)
    _, _, share = agg.top_carrier_route

    if top_reason == "Not Working As Intended" and agg.days_avg >= 15:
        cat, prio = "quality_defect", "high"
        rec = "Flag to the manufacturer — likely a bad batch or design defect."
    elif top_reason == "Item Damaged" and share >= 0.6 and agg.days_avg <= 7:
        cat, prio = "logistics", "high" if agg.return_rate > store_rate else "medium"
        rec = "Switch the concentrated carrier/route or improve crating for this SKU."
    elif top_reason in ("Different Than Described", "Fit Inaccuracy"):
        cat, prio = "expectation", "medium"
        rec = "Add clearer dimensions and a room-scale visual to the listing."
    elif top_reason == "Wrong Item Sent":
        cat, prio = "other", "low"
        rec = "Check warehouse pick/pack accuracy for this SKU."
    else:
        cat, prio = "other", "low"
        rec = "Monitor — no dominant pattern yet."

    return {
        "category": cat,
        "priority": prio,
        "diagnosis": (
            f"Return rate {agg.return_rate:.0%} vs {store_rate:.0%} store average; "
            f"top reason '{top_reason}', avg {agg.days_avg} days after delivery. "
            "(Rule-based — set ANTHROPIC_API_KEY for a written analysis.)"
        ),
        "recommendation": rec,
    }


OVERALL_PROMPT = """\
You are a furniture-returns analyst writing a short executive summary for a \
retailer's returns dashboard. You are given store-wide stats, a per-SKU \
diagnosis summary, and the monthly returns trend. Write a TREND ANALYSIS as \
3-4 short bullet points (overall level, what's driving it, any rising/falling \
trend, the biggest concern) and 3-5 concrete RECOMMENDATIONS, prioritizing \
quality defects. Each bullet is one short sentence. Base everything on the \
numbers given; cite them.

Return ONLY a JSON object:
{"analysis": ["bullet", "bullet", ...], "recommendations": ["...", "..."]}"""


def _overall_facts(aggregates, analyses, store_rate, monthly) -> str:
    lines = [f"Store-wide return rate: {store_rate:.0%}", "", "Per SKU:"]
    for sku, agg in aggregates.items():
        a = analyses.get(sku, {})
        lines.append(
            f"- {agg.product_name} ({sku}): {agg.return_count} returns, "
            f"{agg.return_rate:.0%} rate, diagnosis={a.get('category')}/"
            f"{a.get('priority')} — {a.get('recommendation')}"
        )
    lines += ["", "Monthly returns: " + ", ".join(f"{m}={n}" for m, n in monthly)]
    return "\n".join(lines)


def _overall_fallback(aggregates, analyses, store_rate, monthly) -> dict:
    ranked = sorted(
        aggregates.values(),
        key=lambda a: (analyses.get(a.sku, {}).get("priority") != "high", -a.return_rate),
    )
    trend = ""
    if len(monthly) >= 2:
        first, last = monthly[0][1], monthly[-1][1]
        direction = "rising" if last > first else "falling" if last < first else "flat"
        trend = f" Monthly returns are {direction} ({monthly[0][0]}={first} → {monthly[-1][0]}={last})."
    worst = ranked[0]
    bullets = [
        f"Store-wide return rate is {store_rate:.0%} across {len(aggregates)} products.",
        f"Biggest concern: {worst.product_name} at {worst.return_rate:.0%} "
        f"({analyses.get(worst.sku, {}).get('category')}, "
        f"{analyses.get(worst.sku, {}).get('priority')} priority).",
    ]
    if trend:
        bullets.append(trend.strip())
    bullets.append("(Rule-based — set ANTHROPIC_API_KEY for a written analysis.)")
    return {
        "analysis": bullets,
        "recommendations": [
            f"{a.product_name}: {analyses.get(a.sku, {}).get('recommendation')}"
            for a in ranked
            if analyses.get(a.sku, {}).get("priority") in ("high", "medium")
        ],
    }


async def summarize_overall(aggregates, analyses, store_rate, monthly) -> dict:
    if not settings.anthropic_api_key:
        return _overall_fallback(aggregates, analyses, store_rate, monthly)
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    try:
        resp = await client.messages.create(
            model=settings.claude_model,
            max_tokens=700,
            system=OVERALL_PROMPT,
            messages=[{"role": "user", "content": _overall_facts(aggregates, analyses, store_rate, monthly)}],
        )
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        verdict = json.loads(text[text.index("{") : text.rindex("}") + 1])
        base = _overall_fallback(aggregates, analyses, store_rate, monthly)
        analysis = verdict.get("analysis", base["analysis"])
        if isinstance(analysis, str):  # normalize to bullet list
            analysis = [analysis]
        return {
            "analysis": analysis,
            "recommendations": verdict.get("recommendations", base["recommendations"]),
        }
    except Exception:
        return _overall_fallback(aggregates, analyses, store_rate, monthly)


async def analyze_sku(agg: SkuAggregate, store_rate: float) -> dict:
    if not settings.anthropic_api_key:
        return _fallback(agg, store_rate)

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.anthropic_api_key)
    try:
        resp = await client.messages.create(
            model=settings.claude_model,
            max_tokens=512,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": _facts(agg, store_rate)}],
        )
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        verdict = json.loads(text[text.index("{") : text.rindex("}") + 1])
        # Keep only the expected keys, fill any gaps from the fallback.
        base = _fallback(agg, store_rate)
        return {k: verdict.get(k, base[k]) for k in base}
    except Exception:
        return _fallback(agg, store_rate)
