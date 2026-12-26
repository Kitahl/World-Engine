"""Offline comparison of two public observations. Never opens a player profile."""
import json
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parent
def read(name):return json.loads((ROOT/(name+'.json')).read_text(encoding='utf8'))
b,a,r,f=map(read,['before','after','reopened','forest'])
assert a['anchors']==r['anchors'] and a['geometry']==r['geometry'] and a['ids']==r['ids']
assert (datetime.fromisoformat(a['time'])-datetime.fromisoformat(b['time'])).total_seconds()==1000*60
assert not b['anchors'] and not f['anchors'] and len(a['anchors'])==1
assert len(b['services'])==len(f['services'])==3
def shapes(d):return dict(zip(d['ids'],d['geometry']['lots'],strict=True))
old,new=map(shapes,(b,a))
assert len(old)==9 and new.keys()-old.keys()=={a['anchors'][0]['lot']}
assert all(new[k]==v for k,v in old.items())
assert b['geometry']['streets']==a['geometry']['streets']
def bounds(d):
    pts=[p for name in ('lots','streets','water','walls') for path in d['geometry'].get(name,()) for p in path]
    result=[]
    for axis in zip(*pts):
        w=max(1,max(axis)-min(axis))*1.08
        result.append(((max(axis)+min(axis)-w)/2,w))
    return result
def positions(d,camera=None):
    # Same vertex projection and centre rule as standalone_glyphs._geometry_scene, 132 x 36.
    (ox,w),(oy,h)=camera or bounds(d)
    def cell(poly):
        xx=[round(2+(x-ox)/w*(132-29-3-2)) for x,y in poly]
        yy=[round(2+(y-oy)/h*(36-3-2)) for x,y in poly]
        return (sum(xx)//len(xx),sum(yy)//len(yy))
    return {k:cell(v) for k,v in shapes(d).items()}
p,q=positions(b),positions(a)
fixed=positions(b,bounds(a))
assert all(fixed[k]==q[k] for k in p)
metrics=dict(auto_moved=sum(p[k]!=q[k] for k in p),dx=max(abs(p[k][0]-q[k][0]) for k in p),dy=max(abs(p[k][1]-q[k][1]) for k in p),fixed_moved=sum(fixed[k]!=q[k] for k in p),before=p,after=q)
print(metrics)
(ROOT/'metrics.json').write_text(json.dumps(metrics,indent=2))
html=(ROOT/'template.html')
if html.exists():
    dest=ROOT.parents[1]/'deliverables'/'World_Engine_Lantern_Study.html'
    html=html.read_text(encoding='utf8').replace('__OBS__',json.dumps([b,a],separators=(',',':')).replace('<','\\u003c')).replace('__MOVED__',str(metrics['auto_moved']))
    dest.write_text(html,encoding='utf8')
    print(dest)
