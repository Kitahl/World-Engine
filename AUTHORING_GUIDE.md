# World Engine 4.7 — Safe Operator Authoring

## Invariant

**The model authors content. The database owns facts. The deterministic tick owns runtime decisions.**

The operator may stage a `world_bible`, NPC archetypes, rules, reactions, recipes, mechanism operators, geography/climate, economy/logistics, settlement/population aggregates, and lazy NPC instances. Runtime decisions remain deterministic and canonical.

### Existing business/farm and voluntary companion connections

The public business adapter can inspect and supervise an existing active,
character-owned local economy producer. It does not create ownership, an inn,
employees or customers. Normal scheduled production remains authoritative.

For the finite-extractor farm workflow, explicitly mark a real resource node
with metadata `farm_public_action_enabled: true` and provide an actual active,
character-owned local extractor. The adapter advances the normal schedule for
60 minutes. This is not planting, crop growth stages, livestock, or a new
weather-driven yield model; existing resource stock/regen rules still apply.

An NPC may explicitly offer voluntary following with a stats object:
`companion_offer: {version: 1, willing: true, fee: 5, currency_key: "gp"}`.
This is trusted setting/NPC authoring, never a player-supplied recruit payload.
Absence or revocation is not consent. At most four active/paused agreements are
held by one character; fees transfer to the NPC, and resuming a paused agreement
does not charge again. Following uses accessible direct movement links and
pauses instead of teleporting. It does not imply combat allegiance or wages.

### Player crafting profiles

Opt in an existing recipe with `metadata.player_craftable: true`. Public callers
select its ID; they do not supply ingredients, results, prices, skill or tools.
Inputs/output must reference real campaign items with positive finite quantities;
duration is `ceil(hours * 60)`, bounded to 1–1440 minutes.

- Optional `station_tag`: a canonical current-location tag or matching active
  accessible town-service kind. If a service has a constructed/registered
  interior, the character must enter that interior before using its station.
- Optional `metadata.required_tool_item_id`: a real campaign item with an enabled
  equipment profile and a functional character-owned equipment unit. It cannot
  also be consumed as a recipe input. Maintenance-locked or depleted tools do
  not qualify; crafting preserves the tool.
- Optional `skill`: a canonical qualification ID. An existing rule-object ID
  requires an actual actor grant (including institution teaching); otherwise it
  requires the matching skill proficiency on the actor's Rules profile.

These are eligibility checks, not quality rolls. Recipe DC does not introduce a
public random success mechanic. Recipe knowledge acquisition, quality/waste and
interruptible production remain separate mechanisms. Building a workshop does
not automatically author its recipes or grant a profession to the character.

## Trusted local workflow

Authoring is not a public GPT Action. Use the standalone Companion Forge or the authenticated trusted operator API. The core actions are:

1. `stage` — store one structured bulk payload in an authoring batch.
2. `validate` — static schema/reference/safety validation.
3. `dry_run` — clone the live database, promote into the clone, simulate at most 365 days, return digest/checks/warnings, then delete the clone.
4. `promote` — atomically promote only a batch whose latest dry-run passed.
5. `materialization_brief` — return the simulated aggregates + world bible for a location that needs named detail.
6. `digest` — compact current-world metrics for critique/tuning.
7. `lock` — explicitly canon-lock a generated object.
8. `list_gaps` / `log_gap` / `resolve_gap` — reactive authoring.

## Bootstrap mode

Session-zero content should normally be structured and reusable:

- one `world_bible`;
- ~20 NPC archetypes;
- a small set of rule templates;
- region/location aggregates;
- shared actions/reactions/recipes/items;
- canonical mechanism operators;
- finite markets, inventories, balances, production and logistics;
- settlement profiles and aggregate population cohorts;
- thin NPC instances only where already needed.

Prefer one structured payload over hundreds of sequential API calls.

## Lazy materialisation

When trusted context reports `content_materialization.needs_materialization=true`:

1. Request the trusted local `materialization_brief` for the location.
2. Generate named detail consistent with the returned aggregates and `world_bible`.
3. Use archetype references + deviations rather than bespoke behavior definitions.
4. Stage → validate → dry-run → promote the lazy batch.
5. Materialized NPCs have `materialized=1`.
6. If real gameplay mutates a materialized NPC, the backend automatically canon-locks it.
7. When a scene ends, a materialized NPC with no canon lock, no persistent event and no relationship is deleted from named state; the WORLD aggregate remains unchanged.

## Reactive authoring

A CHANCE rule may declare:

```json
{
  "requires_content": {
    "kind": "faction",
    "id": "red_knives",
    "gap_key": "faction:red_knives",
    "summary": "Bandit activity requires a named faction"
  }
}
```

If the referenced content does not exist, the simulation logs a `content_gap` and suppresses the unresolved event rather than inventing the missing faction at runtime. `getWorldContext.open_content_gaps` surfaces the gap next turn.

## Static gate

Generated content is rejected when it contains, among other things:

- unsupported archetypes or targets;
- invalid foreign references;
- generated CHANCE probability above `0.2`;
- DRIFT `k <= 0` or `k > 0.5`;
- invalid need values/curves;
- missing reaction `repeat_policy`;
- unsafe self-triggering reactions;
- excessive action weights;
- invalid recipe references, DC or time;
- invalid/non-finite mechanism, economy, or population values;
- broken market, route, resource, settlement, or cohort references;
- any attempted overwrite of canon-locked rows.

Very small drift values are **warned, not automatically rejected**, because v3.4+ uses fractional drift accumulators and no longer suffers the original integer-rounding permanent no-op.

## Dry-run gate

A dry-run is done on a scratch SQLite copy; it never mutates the live campaign. It checks:

- population remains inside a broad declared safety band;
- no cascade safety cap was hit;
- relationships do not saturate at their bounds en masse;
- total event volume remains bounded.

It additionally warns on:

- severe social entropy;
- 95%+ final action monoculture;
- >50% need saturation;
- depleted resource stocks.

Ordinary `sim_decision` events remain in the causal queue during validation but are not persisted to the scratch event ledger, preventing a 200-agent dry-run from generating tens of thousands of low-value history rows.

## Canon lock

Canon locks are enforced during validation and promotion. Once an NPC is materially involved in gameplay, public gameplay mutators automatically lock a generated NPC. The explicit trusted-local `lock` action remains available for facts that become canon through narration without a state mutation.

## World bible

The world bible is included in trusted context and lazy materialisation briefs, and translated into qualitative constraints in image prompts. It is the stable source for setting tone, technology, naming, magic prevalence and similar generation constants.

## Player discovery targets

`player_discovery_targets` is an optional additive, trusted-authoring array for
`player.discovery.interact`. A row has an exact ID, an existing or staged
`location_id`, a target kind (`person`, `object`, `building`, `terrain`,
`clue`, or `document`), availability (`public`, `search_only`, or `private`),
allowed actions, and bounded public title/summary. `readable_text` is bounded
and required when `read` is enabled. A target may anchor to a validated local
NPC, town service, spatial place, or scene feature.

Only public targets can be explicitly inspected or read. Search-only targets
can be found only by `search` or `listen`; private targets are stored but never
projected or discoverable by this provider. Optional `check_policy` contains
only an allowed server-owned skill and a DC from 1 through 30.

To link a discovery to knowledge, use `linked_fact_id` for an already-existing
active canonical fact and declare `belief_status`, `belief_confidence`, and
`claim_kind`. A discovery never creates or edits a canonical fact. Static
validation rejects missing facts, foreign anchors, unsupported fields, and
target-ID overwrites; dry-run and promotion remain atomic through the existing
authoring pipeline.
