# Remaining player mechanisms — integration record

PBEM policy remains disabled, not deleted. Canonical input validation, save/actor
binding, reference visibility, domain feasibility, and authoritative execution
remain enabled.

## Current work

- Housing: reuse construction projects, commitments, spatial development reserves,
  physical tiles/services, and ownership. Player commands must not create a free
  finished house or choose an authoritative sponsor/cost. Completed homes now
  materialize an owner-private child location and canonical location-backed home
  storage; destruction closes access, evacuates occupants, and retains history.
  Public context is actor-location-authoritative, filters private graph/LOD
  destinations, and records the entrance link privately.
- Wilderness: reuse finite resource nodes and canonical inventories. New public
  options/observe/forage adapter is integrated. Authored creatures are not
  equivalent to generated animal populations; do not mark wildlife simulation complete.
- Organizations: canonical profiles, roles, and memberships already support
  characters. Public formation, voluntary invitations, membership reads, leave,
  and disband workflows are integrated. Disband preserves collateral by refusing
  when homesteads or pending debtor/beneficiary obligations remain attached.
- Presentation: associate accepted narrative with a scoped recorded image without
  pretending the backend has inspected pixels or can retrieve an unavailable asset.

## Implemented source delta

- `player.housing.interact`: rights and cost quotes, escrowed construction,
  interrupted work, physical completion, occupancy/vacating, usable private
  interior/home storage, and destruction/evacuation handling.
  New eligible generated worlds receive a development opportunity, not a free house.
- `player.wilderness.interact`: local finite-resource observation and collection,
  persisted discoveries, exact provider-owned time, rollback and replay. Explicitly
  authored visible creatures are listed; generated wildlife ecosystems remain absent.
- `player.organizations.interact`: informal associations over canonical factions,
  roles and memberships. No free treasury, territorial sovereignty or invented goals.
- Scene-image cues can be recovered through `buildImageCue(recover_current=true)`
  while current, unconsumed and unexpired. This is not retroactive to old cues.
- Public contract version is `WE-ACTION-CONTRACT-2.2`; shipped instructions and
  schemas are updated together. Native ChatGPT image/text co-presentation remains
  an observed limitation, not a backend fix claimed complete.

The first direct regression run stopped on a generated-bootstrap count mismatch:
98 passed, one failed (expected four NPCs, observed seven). This was corrected:
four original NPCs plus three deterministic local service providers are now checked
by exact identity, location and role. The bootstrap test file then passed 4 tests.
Pytest's root conftest forces a disposable database before app import and blocks
real tunnel launches; it does not inherit the player's runtime database.

## Actual MyGPT presentation check

Conversation: `6aa61e46-9fd8-83e8-b5b3-ed2e22ee57c2`.
QA save: `codex_social_qa_2026_09_12_b`; Mara, revision 34, world time
`1492-01-02T01:00:00+00:00`.

One current-scene image was requested after an actor-scoped context refresh,
explicitly requiring story and options first. The resulting response showed only
the image (Snowy Hearthcross Exchange at Night). A screenshot confirmed a snowy
nighttime settlement. It did not establish pixel-perfect canonical fidelity.

A subsequent text-only recovery displayed scene prose and a bullet list of local
interactions without generating another image. MyGPT reported that it had not
called recordImageGeneration or publishPresentation. This is a failed single-response
presentation workflow, not a release pass. Backend association alone cannot make
ChatGPT's native image-generation response preserve accompanying text.

## Release status

The tested player-mechanism source was deployed to the existing installation with
code and SQLite backups under the private deployment evidence directory. The
helper performed no campaign repairs; quick_check was `ok`, foreign_key_check
reported zero violations and the checked campaign clock was unchanged. The
backend restarted using its existing key (protected auth status 200). Local
capabilities confirmed contract 1.4, all three new providers and PBEM disabled.

Actual MyGPT read-only options calls succeeded for all three providers with
revision 34 and time 01:00 unchanged. The old QA save had no housing rights or
owned properties, no local wilderness resources/creatures, and available informal
group formation with local Hesta and Tessa as invitation candidates. Empty options
are not a successful house-building or foraging playthrough.

MyGPT also found one ordinary context receipt still reporting contract 1.3 after
upgrade. The reproduced cause was an implicit context-only identity that did not
include the contract version. The fix versions only that read identity; explicit
keys and plan/execute identities remain unchanged, and historical rows stay intact.
The regression and four existing context-version tests passed. The fix was deployed
with another backup, no campaign changes, SQLite integrity OK and protected status
200. The real context-capacity benchmark was regenerated after the router change.

