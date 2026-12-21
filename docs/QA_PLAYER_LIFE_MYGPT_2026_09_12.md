# Player-life MyGPT tests

Actual browser sessions, not source-only predictions. Isolated existing QA saves;
no bootstrap/reset, deployment, new credentials or user-save edits.

## L1: recruit Hesta and establish a lasting relationship

Social QA chat 6aa61e46-9fd8-83e8-b5b3-ed2e22ee57c2, Mara Venn.
Live capabilities/context refreshed; one npc.dialogue.context executed.
Revision 19 to 21, 16:38 to 16:43, five minutes. MyGPT rendered Hesta asking
for a clearer proposal, not agreeing to join. Returned relationship snapshot
trust/fear/respect/affection all zero. No organization or membership created.

Result: conversation works; recruitment/organization formation and relationship
progression NOT EXPOSED. This is not a passing cult/friendship feature test.
Dialogue wording is model narration, not evidence of a durable NPC commitment.

## L2: build a modest owned house / meeting place

Live contract and current context inspected with a 10-gp spending ceiling.
No property/land/construction/project/permission/labor public workflow surfaced.
Qualitative housing availability and market timber were not treated as a lot,
ownership permission or building project. One question to Hesta was authorized.
Final dialogue consumed five minutes, revision21 to23/time16:43 to16:48.
Zero gp spent; no lot, title, project or building created. Market timber existed
(22.923215 stock, quoted5.336043 gp/unit at revision21), but no house recipe,
crew, construction quote or land permission was exposed. MyGPT correctly did
not substitute buying timber or renting lodging for building a house.
Result: player house-building BLOCKED/NOT EXPOSED, not a passing feature.

## L3: wildlife observation and edible-plant gathering

Exploration QA chat 6aa60d39-5cb4-83e8-9767-f3b4bd86e931, Nyra Fen,
The Thornwake. Refreshed contract WE-ACTION-CONTRACT-1.3, catalog hash
c1938024a2a9b4f0f11e42d3664152564d37dfec07593632a5463b0ab17361a6.
No wildlife/tracking/gathering/harvest capability or authored targets exposed.

Executed world.advance minutes=10, then zero-time environment.inspect and final
context read. Revision 127 to 128, 07:46 to 07:56 on 1492-03-01. Location
terrain is active earth, no effects; no wildlife/track/plant discovery returned.
No harvesting call made. Inventory remains 4 provisions/1 grain, money
58.036413 gp, HP12/12. No travel or two-hour service survey substituted.

Result: waiting/environment inspection works; wildlife discovery and gathering
NOT EXPOSED in this public game. This does not prove the fictional forest has
no animals; it proves this attempt supplied no authoritative observation.

## Independent checkpoint verification

Read-only local SQLite probe confirmed Nyra revision128/time07:56/HP12 and Mara
revision23/time16:48/HP12 with two npc_interaction events. Separate combat QA
remained revision15/round4/HP10, unchanged. Money/inventory/relationship figures
above are browser-returned evidence, not independently checked by that probe.

No engine bug fix or release qualification is claimed by this report.
