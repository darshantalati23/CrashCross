"""The shapes a planner returns, and bounded multi-step plans.

Every step is a validated operation. A later step may use a label found by an earlier one:
"$step1.top" (the leading group), "$step1.entity", or "$step1.value" (one aggregate).
"""

from __future__ import annotations

import re

from .operations import OPERATIONS

MAX_STEPS = 4
TIME_BUDGET_SECONDS = 20  # no further step starts after this
_REFERENCE = re.compile(r"\$step([1-4])\.(top|entity|value)")


class StepError(ValueError):
    pass


def step(operation: str, **params) -> dict:
    return {"operation": operation, "params": params}


def plan(*steps: dict) -> dict:
    return {"type": "plan", **steps[0]} if len(steps) == 1 else {"type": "plan", "steps": list(steps)}


def steps_of(value: dict) -> list[dict]:
    return value.get("steps") or [{"operation": value["operation"], "params": value["params"]}]


def clarify(message: str, options=(), plans=(), *, kind: str = "choice", template: dict | None = None) -> dict:
    """A question for the user. `plans` holds what each option would run."""
    return {"type": "clarify", "message": message, "options": list(options), "plans": list(plans), "kind": kind,
            "template": template}


def offer(message: str, label: str, alternative: dict) -> dict:
    """State a limitation up front and offer the closest supported analysis."""
    return clarify(f"{message} Shall I {label[0].lower()}{label[1:]} instead?", [label, "No thanks"], [alternative, None], kind="offer")


def decline(message: str) -> dict:
    return {"type": "decline", "message": message}


def check_steps(steps) -> list[dict]:
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise StepError(f"A request can run between 1 and {MAX_STEPS} analysis steps. Ask for fewer things at once.")
    for item in steps:
        if (not isinstance(item, dict) or set(item) - {"operation", "params"} or not isinstance(item.get("params"), dict)
                or not isinstance(item.get("operation"), str) or item["operation"] not in OPERATIONS):
            raise StepError("The plan contains a step that is not an approved operation.")
    return steps


def _label(result: dict, kind: str):
    if kind == "entity":
        candidates = (result.get("resolution") or {}).get("candidates", [])
        return candidates[0] if len(candidates) == 1 else None
    rows = (result.get("table") or {}).get("rows", [])
    if not rows:
        return None
    if kind == "value":
        return rows[0].get("value") if result.get("operation") == "aggregate" and len(rows) == 1 else None
    if result.get("operation") == "group_aggregate":
        listed = result.get("params", {}).get("order") == "group"  # the first row of a list by label leads nothing
        return None if listed else rows[0].get("group")
    if result.get("operation") == "value_counts":
        return rows[0].get("value")
    return None


def fill(value, results: list[dict]):
    """Replace references to earlier steps with the labels those steps computed."""
    if isinstance(value, dict):
        return {k: fill(v, results) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, results) for v in value]
    match = _REFERENCE.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return value
    index = int(match[1]) - 1
    label = _label(results[index], match[2]) if index < len(results) else None
    if label is None:
        raise StepError(f"Step {match[1]} did not produce the single value a later step needs.")
    return label
