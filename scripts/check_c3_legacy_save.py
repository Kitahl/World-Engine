"""Create a disposable schema-26 game with the pinned prior engine, then reopen twice."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile

from checklist_runner import ROOT, isolated_environment

PRIOR = "542963cb10494e1694af03861b35594365df84a4"
CREATE = """
from world_engine import WorldEngine
import json
from pathlib import Path
e = WorldEngine(Path('legacy.sqlite3').resolve())
assert e.SCHEMA_VERSION == 26
e.ensure_campaign('c', 'Hill town', '1492-01-01T00:00:00+00:00')
batch = e.stage_generated_world('c', 'generated', 'starter-workshop-receipt',
    dict(location_count=3, faction_count=2, npcs_per_faction=2, resource_count=6, quest_count=1),
    namespace='workshop', profile={'player_name': 'Rin'})
aid = batch['generation']['payload']['characters'][0]['id']
assert e.author_validate('c','generated')['valid']
assert e.author_dry_run('c','generated',days=1)['passed']
assert e.author_promote('c','generated')['status']=='promoted'
e.ensure_save_slot_for_campaign('c',active_character_id=aid,activate=True)
slot = e.get_active_save_slot()
actor = e.get_character('c',aid)
Path('before.json').write_text(json.dumps([slot['slot_id'],aid,actor['name'],actor['location'],
    slot['revision'],slot['world_time']]),encoding='utf8')
"""
REOPEN = """
import json, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import app, standalone_player
from world_engine import WorldEngine
from standalone_player import PlayerSession
db=Path('legacy.sqlite3').resolve()
before=json.loads(Path('before.json').read_text(encoding='utf8'))
standalone_player._open_engine=lambda root: app
for i in range(2):
    app.engine=WorldEngine(db)
    player=PlayerSession()
    view=player.resume(before[0])
    assert [view[k] for k in ('save_slot_id','actor_id','player_name','location_id','expected_revision','world_time')] == before
    assert view['options'] and view['exits']
    assert not any(o['parameters'].get('action') in ('place_commission','prepare_soil') for o in view['options'])
    with app.engine._db() as conn:
        assert conn.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert conn.execute('PRAGMA user_version').fetchone()[0]==WorldEngine.SCHEMA_VERSION
    if i==0:
        initial=view
    else:
        assert all(view[k]==initial[k] for k in ('inventory','balances','options','exits'))
print(json.dumps(dict(prior=26,current=WorldEngine.SCHEMA_VERSION,opens=2,choices=len(view['options']),exits=len(view['exits']))))
"""


def main():
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder).resolve()
        archive = base / "prior.zip"
        subprocess.run(["git", "archive", "--format=zip", "-o", str(archive), PRIOR, "world_engine"],
                       cwd=ROOT, check=True)
        old = base / "old"
        with ZipFile(archive) as tree:
            for name in tree.namelist():
                if name.endswith(".py") and (old / name).resolve().is_relative_to(old):
                    tree.extract(name, old)
        env = isolated_environment(base)
        for code, root in ((CREATE, old), (REOPEN, ROOT)):
            subprocess.run([sys.executable, "-I", "-B", "-c",
                            "import sys;sys.path.insert(0,sys.argv[1])\n" + code, str(root)],
                           cwd=base, env=env, check=True, timeout=300)
        print(json.dumps({"source": PRIOR, "result": "passed"}))


if __name__ == "__main__":
    main()
