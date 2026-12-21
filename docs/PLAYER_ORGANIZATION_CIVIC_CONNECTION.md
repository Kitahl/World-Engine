# Player organization civic connection

`player.organization_civic.interact` is a deliberately narrow bridge from a
player-led informal association to the existing autonomous settlement system.

At its founded home settlement, the association leader may donate its existing
shared money or items to that settlement's canonical `location` ledger. The
location must have an effective, non-contested controller. The controller is
server-derived and is never a caller-provided target. A donation takes five
canonical minutes, then revalidates the leader, association home, selected save
character, combat state, and territorial control before transferring anything.

The receiver is the *location ledger*, not a player faction or an arbitrary
NPC. Municipal civilization construction, infrastructure, research, and
expansion policies already reserve their municipal inputs from that ledger.
The connector therefore makes a guild or mutual-aid group materially affect
projects the settlement's existing autonomous authorities choose to undertake.

It does not grant any of the following:

- territorial control, government, scope configuration, project choice, or
  military command;
- withdrawal from the settlement ledger;
- remote transfer from an association's home;
- a promise that a particular donated item will be used, or a claim that a
  project exists when the autonomous systems have not selected one.

The capability is isolated in `world_engine/player_organization_civics.py`.
The engine installs `PlayerOrganizationCivicKernel`'s receipt schema and the
active `PUBLIC_ACTION_REGISTRY` includes `ORGANIZATION_CIVIC_PROVIDER`. These
are intentionally small central integrations so the provider remains
independently auditable.
