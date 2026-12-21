# Remaining social and presentation delta

Historical design analysis, superseded by
`REMAINING_IMPLEMENTATION_2026_09_13.md` for current implementation status.
The shipped candidate contract is `player.organizations.interact` with
`options`, `form`, `invite`, `members`, `leave`, and `disband`; the proposed
verbs and offer-table design below are not the executable public contract.

## Result

The smallest executable organization slice is a new actor-bound **organizations.interact** adapter with actions **options, recruit, leave, members, assign_role, dissolve**. It reuses OrganizationKernel and canonical faction/economy records. The current blocker is public exposure and authority shape, not organization persistence.

The smallest presentation slice is an explicit orchestration sequence: resolve turn, accept narrative, obtain visual cue, generate native image, record image, publish presentation. Source produces each component, but no accepted presentation is bound to an image-generation record for MyGPT’s story/list/image display.

## Social/organization source anchors

| Player need | Existing kernel | Blocker / minimum adapter |
|---|---|---|
| Form group | OrganizationKernel.form_faction_organization_db takes faction, sponsor faction, local NPC members, roles, objectives, currency, contribution, revision and time ([organizations.py](../world_engine/organizations.py:178)). | It requires 2–32 local living **NPC** founders, sponsor faction, and NPC contributions. No controlled-character formation route; player-selected sponsor would forge authority. First public slice needs trusted authored charter/sponsor eligibility and server-derived costs. |
| Voluntary recruitment | _set_membership_db / set_membership supports NPC or character, eligibility and active status ([organizations.py](../world_engine/organizations.py:1030), [organizations.py](../world_engine/organizations.py:1119)). | No public offer/consent record. Add author-issued local public offer with role eligibility, capacity and expiry; provider accepts only the controlled actor’s consent, never arbitrary NPC recruitment. |
| Leave | _end_membership_db / end_membership clears held roles and abandons organization goals ([organizations.py](../world_engine/organizations.py:1360), [organizations.py](../world_engine/organizations.py:1416)). | Directly reusable through actor-owned public leave after membership reference check. |
| Assign role | _assign_role_db requires active membership and explicit role eligibility ([organizations.py](../world_engine/organizations.py:1232)). | Adapter must prove caller holds a public leader/role-authority grant; target must have accepted membership. |
| Dissolve | organization_dissolution_blockers_db and dissolve_formed_organization_db preserve identity/assets and require canonical blockers ([organizations.py](../world_engine/organizations.py:357), [organizations.py](../world_engine/organizations.py:532)). | Existing path is civilization-formed/empty only. First player version is owner/leader-requested closure after all members leave; no direct faction delete. |
| Members/roles | public_profile_snapshot exposes only campaign/faction/kind for active public profile ([organizations.py](../world_engine/organizations.py:1348)). | Add bounded projection: public identity/roles, visibility-permitted members, caller’s own membership/eligible roles. Never expose state JSON, objectives, agency goals, audit or private membership. |
| Resources | Formation uses EconomyKernel._transfer_balance_db into canonical faction owner balance ([organizations.py](../world_engine/organizations.py:288), [economy.py](../world_engine/economy.py:567)). | No second wallet. First slice should omit withdrawals and either omit resource totals or show a deliberately public summary. |

Use the receipt/active-save transaction pattern from PublicInstitutionKernel ([public_institutions.py](../world_engine/public_institutions.py:205), [public_institutions.py](../world_engine/public_institutions.py:266)), but in a dedicated PublicOrganizationKernel.

Minimal state: **organization_public_offers** (issuer, faction, location, roles, visibility, capacity, expiry) and **organization_public_commands** (actor/action/request digest/result/revision/time). Do not expose player-created sovereign factions, forced recruitment, resource withdrawal, or private membership in this slice.

## Presentation source anchors and mismatch

- app.resolve_turn builds narrative after execute and attaches turn directives/cues ([app.py](../app.py:2021)).
- TurnRouter already has narrative.manage and presentation-only visual.cue ([turn_router.py](../world_engine/turn_router.py:571), [turn_router.py](../world_engine/turn_router.py:583)).
- _infer_turn_image_cue derives a cue from completed move/combat requests ([app.py](../app.py:190)).
- buildImageCue validates the visual action; recordImageGeneration validates cue token and observed subject ([app.py](../app.py:2130), [app.py](../app.py:2164)).
- publishPresentation persists packet/turn/revision/narration/choices; desktop projects latest/listed accepted presentations ([app.py](../app.py:2189), [desktop.py](../world_engine/desktop.py:742)).

**Mismatch:** PublishPresentationRequest has presentation ID, packet ID, turn ID, revision, narration and choices, but no image record/reference ([app.py](../app.py:952)). Image recording is a separate cue-token endpoint. The engine intentionally does not receive or certify image pixels ([app.py](../app.py:864)), and the desktop presentation list therefore cannot prove or render a story-to-image association.

**Smallest fix:** add optional opaque image_generation_id/image_ref to publish presentation. Validate it refers to an existing campaign image record whose cue turn/subject scope matches the packet. Project only safe image metadata/reference in latest presentation and desktop list. Do not add pixel analysis or a second narrative engine.

MyGPT sequence: call resolve turn; render narrative/choices; if cue exists, generate image natively; record it with cue token; publish accepted narration plus recorded image ID; refresh latest/list presentation. The image remains presentation-only, never mechanics authority.

## Source-only verdict

Existing organization and narrative/visual kernels are substantial. Two bounded adapters remain: consented public organization authority over faction-backed state, and accepted-presentation to recorded-image association.
