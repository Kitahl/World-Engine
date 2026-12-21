# Player Office Bridge — bounded implementation brief (2026-09-15)

## Decision

The smallest safe bridge is a **targeted office invitation issued by the
current lawful NPC sovereign and explicitly accepted or refused by the invited
character**. It should reuse Organization's membership eligibility and role
assignment primitives, then hand the resulting sovereign to the existing
warfare `take_command` action.

It must not let a player nominate themselves, submit office terms, assert an
election result, inherit merely because they lead an informal association, or
convert faction resource authority into government authority.

This is an appointment bridge, not an election system. A vacant-office or
constitutional election path remains separate until an authored appointing
authority and decision rule exist.

## Current source facts

### Reusable organization authority

- `OrganizationKernel._set_membership_db` validates an active organization and
  living actor, requires every `eligible_role_id` to name an existing role,
  preserves eligibility for roles already held, and writes the canonical
  membership plus an audit event (`world_engine/organizations.py:1083`).
- `OrganizationKernel._assign_role_db` accepts either an NPC or character only
  when that actor is an active member explicitly eligible for the exact role.
  Reassignment abandons goals owned by the former holder and writes the
  canonical role/audit record (`world_engine/organizations.py:1285`).
- Polity founding marks its government role with
  `state_json={"government": true}`, enables succession, makes the ruler an
  eligible member, and assigns the role through those same primitives
  (`world_engine/civilization_polities.py:931-959`).
- The warfare facade now independently requires all of: an active `polity`
  profile, a living selected character, active membership, the exact government
  role, `factions.leader_id == character_id`, and effective territorial control
  (`world_engine/player_organization_warfare.py:209`). Consequently an office
  bridge need not grant military authority itself. It only has to establish the
  canonical government invariants lawfully; the character must still choose
  `take_command`.

### Existing invitation and consent patterns

- The informal-association invitation path is useful only as a consent pattern.
  It revalidates locality, life, combat, save selection and inviter leadership
  after provider-owned time; then server-side NPC willingness decides whether
  membership is created (`world_engine/player_organizations.py:1589-1795`).
  It cannot be reused directly because `_association_db` admits only
  `informal_association`, the invite direction is character-to-NPC, and accepted
  NPCs receive no role eligibility (`world_engine/player_organizations.py:398`,
  `:1761-1777`).
- Institution missions demonstrate safe character acceptance: an offer is
  durable, only the accepting character becomes recipient, first acceptance is
  bound server-side, replay is checked, and pre-accept events cannot satisfy the
  accepted mission (`world_engine/institutions.py:615-781`). This is a useful
  transaction/idempotency precedent, but its ledger and settlement are
  mission-specific and should not be repurposed as an office ledger.
- Politics proposals cannot carry this consent. Both proposer and recipient are
  factions; accepting creates a treaty (`world_engine/politics.py:1014-1082`,
  `:1258-1332`). A character office offer is therefore not a subtype of the
  current diplomacy proposal contract.

### Existing succession is not a character office path

- `OrganizationKernel._apply_succession_db` runs only after an NPC is dead and
  selects only another living NPC membership eligible for the vacated role
  (`world_engine/organizations.py:2611-2691`).
- The separate world-layer succession chooses an NPC heir/spouse/child,
  relationship, or faction member and updates `factions.leader_id`
  (`world_engine/world_layers.py:112-235`).
- These two deterministic cascades select from different evidence and do not
  form one character-consent transaction. Neither considers a character, and
  the organization-role cascade itself does not update `factions.leader_id`.
  They must remain legacy NPC death behavior; an office bridge must not pretend
  that they already elect or appoint a player.
- `OrganizationKernel.set_membership` and `assign_role` are internal/admin-style
  entry points with no public proposer consent. Their ability to represent a
  character office is data capability, not authorization to expose them
  directly (`world_engine/organizations.py:1172`, `:1363`).

## Actual missing decision mechanic

No existing record represents all of these facts together:

