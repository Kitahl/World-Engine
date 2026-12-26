"""Disposable scene survey. Invoke with the repo's Python in the repository root."""
import json, os, sys, subprocess, tempfile, hashlib, zipfile
from pathlib import Path
ROOT=Path.cwd()
OUT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
if len(sys.argv)==1:
    from scripts.checklist_runner import isolated_environment
    src=ROOT/'../../deliverables/Atlas57/package/World_Engine_5_7_Source.zip'
    with zipfile.ZipFile(src) as arc:
        for f in ('standalone_spatial.py','standalone_player.py','standalone_glyphs.py','standalone_map.py','world_engine/engine.py','world_engine/construction.py'):
            assert arc.read('World Engine 5.7 Source/'+f)==Path(f).read_bytes(),f
    for mode in ('forest','house'):
        with tempfile.TemporaryDirectory(prefix='visual-observation-') as base:
            env=isolated_environment(Path(base))
            m=(ROOT/'../../artifacts/we_mcp_1217').resolve()
            env.update(PYTHONPATH=os.pathsep.join(map(str,[ROOT,ROOT/'tests',m,m/'win32',m/'win32/lib',m/'pywin32_system32'])),TEMP=base,TMP=base,PYTHONUTF8='1')
            subprocess.run([sys.executable,'-B','-u',str(Path(__file__).resolve()),mode,base],check=True,env=env,timeout=350)
    sys.exit()
assert Path(os.environ['WORLD_ENGINE_PLAYER_HOME']).resolve().is_relative_to(Path(sys.argv[2]).resolve())
from standalone_player import PlayerSession
from standalone_glyphs import render
p=PlayerSession()
eng=p.start().engine
from world_engine.agency import AgencyKernel
from test_spatial_setup_recovery import _setup
from test_c3_housing_journey import _offer,_choose,HOUSING,TRADE
mode=sys.argv[1]
def snap(key):
    s=p.get_state()
    cid,aid,loc=s['campaign_id'],s['actor_id'],s['location_id']
    g=p.map_geometry(s)
    with eng._db() as db:
        a=AgencyKernel(eng).public_snapshot_db(db,cid,'character',aid)
        scene=eng._player_scene_projection_db(db,cid,loc,[a])
        row=db.execute('SELECT map_id,settlement_json FROM spatial_local_maps WHERE campaign_id=? AND location_id=? ORDER BY map_id LIMIT 1',(cid,loc)).fetchone()
        original=json.loads(row[1])
    local=g['local']
    lots=original['lots']
    assert len(lots)==len(local['lots'])
    def resolve(b, rows):
        if b.get('local_map_id')!=row[0] or b.get('lot_id') is None:return None
        matches=[l for l in rows if l.get('id')==b['lot_id']]
        return matches[0] if len(matches)==1 else None
    visible={x['id'] for x in s['map_services']}
    anchors=[]
    for b in scene['buildings']:
        lot=resolve(b,lots)
        if not lot or b['id'] not in visible:continue
        assert resolve(b,lots[::-1])==lot and not resolve(b,lots+[lot]) and not resolve({**b,'local_map_id':'wrong-map'},lots)
        anchors.append(dict(kind=b['kind'],lot=lot['id'],name=b['name'],index=lots.index(lot)))
    summary=dict(place=s['location'],time=s['world_time'],lots=len(lots),services=[t['kind'] for t in s['map_services']],anchors=anchors,roads=len(local['streets']),water=len(local.get('water',[])),mapfields=list(local.keys()))
    print(key,json.dumps(summary),flush=True)
    study={**summary,'geometry':local,'ids':[l['id'] for l in lots],'serviceNames':[t['name'] for t in s['map_services']], 'weather':(s.get('weather') or {}).get('condition')}
    study['baseline']=render(dict(s,_geometry=g,_layer='local'),132,36,0)[0]
    (OUT/(key+'.json')).write_text(json.dumps(study),encoding='utf8')
    return study
if mode=='forest':
    p.new_game('Map journey','','Rin',setup=_setup('forest'),origin={'circumstance':'poor'})
    snap('forest')
else:
    p.new_game("Builder's Crossing","",'Rin',setup={'seed':'housing-promotion-seed','namespace':'homes','config':dict(location_count=3,faction_count=2,npcs_per_faction=2,resource_count=6,quest_count=1)})
    before=snap('before')
    def use(cap,**terms):
        s=p.get_state()
        r=_choose(p,s,_offer(s,cap,**terms))
        assert r['status']=='completed'
        print(terms['action'],r['minutes'],flush=True)
        return r['result']
    quote=use(HOUSING,action='quote')
    timber=next(x['key'] for x in quote['requirements'] if x['kind']=='inventory')
    for i in range(4):use(TRADE,action='buy',item_id=timber,qty=1)
    q=use(HOUSING,action='quote')
    use(HOUSING,action='start',right_id='homes__housing_right_01')
    for i in range(4): use(HOUSING,action='work',property_id=q['property_id'])
    after=snap('after')
    slot=p.get_state()['save_slot_id']
    p=PlayerSession()
    eng=p.start().engine
    p.resume(slot)
    reopened=snap('reopened')
    print('same anchors on resume',reopened['anchors']==after['anchors'],'same polygons',reopened['geometry']==after['geometry'])
    def shapes(data): return {json.dumps(x) for x in data['geometry']['lots']}
    print('added',len(shapes(after)-shapes(before)),'removed',len(shapes(before)-shapes(after)))
