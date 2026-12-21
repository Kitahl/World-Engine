# Player checklist: connection and recovery wave

Scope: working source, action contract `WE-ACTION-CONTRACT-2.4`, database schema 32.
This is not a packaged release or a live-game qualification.

## Implementation

1. **Knowledge:** new registered `player.knowledge.interact` adapter reuses
   `we4_beliefs` and strict information transfers. Options/journal show the
   controlled character's beliefs, not canonical truth. Tell transfers an
   existing held belief to one visible local NPC, advances five minutes in the
   same transaction, and rechecks conditions before committing. No new knowledge
   table, caller-authored truth, remote telling, or private NPC interpretation.
2. **Work recovery:** cancelled construction activities no longer trap their
   projects. Restart preserves accumulated work; resume charges the residual
   interval. Public routing recognizes an explicitly interrupted construction
   result without weakening other exact-time checks. A two-unit build at one
   unit per 120 minutes still requires 240 minutes across interruptions.
3. **Equipment:** reused the existing market/equipment/maintenance chain without
   replacing its backend. Public lifecycle coverage now includes purchase,
   equip, authored use, charge/durability depletion, consumption, unequip,
   repair/recharge material settlement, and reopen/replay. Ammunition-specific
   behavior, spoilage, modification and salvage are not claimed.
4. **Chat planning:** registered provider matches no longer simultaneously
   recommend that no supported action family exists. An HTTP scenario submits
   natural text, obtains canonical discovery/travel requests, executes them,
   and replays after reopening without duplicate movement/time. This remains
   a bounded suggestion mechanism, not a universal natural-language parser.
5. **Visibility:** whole-response canaries exposed hidden NPCs in social and
   organization candidate lists. The same existing visibility metadata now
   gates those lists before their limits and gates exact-ID interactions.
   Ordinary interaction options/targets and dialogue references were aligned
   as well; knowledge of an identifier grants no visibility or access.
6. **Setup handoff:** current GPT instructions were over the 8,000-character
   builder limit. Condensed them, retained setup/action/narration safeguards,
   and added a UTF-8 size guard. OpenAPI exports and contract expectations were
   refreshed together. No new GPT Action endpoint was added.

## Evidence and limitations

- Librarian doctor: **OK**, 11 entities, zero findings, committed snapshot
  `542963cb10494e1694af03861b35594365df84a4`, catalog digest
  `sha256:8f263c8fc2a115344d3fc17d5e8e33006d72245430783fa17b7245fa1cc24db4`.
  Context lookup returned runtime-action-routing, save-lifecycle, and
  living-simulation boundaries. This does not certify dirty working files.
- Existing graph queried with its vocabulary: knowledge, activity, equipment,
  bootstrap, discovery, registry. The graph is from September 6 and its package
  reports skill/version drift; it was navigation only, not change authority.
- Generated survival/bootstrap and save slots: **7 passed**.
- Natural-text proposals and HTTP discovery/travel/reopen: **7 passed**.
- Canonical contracts, structured errors, current instruction limits, and
  public catalog: **157 passed**, one existing Starlette/httpx warning.
- Sol/Terra ran independent focused checks; final root integration results
  are recorded below rather than summed with overlapping worker runs.

Final root runs:

- Equipment + knowledge + construction/jobs lifecycle + social + ordinary
  interaction scenarios: **18 passed in 90.38 seconds**, one existing warning.
- Social + knowledge + organization regressions after all visibility fixes:
  **27 passed in 98.65 seconds**, one existing warning. These runs overlap.
- Final instructions + proposals + HTTP proposal execution: **8 passed in
  19.16 seconds**, one existing warning.
- Independent Sol review of social/ordinary-interaction/dialogue/organization
  visibility found no further defect; the cross-domain canary passed in 14.72
  seconds. Actor control and the PBEM policy toggle were unchanged.
- Whitespace check passed. Focused lint found pre-existing style findings in
  player_interactions (SIM102/RUF059), player_social (I001) and
  player_organizations (SIM102); no whole-repository clean-lint claim.
- Checklist reconciled to **22 VERIFIED, 93 PARTIAL, 43 MISSING**. Newly checked:
  30 (interrupt/resume work), 43 (item lifecycle), 48 (charge-based maintenance).
  Rows 14 and 35 move from missing to partial, not complete.

Integration failures were corrected before these final runs: a new-adapter
import cycle, full-envelope hidden-NPC leaks, stale cancelled construction
activity handling, and missing interrupted-time recognition. A draft test's
180-minute completion expectation was rejected against the authored 240-minute
cost; no speedup was introduced to satisfy it. A speculative extra activity
cancellation change was not made after source showed the edge unreachable.

### Real MyGPT check

Read-only discovery was attempted in the actual World Engine MyGPT. It returned
`ERR_NGROK_3200`: the configured endpoint was offline. Live version/capabilities
could not be verified. No campaign was bootstrapped, switched, reset, or advanced.
Conversation: `6aa77513-79d0-83e8-a77f-921c2fb2d90b`.

### Remaining work

Keep the numbered master checklist and three evidence ledgers as the coverage
inventory. This wave does not finish business acquisition/staffing, planting or
livestock, companion combat/tasks, loans/property transactions, arbitrary
transport, social agreements/family, or player-led warfare. Some underlying
systems exist; each next connection must establish a public actor-authorized
path, resource/time consequences, and recovery before receiving a checkmark.

Next high-leverage order: existing property/production rights and acquisition;
training/qualification to available activity options; organization resource and
task authority; then missing domain mechanisms identified by source evidence.
Restore the existing Companion endpoint before live MyGPT qualification; qualify
the final extracted ZIP separately. Do not silently substitute source tests for
either boundary.