1. a particular current government holder (or separately authored appointing
   authority) offered a particular office;
2. the immutable, server-authored recipient and terms;
3. the character accepted or refused;
4. the faction-leader identity and organization role changed atomically; and
5. the response can be replayed without repeating the transfer.

That targeted offer/response is the missing mechanic. The roles, memberships,
faction, polity, events, save selection, and warfare authority already exist and
must remain authoritative.

## Smallest executable design

### 1. One narrow durable offer record

Add an `organization_office_offers` table owned by a small office adapter, not a
general promises or election framework. A closed v1 record should contain only:

- `campaign_id`, `offer_id`, `faction_id`, `role_id`;
- `proposer_kind='npc'`, `proposer_id`;
- `recipient_kind='character'`, `recipient_id`;
- `transition='incumbent_appointment'`;
- immutable `terms_json` and `terms_digest`;
- `expected_holder_kind='npc'`, `expected_holder_id` and expected polity/profile
  contract identifiers;
- `source_kind`, `source_id`, optional `expires_world_time`;
- `visibility='private'` for v1;
- `status` in `offered|accepted|refused|cancelled|expired`;
- created/responded world time and revision.

The public caller supplies only `offer_id` and `accept` or `refuse`. It never
supplies faction, role, proposer, recipient, successor, eligibility, terms,
visibility, or result.

Use a separate response receipt keyed by the router-owned execution key (or a
unique offer response row with request digest) so exact replay returns the
stored result and a changed request raises an idempotency conflict.

### 2. Server-owned offer creation

There must be no public `create_offer` action. Offer creation belongs to an NPC
decision/provider with an immutable authored policy, following the existing
institution-mission agency pattern:

- candidate proposer is the living positive-HP NPC who currently holds the
  exact `government=true` role and is also `factions.leader_id`;
- candidate recipient is a living character selected by the authored policy or
  a closed canonical predicate. For the first bridge, prefer one explicit
  recipient binding produced at new-world setup; do not let the LLM or player
  submit it;
- proposer and recipient must be at the authored local polity location unless
  the policy explicitly names another existing communication mechanism;
- the organization profile must be active `kind='polity'`, territorial control
  must still be effective, and the role must be succession-enabled;
- a canonical source event/condition may gate the proposal. The decision engine,
  not the source event alone, creates the offer;
- only one live offer may target a given `(faction_id, role_id)` and recipient;
  an offer cannot overwrite another pending succession commitment.

This is where NPC/faction consent is established. An authoring payload may
install the policy, but must not directly mark the offer accepted or mutate the
office.

### 3. Actor-safe discovery and response

Expose a provider such as `player.organization_office.interact` with zero-input
`options` and mutation `respond(offer_id, response)` where response is only
`accept|refuse`.

`options` must:

- require the globally selected, living, capable character and reject active
  combat using the same checks as `PlayerOrganizationKernel`;
- return only unexpired `offered` rows whose immutable recipient is that exact
  character;
- project bounded faction and role labels from canonical rows plus expiry and
  the authored terms summary;
- never disclose foreign/private offers, other candidates, policy internals or
  incumbent private state.

Hidden, absent, stale, expired and foreign offer IDs must collapse to the same
public availability error.

### 4. Atomic acceptance

Inside one existing engine write transaction and one revision:

1. replay-check the server execution key and request digest before mutation;
2. revalidate selected character, life/capability, locality and combat state;
3. reload the offer and verify status, recipient, expiry and terms digest;
4. reload the active polity profile and exact `government=true`,
   succession-enabled role;
5. require the offer's NPC proposer still to be living, the exact current role
   holder, an active eligible member, and `factions.leader_id`;
6. require uncontested control by that faction and no conflicting live offer or
   completed response;
7. call `OrganizationKernel._set_membership_db` for the recipient, preserving
   any existing eligible roles and adding only the offered role, with state that
   records the accepted offer ID;
8. call `OrganizationKernel._assign_role_db` with
   `holder_kind='character'` and the offered role;
