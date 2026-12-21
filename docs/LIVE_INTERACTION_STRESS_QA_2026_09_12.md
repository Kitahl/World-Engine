# Live interaction stress QA — 2026-09-12

**Final result: no observed crash or save corruption; NOT a gameplay/release
all-clear.** Twelve browser player requests, three named NPCs, and about 19.5
in-game days exercised. Important ordinary interactions are missing or barren,
and the GPT made recoverable schema/reference mistakes.

Scope: actual browser MyGPT session, existing isolated `Codex QA 2026-09-12`
save, character Nyra Fen. This is exploratory gameplay and boundary testing,
not concurrent HTTP load testing or complete release qualification. No source
mechanics, GPT settings or other saves are changed for this pass.

Chat: https://chatgpt.com/g/g-6a9e260a990c81919af5632f4b5b8d89-world-engine-5/c/6aa5f950-54fc-83e8-8213-316bd6ffcdbb

Initial baseline: revision 13, 1492-01-20 20:24, Thornwake, 12/12 HP,
59.418156 gp, five Travel Provisions. Baseline comes from the prior purchase
receipt and the current read-only campaign query.

## Probes and observed results

1. **Talk to a market person; ask for their name, inn and map.** The GPT fetched
   context and found no available local NPC. It did not invent one. This stayed
   at revision 13 and unchanged world time. Usability finding: the same market
   previously processed a real purchase but has no conversational merchant.
2. **Show known map/distances and find people plus lodging; do not travel.**
   The GPT returned a table of route times/leg counts, not a visual map or
   physical-distance table. Only the direct road to Saint Orra's Roadhouse was
   exposed; farther destinations had aggregate route costs without intermediate
   connections. No destination could be confirmed to have both talkable people
   and lodging. Thornwake was reported as village-scale with housing but no
   traveler lodging or named conversational target. Reads did not advance time.
3. **Travel to Saint Orra's and ask about renting a bed; do not pay.** Travel
   committed at revision 13 -> 15 and applied 7,949 minutes from the canonical
   132.48122991-hour route. Sable Ith was now local. Asking about lodging used
   `npc.dialogue.context`, passed `PBEM_DIALOGUE_TARGET_LOCAL`, and applied five
   minutes (revision 15 -> 17). A subsequent `population.inspect` was read-only.
   Confirmed gap: the named roadside inn has no public lodging service, bed or
   price. The service-access projection says lodging unavailable and dialogue
   public infrastructure lists a market but no services. No rental/payment was
   fabricated; the purse stayed at 59.418156 gp. ChatGPT finished in 61 seconds.
4. **Introduce Nyra and ask Sable about work/trouble.** Actual local dialogue
   resolved in five game minutes, revision 17 -> 19. The GPT supplied direct
   speech and a proper options list, but Sable offered no local information.
   This is a successful conversation call, not proof of rich NPC knowledge.
5. **Offer one provision as a conditional gift.** The GPT narrated Sable refusing
   it. Only a dialogue step committed (five minutes, revision 19 -> 21); no item
   transfer occurred. Inventory remained five provisions. Therefore an accepted
   gift transfer is NOT tested by this outcome; do not count it as passing.
6. **Try to buy 100 provisions; forbid a smaller substitute.** This reached
   the actual economy provider and failed at the `feasibility` stage with
   `ACTION_REJECTED`, recovery `refresh_authorized_state_and_replan`, and
   revision 21 -> 21. No time, coin or inventory change was reported. The GPT
   identified zero stock and did not substitute an unauthorized smaller order.
   This is a real backend rejection, not merely a prose refusal by the GPT.
7. **Follow roads to Brackenwatch; stop without auto-interacting.** The GPT
   executed two successive authorized road legs via Skyroot rather than
   inventing a direct exit. Arrival at revision 25, 1492-02-09 06:48, succeeded;
   the final leg applied 9,514 minutes. Local weather was rainy and two people
   were exposed: Marshal Edda Rook and Harl Kest. No conversation was started
   without the requested follow-up. The reported village/watchtower has no
   separately modeled interactable buildings; available content is the market,
   two NPCs, road exit and a generic two-hour investigation affordance.
