from pathlib import Path
import json
d=Path(__file__).resolve().parent
root=d.parents[1]
o=json.loads((d/'after.json').read_text())
o.pop('baseline')
a=json.loads(((d/'ART_DIRECTION.json') if (d/'ART_DIRECTION.json').exists() else (root/'work/World-Engine/docs/visual/ART_DIRECTION.json')).read_text(encoding='utf8'))
assert o['anchors'][0]['lot']==9
text=(d/'night.html').read_text(encoding='utf8').replace('__SCENE__',json.dumps(o).replace('<','\\u003c')).replace('__REF__',json.dumps(a['fallback']))
target=d if (d/'ART_DIRECTION.json').exists() else root/'deliverables'
(target/'World_Engine_Nightwater.html').write_text(text,encoding='utf8')