9. update `factions.leader_id` to the same character through one new narrow
   Organization-owned government-assignment wrapper, not ad-hoc public SQL;
10. mark the offer accepted, store the result receipt, and emit the appointment
    event.

The new Organization wrapper is necessary because `_assign_role_db` correctly
owns role assignment but deliberately does not synchronize faction leadership.
It should fail unless the role has `government=true`, the expected incumbent
matches both the role and faction leader, the recipient has just passed normal
membership eligibility, and all records share the campaign. It should perform
the role assignment and faction-leader update in the caller's transaction and
return both canonical records.

Any failure rolls back membership, role, faction leader, offer status, receipt,
event and revision together. Acceptance gives no money, inventory, land,
territorial control, troops, claims, war outcome, or automatic command-mode
change.

### 5. Refusal and cancellation

- `refuse` revalidates the exact recipient and changes only `offered -> refused`
  plus receipt/private event. It never changes membership or office state.
- Cancellation is not a player response. The same NPC authority that created
  the offer, or the system after expiry/incapacity, may change only
  `offered -> cancelled|expired` after revalidation.
- An accepted offer is immutable. Repeating the same response key replays;
  another response or altered payload conflicts.

## Visibility

- Offer creation: `PRIVATE/ENTITY` to the recipient character. If the incumbent
  also needs a durable perception, emit a separate private NPC-scoped event;
  do not broaden one event to the world.
- Refusal/cancellation: private to the affected parties.
- Acceptance: public only when the polity profile/role is public; otherwise
  private. The public event may state the new office holder and office label but
  not policy internals or rejected candidates.
- Warfare options remain separately actor-scoped. After appointment the new
  sovereign may explicitly invoke `take_command`; appointment itself does not
  issue military orders.

## Explicit rejection cases

Reject atomically and without an identity oracle when:

- the selected actor is not the immutable recipient;
- offer, profile, role, faction, proposer, recipient or source binding is stale;
- the proposer is dead/incapable, no longer holds the exact office, or no longer
  matches faction leadership;
- the role is not `government=true`, is not succession-enabled, or its current
  holder differs from `expected_holder_id`;
- the character is dead/incapable, in combat, remote, or the selected save
  changed;
- territorial control is lost/contested;
- the offer expired, was already answered, or conflicts with another live
  office offer;
- stored terms/digest/visibility are malformed;
- membership eligibility or role assignment fails; or
- the server execution key is reused with a different request digest.

No rejection may fall through into partial membership or leadership changes.

## What remains out of scope

- Elections, votes, candidacy, campaigning, councils and popular legitimacy.
- Open first-come office offers.
- Character succession from a dead ruler without a pre-existing accepted or
  still-valid authored nomination and a lawful surviving appointing authority.
- Automatic promotion of association founders, resource leaders, employees,
  companions, mission completers, or high-relationship characters.
- Office compensation, taxes, estates, land, troops, claims or diplomacy.
- Automatic `command_mode='player'`; the separate warfare action is the final
  explicit control choice.

## Suggested implementation ownership

- New `world_engine/organization_offices.py`: closed policy/offer validation,
  offer and response receipts, actor-safe projection, NPC decision application,
  and public accept/refuse provider.
- Narrow `world_engine/organizations.py` addition: one transaction-only
  government-role transfer helper that composes existing membership/role
  invariants with synchronized `factions.leader_id`.
- Narrow agency integration only for server-owned offer creation; no public
  proposer endpoint.
- Root-owned registry/schema/export/docs wiring after the contract freezes.

The first end-to-end witness should begin with an authored living NPC sovereign
and a targeted policy, let the normal NPC decision create the offer, discover it
as only the selected character, refuse in one branch, accept in another, verify
membership/eligibility/role/faction-leader atomicity, then separately take and
release warfare command. Foreign character, stale incumbent, death, lost
control, expiry, replay and idempotency-conflict witnesses are required before
claiming the bridge playable.
