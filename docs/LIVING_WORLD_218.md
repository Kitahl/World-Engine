# World Engine 5.7, desktop action contract 2.18

The six checks below cover specific public gameplay paths. Existing saves keep their authored actors, offices, services and proposals.

- [x] E057. Inn owners can close or reopen booking and set rates. An existing booking survives. A second character pays once for an available bed. See test_business_services.py and test_desktop_world_controls.py.
- [x] E085. A daily step moves eligible animals over public links, consumes finite food and carries nest age across saves. Seven days of activity are retained. See test_wildlife_ecology.py.
- [x] E086. A predator consumes an aggregate prey unit. Two individuals competing for one unit cannot both eat it. Individual prey pursuit and population genetics are outside this model.
- [x] E087. Approach can cause retreat or one attack with an owned activity. Replay cannot deal a second hit. See test_wildlife_encounter.py and test_wildlife_behavior.py. There is no separate evade command.
- [x] E121. A resident petitions and canvasses for a restitution bill. Each 30-minute campaign collects one willing local signature. Only the authorized officeholder enacts the change. See test_campaign_endorsements.py and test_civic_policy.py.
- [x] E122. A public frontier transfer changes the controller once. A counteroffer postpones payment by one day. Access permits travel, alliance blocks declaration of war, and expiry restores normal rules. See test_civic_expansion.py. The previous bilateral peace test is in test_civic_policy.py.

## Scenario requirements

Standard desktop generation with wildlife stock and room for an NPC includes a hunting bird when there is no explicit setting specification. Custom authors can attach wildlife_ecology to a wilderness_creature. The keys are territory, migration by season, nest_location, nest_season and either food_resource_id or prey_resource_id. Hostile approaches require wilderness_hostile_attack_id. Sightings report present local behavior.

The inn requires matching service ownership, operator and character credit. The owner must be alive and present. Guests in this workflow are player characters. Automated tourist demand and a free inn for each new character are outside this change.

Political choices depend on local office or residence and a real offer. For a petition-backed bill set requires_petition to true and endorsements to an integer from 0 through 10. Campaign eligibility uses visible local living NPCs with attitude at least 4 and excludes wildlife. A border_transfer proposal requires a current control_revision and an explicitly negotiable_frontier location with no civil jurisdiction, cohorts or characters present. Access is separate and requires civic_border_access. These are limited negotiation choices, not general treaty drafting.

## Verification

Disposable source checks include 188 contract and desktop inn checks, four expansion and endorsement checks, two ecology checks, two approach cases and eight service and interaction checks. Separate earlier runs overlap. The repository catalog identified commit 542963cb. The new local adapters extend that snapshot. The live ChatGPT Desktop host and complete regression suite remain unverified.
Build 15 (218b) passed the extracted Windows bridge isolated smoke check with disposable saves. PyInstaller warned about tzdata. No live account was used.
