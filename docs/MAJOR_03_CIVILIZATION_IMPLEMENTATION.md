# Major 03 — Civilization and politics implementation ledger

Status: **bounded appointment slice source-integrated and disposable-DB qualified; the civilization category is not claimed complete**.

## Integrated source slice

- Trusted setup content can register a bounded incumbent-office policy and its typed NPC role objective without creating a goal directly.
- The ordinary organization/agency path can turn that explicit objective into a private appointment offer only when the exact living NPC incumbent still holds the authored government role in the same campaign and locality.
- A controlled, living local character can inspect their own offer and accept or refuse it through a closed public contract. Reads never accept an office.
- Acceptance revalidates the incumbent, office, membership eligibility, active character, locality, control, and expiry in the write transaction, then synchronizes the organization role and faction leader atomically.
- The appointment grants no free assets, territory, followers, military orders, or general organization leadership. An ordinary association role cannot promote a character into sovereign office.
- Policy/source bindings are immutable and trusted-authoring scoped; callers cannot choose the NPC decision or manufacture an accepted state.

## Explicit limits

This is a narrow lawful incumbent appointment bridge, not a reimplementation or evaluation of the existing polity, politics, diplomacy, territory, infrastructure, resource, or civic adapters. Those systems remain outside this ledger's qualification scope.

The current source also already contains `player.organization_warfare.interact`. It allows a lawful selected-character sovereign to take or release an authored strategy scope's player-command mode and to issue only currently eligible, policy-derived mobilize, deploy, declare-war, raid, resolve-raid, and occupy candidates. Therefore “no public army/raid/sovereign command provider” is stale. Its real prerequisites are the existing sovereign office/faction-leader authority, an active authored civilization strategy scope and military policy, and the canonical force, treasury, supply, route, claim/casus-belli, war, and territorial records required by each candidate. This appointment test does not separately qualify that warfare chain.

The later political-succession source slice now records death/incapacity/removal
vacancies, keeps the canonical government role and faction leader synchronized,
and can expose one explicitly authored private character contingency through the
same consent provider. That later source is documented in
`POLITICAL_SUCCESSION_IMPLEMENTATION.md` and was not exercised by this ledger's
earlier focused evidence. Elections, candidacy, voting, campaigning, councils,
popular mandates, regencies, dispute resolution, and generalized player capture
of sovereign institutions remain outside these bounded slices.

Focused evidence: `tests/test_organization_office_consent.py` passed against a disposable database. It verifies that trusted registration creates no offer, normal Agency goal reconciliation and planning creates one private incumbent offer, a foreign/non-selected character is rejected, and public acceptance transfers the exact government role plus faction leadership without granting a character balance or territorial control. No live save, browser, full suite, compile, lint, or broad civilization play qualification was run by this ledger.