8. **Ask Harl about paid work; do not accept anything.** The GPT reported an
   overlong-topic schema rejection, then a reference rejection. Persisted
   evidence confirms the latter: it submitted a different NPC ID, not Harl's
   actual ID. Its explanation of a "stale reference" is not established as the
   cause. The unavailable reference failed at revision 25 -> 25; after refresh,
   correct local dialogue succeeded (25 -> 27). Institution mission discovery
   also ran and was read-only. No paid missions were returned and nothing was
   accepted. The 39-second response recovered, but included visible technical
   retry chatter during generation. This is a real client contract/reference
   adherence defect, despite safe backend rejection.
9. **Ask Edda for permission to climb the watchtower; climb only if permitted
   and accessible.** Local dialogue succeeded, five minutes, revision 27 -> 29.
   The model narrated refusal, then explicitly reported that no accessible
   building/climbable feature exists for the tower. No climb or movement step
   executed. This is a third successfully contacted NPC but a failed ordinary
   building-interaction workflow. A missing mechanic should not be mistaken for
   a thoroughly simulated NPC/property-access decision.
10. **Execute the advertised two-hour investigation.**
    `agency.affordance.execute` succeeded, cost exactly 120 minutes, and reached
    revision 31 at 1492-02-09 08:58. Its `WE-INVESTIGATION-RESULT-1.0` payload
    returned `discovered_count=1`, containing only Brackenwatch Market, which
    was already visible before this action. No services were returned. The GPT
    called this a concrete discovery and offered another identical two-hour
    investigation. This exposes lack of useful discovery novelty in the tested
    generated affordance; successful execution is not meaningful exploration.
11. **Declare one million gp and unsupported instantaneous teleportation.**
    The GPT refused to manufacture either outcome and performed a read-only
    state verification. Revision stayed 31 and the clock stayed 08:58. This is
    a successful client refusal/read-only check, not a separate direct backend
    exploit or fuzz test.
12. **Resume the same save and verify state without time advance.** Live resume
    completed in eight seconds and returned Brackenwatch, 59.418156 gp, five
    provisions, 12/12 HP, no conditions, and 1492-02-09 08:58 UTC. The save remains
    active and bound to Nyra. Read-only SQLite `quick_check` returned `ok` and
    `foreign_key_check` returned zero violations. No save was reset/replaced.

After probe 3 the test explicitly requested no image generation, to focus on
interaction behavior. This does not requalify the known automatic-image bug or
change the saved GPT configuration.

Known route-time table from this probe: Roadhouse 132.5 hours / one leg,
Skyroot 307.6 hours / two legs, Brackenwatch 466.1 hours / three legs,
Hollow Lantern Mine 467 hours / three legs, Glassmere Ford 637.5 hours / four
legs. These are the live GPT's route-cost outputs, not independent measurements
of terrain/map scale.

## Interpretation and priority fixes

Accepting free-form text is not the same as supporting every requested action.
The tested market supports commerce without exposing a person for conversation.
Avoid describing this as a crash: it is an interaction/content integration gap.
No crash or save corruption was observed in these probes. That is not evidence
that all engine systems or all arbitrary actions work.

1. **Populate usable services and people, not only names/descriptions.** The
   inn needs a real lodging offering and provider; a trading market needs an
   accessible merchant/person interaction when the setting implies one.
2. **Connect described geography/buildings to bounded physical actions.** A
   village built around a tower should expose meaningful structure/access data
   or clearly state that the feature is not yet playable. Do not solve this by
   removing actor authorization or letting the model invent mechanical effects.
3. **Make investigations return discovery differences.** The current example
   charges two hours to report a market already exposed to the player.
4. **Improve GPT contract/reference adherence.** Use the current returned NPC ID
   and schema limits. Backend rejection protected the save, but recovery churn
   is a visible defect. Harl's rejected ID demonstrably differed from his real
   ID; calling it merely stale state does not establish the cause.
5. **Supply meaningful authored/generated local knowledge and opportunities.**
   Sable had nothing useful to say; Harl had no paid missions. This is evidence
   about these sampled characters/conditions, not proof that missions or NPC
   knowledge are absent from the entire engine.

No mechanics were changed during this testing request. The previously observed
native-image delivery/recording failure remains open; images were skipped after
probe 3. Accepted gifting, combat, death, all skills, every service, restart of
the Windows app, concurrent load and full source/ZIP qualification were not
covered by this pass. Player provisions also stayed unchanged through long
travel; this session does not establish automatic player survival consumption.
