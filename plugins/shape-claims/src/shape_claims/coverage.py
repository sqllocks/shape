"""Summarize coverage of the experimental attack registry."""

from shape_claims.registry import AREAS, STATUSES


def coverage(cards: dict[str, dict]) -> dict:
    """Count validated cards by area and status."""
    by_area = {area: dict.fromkeys(STATUSES, 0) for area in AREAS}
    missing_generator = []
    held_out = []
    for card_id in sorted(cards):
        card = cards[card_id]
        by_area[card["area"]][card["status"]] += 1
        if card["generator"] is None:
            missing_generator.append(card_id)
        if card["held_out"]:
            held_out.append(card_id)

    return {
        "format": "shape-attack-coverage",
        "version": 1,
        "experimental": True,
        "total": len(cards),
        "by_area": by_area,
        "missing_generator": missing_generator,
        "held_out": held_out,
    }


def render_markdown(report: dict) -> str:
    """Render the coverage counts as a Markdown table."""
    rows = [
        "| Area | " + " | ".join(STATUSES) + " |",
        "| --- |" + " ---: |" * len(STATUSES),
    ]
    for area in AREAS:
        counts = report["by_area"][area]
        rows.append(f"| {area} | " + " | ".join(str(counts[status]) for status in STATUSES) + " |")
    return "\n".join(rows)
