# Public possessions/storage evidence

Status: focused HTTP evidence only; this is not release qualification.

`player.possessions.interact` is a closed public-turn capability. It discovers
only storage records at the controlled character's current location which are
public, character-controlled, or currently leased. A missing, remote, hidden,
foreign, or expired record is collapsed by `action_references` to
`ACTION_REFERENCE_NOT_AVAILABLE` before execution and is repeated in the
provider write transaction.

Storage has no parallel item ledger. Its actual goods are canonical
`inventories` rows with `owner_kind='location'` and the existing local location
ID as owner. A storage configuration must name that same existing location;
all movement calls `EconomyKernel._adjust_inventory_db`, preserving existing
item increments, equipment reservations, no-negative quantities, and actor
carrying-mass enforcement. Append-only possession provenance records only
state/ownership/terms and does not store quantities.

The focused HTTP test `tests/test_player_possessions_public.py` proves local
public discovery (private cache omitted), store/retrieve conservation, stable
idempotent replay, local gift, server-authored paid locker rental, persisted
lease/provenance, hidden-reference denial, rejection of missing/extra action
fields at schema admission, rollback of the denied request, and database reopen.
It reopens the public API boundary rather than calling the provider directly.

Completed player housing now provisions one deterministic child location and
one private home storage record through the same construction transaction. The
storage ID is the child location ID, so storing and retrieving goods continues
to use canonical `inventories` rows. Destruction marks that storage inactive;
it does not delete either the location or its retained inventory. Construction,
access, evacuation and persistence coverage is in `tests/test_player_housing.py`
and `tests/test_constructed_interior_access.py`.

Known boundaries: storage outside completed player housing remains trusted
setup and is one location-backed inventory per location rather than an invented
owner kind; generic bulk and
vehicle/carrier capacity are not modeled; reported/canonical stolen property
needs a later acquisition or justice integration; shared-property scope and any
NPC loan acceptance are not negotiated consent/refusal workflows, so
lend/borrow/return are deliberately not admitted. Therefore checklist rows
44--47 remain
PARTIAL.
