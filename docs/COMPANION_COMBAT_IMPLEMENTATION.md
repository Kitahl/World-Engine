# Companion combat implementation

## Scope

This implementation adds a narrow, voluntary route for a recruited NPC to
enter a new public combat on the controlled character's side. It extends the
existing `player.companions.interact` provider; it does not add an HTTP route,
player-visible combat-control endpoint, gear grant, supply pool, faction
membership, or tactical command surface.

The mechanism is intentionally bounded:

- A companion offer must be the exact public `companion_offer` version 3
  shape, including `combat_consent: {"version": 1, "role": "player_side"}`.
- The recruited companion separately accepts `accept_combat_role`. That
  agreement consumes the provider-owned five-minute agreement duration and is
  durable/idempotent like the existing recruit and duty actions.
- A combat role is projected, accepted, and auto-joined only when the NPC has
  at least one current action accepted by the same read-only
  `NpcCombatKernel._candidates_db` predicate used for server turns: an owned,
  enabled, simple, single-target offensive Rules activity. This lookup only
  reads/decodes canonical Rules records; it never rolls, consumes resources,
  changes action economy, or materializes equipment.
- `end_combat_role` is available only outside combat. Entering an exact paid
  non-combat duty, dismissal, withdrawal, or a later recruitment clears the
  role.
- At a new public combat start, the engine asks the companion kernel for
  eligible active roles. It rechecks ownership, local presence, alive state,
  consent/autonomy, custody, duty, and other active-combat participation. No
  caller-provided NPC is promoted to the player side.
- At most four role-bearing companions are added. Public caller input remains
  one controlled character and one to eight opposing NPCs; the combined public
  participant cap is thirteen.

## Frozen sides and lifecycle

`augment_public_combat_participants_db` stamps every participant in a new
public combat with a server-owned `public_side`: `player` or `opposition`.
Auto-added companions also carry an internal companion-contract reference.
The stored combat participant record is the allegiance source for that combat.

`public_combat_party_db` reads those stored sides rather than recomputing them
from current contracts. A companion that dies, loses capability, or has an
otherwise ineligible role is skipped for its own server turn; it is never
silently reclassified as an enemy. Legacy unmarked 1-character/1-NPC public
duels preserve their former fixed sides.

Combat completion and withdrawal continue to use the canonical combat
lifecycle. A player can withdraw only under the existing boundary/no-adjacent-
capable-opponent rule, now checked against every frozen opposing NPC.

## Server-owned turns

`NpcCombatKernel.resolve_public_party_response_db` handles exactly one current
NPC initiative owner. It obtains only simple offensive activities from that
NPC's canonical `rule_actor_objects` ownership, selects a capable committed
opponent from stored combat positions deterministically, and resolves the
activity through `RulesKernel`.

The player never supplies a companion action, attack bonus, damage, movement,
equipment, or target. Companion NPCs select only frozen opposition NPCs;
opposition NPCs select only frozen player-side participants. The response
projects the outcome, not a private activity inventory or any nonparticipant
target data.

Only an absent, dead/incapable, nonlocal, or withdrawn/inactive current NPC is
skippable. Missing owned actions, illegal targeting, absent required tactical
positions, pursuit failure, and Rules feasibility failures are unsupported and
roll back the public next-turn transition. They cannot create a free pass.

The action eligibility check is a setup/start gate, not a reservation. If an
owner later disables, removes, exhausts, or otherwise makes an action
infeasible after the companion has entered combat, the current server turn is
explicitly unsupported and rolls back; the companion is not silently skipped
or reclassified as hostile.

The central combat clock owns turn advancement. It may end the controlled
character's turn, then executes bounded server NPC turns until the controlled
character is current again or combat is terminal. It never chooses or resolves
a character action and never advances world time.

## Provider projection

`options` and successful recruitment expose an offer's exact public
`combat_consent` only while the NPC has a controller-supported owned action.
`status` exposes only the controlled character's active companion role, bounded
consent terms, and a boolean readiness signal; it does not expose an action
inventory. These projections do not disclose NPC combat statistics, target
preference, hidden participants, or faction-private state.