An actual MyGPT execution then formed Hearthcross Helpers and invited Hesta, who
accepted under the provider's neutral willingness policy. A separate membership
read confirmed Mara as leader and Hesta as member. Formation advanced revision
34 to 35 without time; the invitation advanced revision to 36 and exactly five
minutes, to 01:05. Money (73.8821635 gp), inventory and HP were unchanged. This
qualifies the informal group workflow, not cult doctrine, coercion or sovereignty.

The existing private GPT was refreshed through its editor: current source
instructions and the live Action schema were saved together. The UI confirmed
GPT Updated / Invite-only. The imported schema reports contract 1.4 and the same
five public operations. Authentication was not changed.

A new GPT chat was necessary: the old conversation explicitly retained the older
GPT version after reload. In the refreshed chat, resume succeeded for the same
Mara save at revision 36/time 01:05. Ordinary unkeyed context calls returned current
contract 1.4; the second replayed the current result without a state change.
ChatGPT confirmed that buildImageCue exposes recover_current. The new QA chat is
`6aa651a5-4744-83e8-80f1-fba271fb69ad`.

The broad diagnostic stopped at 948 passed and eight failures after 31m08s.
Several failures expected obsolete PBEM receipts. Combat receipt tests now pass
(14), the existing live-combat file remains green (5), canonical reference-review
tests pass (5), and dialogue death-race/epistemic tests pass (7). The death-race
fixture now intercepts the active canonical preflight, not disabled PBEM. A real
headless-client failure still required repair: it rejected canonical successful
actions merely because the optional PBEM policy was disabled. Remainder testing
and that repair are in progress; these counts do not qualify a final artifact.

Source evidence: 152 integrated mechanism/contract tests passed; 26 final
presentation/PBEM-off tests passed; release-package checks passed 42 with 1 skip
after regenerating the real context-capacity benchmark. A broader diagnostic
source run has failures and is not a release qualification. No new qualified ZIP.
The broad player-life checklist is not equivalent to the few focused workflows
tested so far. New tests must exercise public calls and persisted consequences,
not just an empty discovery response.

The subsequent constructed-interior/storage integration gate passed 180 tests
with one third-party deprecation warning. It includes canonical action/reference
contracts, public movement, post-action actor-scoped context, private event scope,
housing/construction/storage lifecycle and presentation projection. This is still
a focused source gate rather than final source/clean-package qualification.

## Actual MyGPT housing lifecycle

The same refreshed MyGPT conversation created a separate test save, `Codex
Housing QA 2026-09-13`, without replacing an existing save. Generated level-1
character Neris Grey began with 75 gp and three Travel Provisions. The generated
settlement offered a 90-day development right for a Modest Home. Its quote was
10 gp, four Seasoned Timber and four 240-minute work sessions. The local market
held 12.75 timber at 5.225 gp per unit, making the prerequisite reachable rather
than a dead-end contract.

The first mutation attempt encountered `ERR_NGROK_3200` after the earlier backend
restart and correctly stopped before changing state. Starting the installed
startup entry point hidden, with quoted paths, restored both local and public
health to HTTP 200 while opening no UI window and changing no credential. The
retry refreshed revision/catalog state before mutation.

The full retry succeeded. Four timber cost exactly 20.9 gp and ten minutes.
Construction start escrowed 10 gp and four timber without advancing time. Four
work calls each advanced exactly 240 minutes and progressed 1/4 through 4/4.
Completion consumed both escrow commitments once; occupancy advanced no time.
Final state was revision 13, `1492-01-02T00:10`, 44.1 gp, three provisions,
zero free timber, completed/habitable/occupied. Conservation reconciled as
75 - 20.9 - 10 = 44.1 gp and 0 + 4 - 4 = 0 timber. Total elapsed time was
970 minutes. No separate wait, travel, image, unrelated action or other-save
operation occurred.

This live test also exposed a real generation-quality gap: a requested small
temperate woodland frontier produced tundra/snow at the start and placed the
requested nearby forest 173.68 miles/hours away. Housing is viable, but prose
setting intent currently cannot author typed local terrain/scale constraints.
That typed WESPACE input seam is now implemented as the optional closed
`spatial_brief`: starting terrain, compatible climate and relationship scale.
The starting location is selected from real generated cells and WESPACE remains
the authority for routes, water and distance. Omission retains legacy generation
and bootstrap digests. Keyword inference and art-derived geography were not used.

The interrupted diagnostic's eight known failures have also been reconciled.
PBEM compatibility remains available only by explicit opt-in and is off for
normal gameplay. Canonical availability now denies incompatible non-combat
actions before time planning during active combat, preserving zero time and
zero mutation. Targeted compatibility, spatial and adjacent failure selections
are green; final source and clean-extracted package qualification remain.
