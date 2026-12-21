"""Compare consecutive public observations. Never change world state."""
import json


def record_local(db, state, samples):
    key = tuple(state[k] for k in ("save_slot_id", "campaign_id", "actor_id", "location_id"))
    if not all(key):
        return []
    revision = state["expected_revision"]
    prior = db.execute("""SELECT revision, samples, changes FROM local_observation
        WHERE slot=? AND campaign=? AND actor=? AND place=?""", key).fetchone()
    encoded = json.dumps(samples, sort_keys=True, allow_nan=False)
    changes = []
    if prior and prior[0] == revision and prior[1] == encoded:
        return json.loads(prior[2])
    if prior and prior[0] < revision:
        old = json.loads(prior[1])
        for identity, (name, value) in samples.items():
            if identity not in old or old[identity][0] != name:
                continue
            previous = old[identity][1]
            if value == previous:
                continue
            if identity == "weather":
                changes.append(f"Weather changed from {previous} to {value}.")
            elif abs(value - previous) >= 1e-6:
                changes.append(f"{name} · {previous:g} → {value:g}")
            if len(changes) == 6:
                break
    db.execute("""INSERT OR REPLACE INTO local_observation VALUES(?,?,?,?,?,?,?)""",
               (*key, revision, encoded, json.dumps(changes)))
    return changes
