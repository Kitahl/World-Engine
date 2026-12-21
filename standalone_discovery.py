"""Public observation menus and bounded, capability-specific receipts."""

import math
import re
import unicodedata

DISCOVERY = "player.discovery.interact"
KNOWLEDGE = "player.knowledge.interact"
SPEECH_LABELS = {"tell": "Tell", "share_secret": "Confide in", "spread_rumor": "Spread a rumor to",
                 "lie": "Lie to", "contradict": "Correct a lie to"}


def _rows(value):
    return (r for r in value if isinstance(r, dict)) if isinstance(value, list) else ()


def _text(value, limit=100):
    if not isinstance(value, str):
        return ""
    clean = "".join(
        " " if unicodedata.category(c).startswith("C") else c
        for c in value[:limit * 4]
    )
    return " ".join(clean.split())[:limit]


def _id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", value))


def observation_choices(discovery: dict, knowledge: dict, people: list[dict], *, expanded=False) -> list[dict]:
    choices = []

    def add(label, cap, action, **params):
        choices.append(dict(label=label, capability=cap,
                            parameters=dict(action=action, **params)))

    if isinstance(discovery, dict) and discovery.get("action") == "options":
        add("Search the area (10 min)", DISCOVERY, "search")
        add("Listen (5 min)", DISCOVERY, "listen")
        add("Discovery journal", DISCOVERY, "journal")
        targets = []
        for row in _rows(discovery.get("targets")):
            tid = row.get("target_id")
            actions = row.get("actions")
            if not _id(tid) or not isinstance(actions, list):
                continue
            allowed = [a for a in ("read", "inspect") if a in actions]
            if allowed:
                targets.append((tid, _text(row.get("title")) or "Target", allowed))
        targets.sort(key=lambda t: "read" not in t[2])
        for i, (tid, title, actions) in enumerate(targets if expanded else targets[:24], 1):
            for action in actions:
                add(f"{action.title()} {title} [{i}]", DISCOVERY, action, target_id=tid)

    if isinstance(knowledge, dict) and knowledge.get("action") == "options":
        add("Knowledge journal", KNOWLEDGE, "journal")
        local = {p["id"] for p in _rows(people) if _id(p.get("id"))}
        recipients = {}
        for row in _rows(knowledge.get("local_recipients")):
            npc = row.get("npc_id")
            if _id(npc) and npc in local:
                recipients.setdefault(npc, _text(row.get("name")) or "Local NPC")
        if not recipients:
            return choices
        count = 0
        for i, fact in enumerate(_rows(knowledge.get("known_information")), 1):
            if not expanded and i > 24:
                break
            fid = fact.get("fact_id")
            if not _id(fid):
                continue
            uncertainty = fact.get("uncertainty")
            if not isinstance(uncertainty, dict) or uncertainty.get("status") != "believes":
                continue
            confidence = uncertainty.get("confidence")
            if type(confidence) not in (int, float) or not .1 <= confidence <= 1:
                continue
            for j, (npc, name) in enumerate(recipients.items(), 1):
                actions = fact.get("speech_actions", ["tell"])
                if not isinstance(actions, list):
                    continue
                for action, label in SPEECH_LABELS.items():
                    if action in actions:
                        add(f"{label} {name} [{j}] about belief #{i} (5 min)", KNOWLEDGE,
                            action, fact_id=fid, npc_id=npc)
                        count += 1
                        if not expanded and count == 12:
                            return choices
    return choices


def _finding(row):
    out = {}
    for key, limit in (("title", 120), ("summary", 600),
                       ("readable_text", 3000), ("kind", 48)):
        value = _text(row.get(key), limit)
        if value:
            out[key] = value
    return out


def _belief(row):
    out = {"label": "BELIEF"}
    if row.get("source_kind") in ("fact", "secret", "belief", "rumor"):
        out["source_kind"] = row["source_kind"]
    out["statements"] = [
        {"action": item["action"], "world_time": _text(item.get("world_time"), 40)}
        for item in _rows(row.get("statements"))
        if isinstance(item.get("action"), str) and item["action"] in SPEECH_LABELS
    ][:12]
    for key in ("subject_key", "predicate"):
        value = _text(row.get(key), 120)
        if value:
            out[key] = value
    value = row.get("belief_value")
    if isinstance(value, dict):
        value = value.get("value")
    if isinstance(value, str):
        out["belief_value"] = _text(value, 300)
    elif (
        type(value) is bool
        or (type(value) is int and value.bit_length() <= 63)
        or (type(value) is float and math.isfinite(value))
    ):
        out["belief_value"] = value
    uncertainty = row.get("uncertainty")
    if isinstance(uncertainty, dict):
        safe = {}
        status = _text(uncertainty.get("status"), 48)
        if status:
            safe["status"] = status
        confidence = uncertainty.get("confidence")
        if type(confidence) in (int, float) and 0 <= confidence <= 1:
            safe["confidence"] = confidence
        if safe:
            out["uncertainty"] = safe
    return out


def _action_search(proposals):
    """Only return player-facing candidates from the engine's discovery result."""
    from world_engine.action_contracts import ActionContractError, validate_action
    from world_engine.action_proposals import MAX_LOCAL_CHOICES, MAX_PROPOSALS

    out = {"action": "actions", "candidates": [], "ambiguous_targets": []}
    if not isinstance(proposals, dict):
        return out
    for item in _rows(proposals.get("candidates")):
        cap, params = item.get("capability"), item.get("parameters")
        label = _text(item.get("label"), 200)
        if not label or not isinstance(cap, str) or not isinstance(params, dict):
            continue
        try:
            params = validate_action(cap, params)
        except ActionContractError:
            continue
        out["candidates"].append(dict(label=label, capability=cap, parameters=params))
        if len(out["candidates"]) == MAX_PROPOSALS:
            break
    for group in _rows(proposals.get("ambiguous_targets")):
        choices = []
        for item in _rows(group.get("choices")):
            label = _text(item.get("label"), 200)
            if label and _id(item.get("id")):
                choices.append({"id": item["id"], "label": label})
            if len(choices) == MAX_LOCAL_CHOICES:
                break
        if choices:
            out["ambiguous_targets"].append({"field": _text(group.get("field")), "choices": choices})
    return out


def observation_receipt(capability: str, result: dict) -> dict:
    if not isinstance(result, dict):
        return {}
    action = result.get("action")
    if capability == DISCOVERY and action == "actions":
        return _action_search(result.get("action_proposals"))
    if capability == DISCOVERY and action in (
        "search", "listen", "read", "inspect", "journal"
    ):
        out = {"action": action}
        for key in ("new_findings", "records"):
            rows = result.get(key)
            if isinstance(rows, list):
                out[key] = [_finding(r) for r in _rows(rows[:24])]
        target = result.get("selected_target")
        if isinstance(target, dict):
            out["selected_target"] = _finding(target)
        return out
    if capability == KNOWLEDGE:
        if isinstance(action, str) and action in SPEECH_LABELS:
            sent = result.get("transmitted")
            if action != "tell" and type(sent) is bool:
                return {"action": action, "transmitted": sent}
            return {"transmitted": sent} if type(sent) is bool else {}
        if action == "journal":
            rows = result.get("entries")
            return {"action": "journal", "entries": [
                _belief(r) for r in _rows(rows[:24] if isinstance(rows, list) else [])
            ]}
    return {}
