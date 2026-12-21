"""Join developer-only contract, source and sample evidence. No game imports."""
import hashlib
import json
from pathlib import Path
import re

DOCS = Path(__file__).resolve().parents[1] / "docs"


def load(name):
    return json.loads((DOCS / name).read_text(encoding="utf-8"))


def digest(name):
    return hashlib.sha256((DOCS / name).read_bytes()).hexdigest()


def sources(operations):
    """Map each selector to one reviewed source row, never by an unscoped verb."""
    rows, context = {}, {}
    for group in ("ADVENTURE", "CIVIC", "TRADE", "SOCIAL"):
        filename = f"C2_{group}_ROUTE_NOTES.md"
        family = section = ""
        lines = (DOCS / filename).read_text(encoding="utf-8").splitlines()
        headings = [i for i, line in enumerate(lines) if line.startswith("## ")]
        context[filename] = dict(sha256=digest(filename), start_line=headings[0] + 1,
                                 shared_rules="\n".join(lines[headings[0]:headings[1]]).strip())
        for number, line in enumerate(lines, 1):
            if line.startswith("## "):
                section = line[3:]
                family = ""
                if group == "TRADE" and " · " in line:
                    family = line.split(chr(96))[1]
                if line == "## Party":
                    family = "player.companions.interact"
                if line == "## Physical interactions and crime":
                    family = "player.interact"
            for name in ("discovery", "knowledge", "justice", "social"):
                if line.startswith((f"[player.{name}.interact]", f"| [player.{name}.interact]")):
                    family = f"player.{name}.interact"
            if not line.startswith(("| ", "[player.justice.", "[player.social.")):
                continue
            first = line.split("|")[1].strip() if line.startswith("|") else line
            if group == "TRADE":
                for name in ("housing", "construction"):
                    if first.startswith((chr(96) + f"player.{name}.interact" + chr(96), name.capitalize() + " ")):
                        family = f"player.{name}.interact"
            if group == "SOCIAL" and line.startswith("| ") and first.startswith(("[player.", "Same")):
                first = line.split("|")[2]
            for literal in re.findall(r"`([^`]+)`", first):
                key = literal if literal in operations else family + ":" + literal
                if key not in operations:
                    continue
                if key in rows:
                    raise ValueError(f"Two rule rows for {key}")
                rows[key] = dict(file=filename, section=section, line=number, rule=line)
    if operations.keys() != rows.keys():
        raise ValueError(f"Unlinked rules: {sorted(operations.keys() - rows.keys())}")
    return rows, context


def build(runtime, replay, guard, typed, hashes):
    index = load("action_controller_index.json")
    index_hash = digest("action_controller_index.json")
    operations = {op["action_id"]: op for family in index["families"] for op in family["operations"]}
    if len(operations) != index["summary"]["operation_count"]:
        raise ValueError("Duplicate or missing operation in contract")
    if runtime["index_sha256"] != index_hash or runtime["execution_by_operation"].keys() != operations.keys():
        raise ValueError("Runtime report and index differ")
    if (replay["index_sha256"] != index_hash or
            not (replay["contract_version"] == runtime["contract_version"] == index["contract_version"])):
        raise ValueError("Replay, runtime and index must describe the same contract and index")
    if not (guard["source_sha256"] == replay["source_sha256"] == typed["source_sha256"]):
        raise ValueError("The desktop checks used different source snapshots")
    if any(x["observations"].keys() != operations.keys() for x in (guard, replay)):
        raise ValueError("Operation set mismatch")
    variants = {v["operation"]: v for v in typed["observations"]}
    needed = {k for k, v in replay["observations"].items() if not v["exact_parameters"]}
    if (guard["unresolved"] or typed["unresolved"] or replay["missing"] or needed != variants.keys()
            or not len(needed) == typed["requested"] == len(typed["observations"])):
        raise ValueError("Typed evidence must cover each non-identical preset once")
    rules, context = sources(operations)
    records = {}
    for key, op in operations.items():
        trial = replay["observations"][key]
        revision = guard["observations"][key]
        if (trial["operation"] != key or revision["operation"] != key
                or revision["test"] != trial["test"] or not any(runtime["execution_by_operation"][key].values())):
            raise ValueError(f"Unmatched operation or fixture for {key}")
        if key in variants and (variants[key]["test"] != trial["test"]
                                or variants[key]["stage"] != "completed" or not variants[key]["typed_parameters"]):
            raise ValueError(f"Missing original typed action for {key}")
        if (trial["stage"] != "completed" or not trial.get("example") or
                not all(trial.get(k) for k in ("published", "searchable", "preview_unchanged", "retry_unchanged"))
                or revision["status"] != "refused_and_refreshed"):
            raise ValueError(f"Missing desktop evidence for {key}")
        records[key] = dict(rule=rules[key], inputs=op["inputs"], purpose=op["purpose"],
                            controllers=op["controller_stages"], source_trace=op["trace"],
                            open_source_fields=op["open_evidence"],
                            observed_tests=runtime["execution_by_operation"][key],
                            desktop_sample=trial, stale_revision=revision, typed_variant=variants.get(key))
    doc = dict(contract=index["contract_version"], index_sha256=index_hash,
               source_sha256=replay["source_sha256"],
               controller_definitions=index["controllers"], shared_route_notes=context,
               runtime_sources=runtime["accepted_source_fingerprints"],
               evidence_inputs=hashes,
               scope="Developer evidence. Sampled effects and reviewed rules supplement static source facts. "
                     "No live model, independent autonomous authority, or all-variant claim.",
               operations=records)
    return doc


def check_archive():
    """Validate the archived links without rebinding results to a new source index."""
    doc = load("desktop_evidence_226.json")
    names = ["c12_runtime_actions.json", "desktop_replay_final_226.json",
             "desktop_revision_226.json", "desktop_variants_226.json"]
    archive = "c12_desktop_sample_226.json"
    if digest(names[0]) != doc["evidence_inputs"][names[0]] and (DOCS / archive).is_file():
        names[0] = archive
    hashes = {k: digest(k) for k in names}
    if names[0] == archive:
        hashes["c12_runtime_actions.json"] = hashes.pop(archive)
    if hashes != doc["evidence_inputs"]:
        raise ValueError("Stored evidence input changed")
    runtime, replay, guard, typed = (load(name) for name in names)
    records = doc["operations"]
    variants = {r["operation"]: r for r in typed["observations"]}
    if (runtime["index_sha256"] != doc["index_sha256"] or replay["index_sha256"] != doc["index_sha256"]
            or any(r["source_sha256"] != doc["source_sha256"] for r in (guard, replay, typed))
            or any(records.keys() != rows.keys() for rows in
                   (runtime["execution_by_operation"], replay["observations"], guard["observations"]))
            or len(variants) != len(typed["observations"]) or not variants.keys() <= records.keys()):
        raise ValueError("Inconsistent archived operation inputs")
    for key, record in records.items():
        if (record["observed_tests"] != runtime["execution_by_operation"][key]
                or record["desktop_sample"] != replay["observations"][key]
                or record["stale_revision"] != guard["observations"][key]
                or record["typed_variant"] != variants.get(key)):
            raise ValueError(f"Different archived observation for {key}")
    return doc


def main():
    doc = check_archive()
    print(f"{len(doc['operations'])} stored records linked. No current source or runtime claim.")


if __name__ == "__main__":
    main()
