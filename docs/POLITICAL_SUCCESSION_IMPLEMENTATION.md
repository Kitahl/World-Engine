# Political Vacancy and Succession Implementation

## Scope

This slice closes one authority-consistency gap. Ordinary associations already
had eligible-NPC death succession in `OrganizationKernel`; that path remains in
place. Polities additionally require their exact `government=true` organization
role and canonical `factions.leader_id` to change together. The new political
succession owner records that transition as a durable vacancy.

This is not an election, candidacy, hereditary-law, regency, coup, or general
constitutional framework.

## Source behavior

`PoliticalSuccessionKernel` recognizes only an active `WE-CIV-POLITY-1.0`
profile whose configured government role is succession-enabled, held by the
unavailable incumbent, and synchronized with the faction leader before the
transition starts.

The holder is vacated before any successor is considered. Eligible automatic
successors are living, capable NPCs with active membership, exact role
eligibility, and the same canonical faction. The result is closed and bounded:

- exactly one eligible path fills the role and faction leader atomically;
- multiple eligible NPC/character-offer paths create a contested vacancy;
- no eligible path creates an unfilled vacancy;
- exactly one explicitly authored character contingency creates a private
  offer, never an accepted appointment.

The player is never selected automatically. A character vacancy offer requires
the trusted `WE-ORGANIZATION-OFFICE-SETUP-1.1` contract with
`vacancy_succession_enabled=true`. Version 1.0 setups and old saves retain the
previous incumbent-appointment-only behavior. The same closed public office
provider returns either `incumbent_appointment` or `vacancy_succession`; callers
can submit only the returned `offer_id` and `accept|refuse`.

Acceptance revalidates the vacancy, polity, role, territorial control, source
event, recipient, expiry, and exact empty authority state. It establishes only
ordinary membership/role eligibility and then synchronizes the role and faction
leader. It grants no assets, territory, forces, orders, funds, or command mode.

## Durable records

- `political_vacancies` records filled, contested, offered, or unfilled polity
  vacancies without replacing faction or organization authority.
- `political_succession_pending` stores only an unavailable actor and cause when
  an abnormal legacy actor holds more canonical government roles than one death
  cascade may safely reconcile.
- `organization_office_vacancy_offers` stores the immutable private terms and
  source binding for a character contingency.
- `organization_office_vacancy_response_receipts` gives vacancy responses the
  same server-key idempotency boundary as incumbent appointment responses.

Public vacancy projection omits private candidate and recipient data. Normal
office `options` remains read-only and returns only live offers for the selected
character.

## Integration seams

Schema installation is additive through the existing owners:

- `PoliticsKernel.install_schema_db` installs `political_vacancies`;
- `OrganizationOfficeKernel.install_schema_db` installs vacancy offer/receipt
  tables and adds the default-off policy flag to existing policy tables.

The existing NPC death cascade now lets political succession own a government
leader. In `world_layers.apply_succession`, the legacy faction-leader rewrite is
skipped when the integrated reconciliation call returns a polity result:

```python
PoliticalSuccessionKernel(engine).reconcile_faction_leader_death_db(
    db,
    campaign_id,
    faction_id,
    dead_npc_id,
    revision=revision,
    world_time=world_time,
)
```

`OrganizationKernel._apply_succession_db` then resolves the exact polity role
and faction leader together. Ordinary association roles continue through its
existing successor selection.

All three canonical Rules character-death writes now call:

```python
PoliticalSuccessionKernel(engine).resolve_character_death_db(
    db,
    campaign_id,
    character_id,
    revision=revision,
    world_time=world_time,
)
```

The wrapper scans at most 32 exact canonical government roles. Unrelated
association roles cannot consume that bound or block a death transition. If an
abnormal legacy actor has more, the unavailable actor and cause are persisted;
the existing daily `PoliticsKernel.step_db` drains one actor and at most 32 roles
per boundary, reporting `succession_roles_reconciled` and
`succession_actors_deferred`. The actor remains dead and living-authority checks
reject the deferred offices in the meantime. New assignments reject a 33rd
`government=true` office for one actor.

## Remaining boundaries

Authored character contingencies currently originate from an NPC sovereign's
trusted office setup; a later character incumbent does not gain a public or
automatic power to nominate a successor. Contested vacancies remain contested
records rather than silently choosing by identifier. No dispute-resolution,
election, regency, inheritance, removal hearing, or public vacancy browser is
claimed by this source slice.

Per the implementation-only order, no tests, compilation, simulation, browser,
or runtime qualification were run for this change.
