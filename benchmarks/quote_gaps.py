"""Triage missing 2.26 desktop cost fields from stored developer evidence."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path


DOCS = Path(__file__).resolve().parents[1] / "docs"
REPLAY = "desktop_replay_final_226.json"
EVIDENCE = "desktop_evidence_226.json"

# Each row is a manual source review of the named operations. Unlisted
# operations are unknown. In particular, elapsed time and an empty list of
# observed changes say nothing about a charge.
REVIEWED = (
    ("visible_term", "player.business.interact", "post_vacancy", "Future wage per shift is already in the offer.",
     "world_engine/player_business.py:_staffing_db"),
    ("visible_term", "player.companions.interact", "accept_duty", "The offer shows shift pay. Identify who pays and when before publishing it as a charge.",
     "standalone_party.py:party_options"),
    ("visible_term", "player.companions.interact", "negotiate_terms", "The offer shows the upfront amount and future sale share separately.",
     "world_engine/player_companions.py:_logistics_choices_db"),
    ("visible_term", "player.organization_civic.interact", "approve_project", "The offer lists faction funding, goods and labor. Preserve which actor or treasury pays.",
     "world_engine/civic_projects.py"),
    ("visible_term", "player.organization_civic.interact", "establish_state accept_dependency",
     "The offer's public summary shows the polity contribution or immediate tribute.",
     "world_engine/state_formation.py"),
    ("owner_amount", "player.interact", "claim_bounty", "A case can pay an eligible investigator. Check the public case's funded amount.",
     "world_engine/player_interactions.py:_justice_db"),
    ("owner_amount", "player.justice.interact", "comply", "A case disposition can require restitution or another penalty. Quote the visible disposition.",
     "world_engine/player_justice.py:PlayerJusticeKernel._safe_result"),
    ("owner_amount", "institutions.interact", "resume_work_shift", "The actor's shift carries remaining time and pay. Distinguish working from collecting a wage already owed.",
     "world_engine/player_jobs.py:_project_shift_db"),
    ("owner_amount", "player.wilderness.interact", "maintain_pasture", "Stock added to the pasture is debited from inventory, up to one unit per action.",
     "world_engine/animal_husbandry.py:AnimalHusbandryKernel.apply_db"),
    ("owner_amount", "rules.generic", "resolve_activity", "Use public activity consumption when present. An ability can consume resources or a combat action.",
     "world_engine/player_powers.py:_costs"),
    ("transfer_or_commitment", "institutions.interact", "cancel_mission abandon_mission",
     "Ends the claim to the mission reward and releases the institution's remaining reserve.",
     "world_engine/institutions.py:cancel_mission_db"),
    ("transfer_or_commitment", "institutions.interact", "cancel_teaching cancel_work_shift",
     "Check enrollment or shift settlement. A cancellation can release commitments without a new fee.",
     "world_engine/training.py:cancel_teaching_db, world_engine/player_jobs.py:cancel_shift_db"),
    ("transfer_or_commitment", "player.business.interact", "dispatch_commission",
     "Moves finished stock to freight. Keep the pending pickup balance separate from the dispatch step.",
     "world_engine/commissions.py"),
    ("transfer_or_commitment", "player.business.interact", "set_market_prices set_service_terms set_supply_agreement",
     "Show the future trade, booking or procurement terms separately from the settings change.",
     "world_engine/player_business.py"),
    ("transfer_or_commitment", "player.possessions.interact", "store retrieve lend reclaim restitute",
     "Show goods leaving or entering the player's accessible holdings. Preserve ownership and transfer direction.",
     "world_engine/player_possessions.py:_transfer_db"),
    ("transfer_or_commitment", "player.wilderness.interact", "fish forage harvest hunt trap collect_animal_product",
     "Show incoming yield and prerequisites, with the stock debit assigned to the harvest site.",
     "world_engine/player_wilderness.py, world_engine/animal_husbandry.py"),
    ("transfer_or_commitment", "player.interact", "carry pickpocket",
     "Possible inventory gain is a transfer or outcome. Avoid quoting unsafe target stock or guaranteed loot.",
     "world_engine/player_interactions.py"),
    ("transfer_or_commitment", "player.organizations.interact", "delegate_objective withdraw_objective",
     "A delegated objective can later request faction resources. Separate the delegation from procurement.",
     "world_engine/player_organizations.py"),
    ("transfer_or_commitment", "player.social.interact", "retire continue_successor",
     "Distinguish passing on funds and transferable supplies from spending the estate.",
     "world_engine/player_social.py"),
    ("no_direct_debit", "environment.interact", "ignite extinguish douse",
     "The traced environment operations require a compatible source without directly debiting item quantity.",
     "world_engine/environment.py:EnvironmentKernel.interact"),
    ("no_direct_debit", "player.interact", "activate close open pull push",
     "The direct object action updates object state or position. Time and consequences are separate.",
     "world_engine/player_interactions.py:_object_interaction_db"),
    ("no_direct_debit", "rules.check", "ability skill", "A standalone check rolls and records a result. Costs of its associated action are separate.",
     "world_engine/engine.py:WorldEngine.resolve_check"),
    ("no_direct_debit", "rules.generic", "death_save", "The roll changes death-save state without a direct goods or currency debit.",
     "world_engine/rules.py"),
    ("unknown", "agency.affordance.execute", "", "The selected authored mechanism owns inputs. Inspect a player-safe quote from that operator.",
     "world_engine/agency.py:AgencyKernel.public_affordance_quote"),
    ("unknown", "combat.next", "", "Automatic responses can consume their own action budgets and resources.",
     "world_engine/engine.py:WorldEngine.next_turn"),
    ("unknown", "player.organization_civic.interact", "campaign enact_law petition",
     "The sample's before/after policy numbers are not a transaction quote. Inspect the exact offer.",
     "world_engine/civic_policy.py"),
)


def reviewed_operations():
    rows = {}
    for category, domain, selectors, reason, source in REVIEWED:
        for selector in selectors.split() or [""]:
            operation = f"{domain}:{selector}" if selector else domain
            if operation in rows:
                raise ValueError(f"Duplicate review for {operation}")
            rows[operation] = (category, reason, source)
    return rows


def collect_gaps(docs):
    replay_bytes = (docs / REPLAY).read_bytes()
    replay = json.loads(replay_bytes)
    evidence = json.loads((docs / EVIDENCE).read_bytes())
    observations = replay["observations"]
    operations = evidence["operations"]
    if (
        sha256(replay_bytes).hexdigest() != evidence["evidence_inputs"][REPLAY]
        or replay["contract_version"] != evidence["contract"]
        or replay["index_sha256"] != evidence["index_sha256"]
        or replay["source_sha256"] != evidence["source_sha256"]
        or observations.keys() != operations.keys()
        or any(row != operations[key]["desktop_sample"] for key, row in observations.items())
    ):
        raise ValueError("The replay and joined desktop evidence describe different observations.")
    reviews = reviewed_operations()
    if reviews.keys() - observations.keys():
        raise ValueError("Some reviewed operation IDs are outside this replay.")
    rows = []
    for operation, row in sorted(observations.items()):
        cost = (row.get("example") or {}).get("cost")
        if cost not in (None, "", "Not quoted"):
            continue
        category, reason, source = reviews.get(operation, (
            "unknown", "Check the exact provider and fixture before saying there is no direct charge.", None,
        ))
        rule = operations[operation]["rule"]
        rows.append({
            "operation": operation,
            "domain": operation.partition(":")[0],
            "category": category,
            "reason": reason,
            "source": source,
            "route_note": f"docs/{rule['file']}:{rule['line']}",
        })
    return replay["source_sha256"], len(observations), rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docs", type=Path, default=DOCS)
    parser.add_argument("--domain", help="Exact capability ID, for example player.business.interact")
    parser.add_argument("--category", choices=sorted({row[0] for row in REVIEWED}))
    parser.add_argument("--details", action="store_true", help="Show operation reasons and source references")
    parser.add_argument("--json", action="store_true", help="Print structured results")
    args = parser.parse_args()
    try:
        fingerprint, sampled, gaps = collect_gaps(args.docs)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"{error}\n")
    rows = [row for row in gaps if (args.domain is None or row["domain"] == args.domain)
            and (args.category is None or row["category"] == args.category)]
    categories = Counter(row["category"] for row in rows)
    groups = defaultdict(list)
    for row in rows:
        groups[row["domain"]].append(row)
    scope = "Stored replay triage. Source classifications are review leads. Unknown entries need cost verification."
    if args.json:
        print(json.dumps({
            "scope": scope, "source_sha256": fingerprint, "observations": sampled,
            "missing_costs": len(gaps), "selected": len(rows), "categories": categories, "rows": rows,
        }, indent=2))
        return
    print(scope)
    print(f"{len(gaps)}/{sampled} missing cost fields. {len(rows)} selected.")
    print(f"Replay source SHA-256 {fingerprint}")
    print(", ".join(f"{key}={count}" for key, count in sorted(categories.items())))
    for domain, group in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])):
        counts = Counter(row["category"] for row in group)
        print(f"{domain} ({len(group)}) " + ", ".join(f"{key}={count}" for key, count in sorted(counts.items())))
        if args.details:
            for row in group:
                source = f" | {row['source']}" if row["source"] else ""
                print(f"  {row['operation']} [{row['category']}] {row['reason']} | {row['route_note']}{source}")


if __name__ == "__main__":
    main()
