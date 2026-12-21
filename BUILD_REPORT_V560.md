# World Engine 5.6.0 build report

Status: release preparation; consult the final hash-bound handoff before treating
an archive as qualified. Current implementation evidence and outstanding gates
are maintained in `docs/EMERGENT_LIFE_IMPLEMENTATION_STATUS.md`.

## Integration approach

The update reuses the existing Agency planner and MOP executor, NPC Life job
reservations, Economy balances, Politics commitments/projects, Quest graph and
transition receipts, Rules objects, Population cohorts, Environment simulation,
and WESPACE/Mapwright geometry. New tables own only missing organization,
activity, enrollment and command/settlement state. No second simulator, wallet,
quest runtime, XP system or population headcount authority was introduced.

All cross-domain writes use the owning domain's transaction-aware primitives.
Stable command/session/terminal identities prevent duplicate execution. Player
participation is explicit and actor-bound. Closed projections keep private
metadata, validation evidence and escrow/provenance internals out of play output.

The supplied design/research packages were treated as evidence and proposed
requirements, not execution authority. The stale-schema donor implementation was
not copied wholesale; its reproducible failure scenarios informed regression
tests. The earlier source reviews document those findings.

## Public workflow

Continue using the existing Companion launcher and **Play in ChatGPT**. The
player talks through their ChatGPT account; no new OpenAI API subscription/key is
introduced by this release. New Game, campaign slots, bootstrap and resume remain
within `resolveTurn`, alongside its ordinary gameplay modes. The other public
Actions remain presentation/image operations.

The new `institutions.interact` catalogue advertises the exact legal mission and
teaching commands. Offer IDs come from actor-scoped reads. Accepting a mission or
starting/cancelling teaching is a zero-time command; lesson work requires actual
elapsed time. An interrupted wait returns an exact residual-time intent; its
activity identity is different from a save slot or save `resume` mode.

The public `affordance` intent executes only the narrow, eligible local authored
investigation profile, using a returned ID and server-owned cost. It does not
grant players a generic MOP/authoring API. Local institution missions bind omitted
terminal-event locality to the offer region; explicitly authored remote targets
retain their own exact region.

The new instructions are deliberately compact (maximum 8,000 UTF-8 bytes). Do not
combine old and new instruction files or append stale schema directives.

## Persistence and runtime

Base commit: `46d44adfd4621c0cf701487ccbd99c3cd4e7e393` (5.5.2).
Current target schema: 27; WESPACE retains its own feature stage 26.
Migration is additive and does not populate an old save with a test world.
New-game demographic/work defaults do not retrofit existing campaigns.

Windows x64 uses the application-private SQLite 3.53.4 DLL when it can be loaded
before Python's SQLite module. The DLL hash and official source/license are in
`world_engine/vendor/sqlite/README.md`. There is no startup DLL download or host
Python replacement. Already-loaded unpatched SQLite uses safe rollback
journaling instead of hot-swapping a live library. Architecture and hash checks
are release gates.

Startup validates every declared runtime import and the exact Mapwright/NumPy
versions using the private interpreter. Missing or mismatched dependencies enter
the existing requirements-install path, followed by the same fail-closed probe.
This closes a reproduced case where the older four-import check accepted a venv
with Mapwright missing. It does not claim continuous repair of arbitrary changes
to an environment while an already-running engine is using it.

## Remaining boundaries

Operational organizations and construction contracts are available; general
spontaneous civilization formation and autonomous city/project planning are not
implemented. Exact named birth dates differ from approximate cohort age bands.
Strict belief transfer is opt-in; historical administrative transfer APIs retain
their documented behavior. Waits interrupt; route travel remains atomic.

The implemented tests and profiling do not establish ten-million-person active
simulation, unlimited exact-session throughput, external LLM context capacity,
narrative quality or full 4X-game parity. Actual Windows double-click/service
execution, live GPT Builder configuration, tunnel connectivity, physical audio
and comprehensive graphical behavior need separate live qualification.
