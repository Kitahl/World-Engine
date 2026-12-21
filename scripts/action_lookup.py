"""Build the offline manual from the audited controller index. No campaign data."""
import argparse
import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
CONTROLLERS = {
    "watch": "Watch",
    "local_desktop": "Local play",
    "desktop_llm": "ChatGPT bridge",
    "http": "HTTP service",
    "autonomous_operator": "Autonomous operators",
}


def esc(value):
    return escape(str(value), quote=True)


def names(values):
    return ", ".join(map(str, values)) or "None listed"


def facts(pairs):
    return "<dl>" + "".join(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>" for k, v in pairs) + "</dl>"


def render(data):
    summary = data["summary"]
    parts = ["""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>World Engine · Field manual</title>
<style>
*{box-sizing:border-box}body{font:16px/1.5 system-ui,sans-serif;background:#f6f4ef;color:#192d31;margin:0}
main{max-width:1040px;margin:auto;padding:2rem 4vw 7rem}h1,h2{font-family:Georgia,serif;font-weight:normal}
h1{font-size:clamp(34px,6vw,56px);line-height:1.12;margin:.6rem 0}h2{font-size:30px;margin-bottom:.4em}
small,.tag,output{color:#486066;font-weight:600;font-size:14px}a{color:#155f62}
p{max-width:82ch}details{background:white;border:1px solid #d7ded8;border-radius:8px;margin:.45rem 0;padding:.75rem 1rem;overflow-wrap:anywhere}
summary{cursor:pointer;font-weight:650;color:#124c4c}summary:hover{text-decoration:underline}
dl{display:grid;grid-template-columns: minmax(9em,22%) 1fr;gap:.65em;font-size:.94rem}
dt{color:#475d5b;font-weight:600}dd{margin:0}code{font-size:.91em}form{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center;position:sticky;top:0;background:#f6f4ef;padding:1rem 0}
input,select,button{font:inherit;padding:.65rem;border:1px solid #687e79;border-radius:6px;background:white;color:#152d31;min-width:0}
input{flex:1 1 16rem}select{max-width:100%}button{cursor:pointer;color:white;background:#175454}
article{padding:.8rem 0;border-top:2px solid #c6d3c9}article h3{margin:0;overflow-wrap:anywhere}
article p{margin:.5rem 0}.tag{display:block;margin:.2em 0}output{width:100%}
@media(max-width:600px){dl{display:block}dd{margin-bottom:.8rem}form{position:static}select{width:100%}}
</style><main><small>WORLD ENGINE &nbsp; / &nbsp; LOCAL FIELD MANUAL</small>
<h1>Actions &amp; controllers</h1>"""]
    parts.append(f"<p>{esc(data['contract_version'])} · {len(data['families'])} families · "
                 f"{summary['operation_count']} operations · {summary['linked_checklist_rows']} related player rows</p>")
    parts.append("""<p>Use this reference to find a command and its inputs. The current scene determines whether you can use it.
A listed operation does not guarantee an eligible target, a successful result or independent NPC use.</p>
<p><a href="#lookup">Search actions</a> · <a href="../START_HERE.md">Play guide</a> ·
<a href="PLAYER_MANUAL.md">Player manual</a></p>
<h2>Watch the world offline</h2>
<p>Open a save. Resolve pending proposals, turn ChatGPT access off, then choose Watch.
Select 1, 6 or 24 game hours and press Start Watch. Time passes in the selected save and can affect your character.
Stop Watch lets the current hour finish. Review interruptions in Play. Turning access on again does not start a chat.</p>
<h2>Who can do what?</h2>""")
    parts.append("<p>In Play, select an action to preview its terms and press Take action to confirm it. "
                 "For a staged ChatGPT request, open Proposals and choose Approve action or Decline.</p>")
    for key, title in CONTROLLERS.items():
        controller = data["controllers"][key]
        parts.append(f"<details><summary>{title}</summary>" +
                     facts((name.title(), controller[name]) for name in ("read", "suggest", "stage", "approve", "execute", "model")) +
                     "</details>")
    parts.append("""<h2 id="lookup">Find an action</h2>
<p>Try <b>commission</b>, <b>vehicle</b> or <b>row 92</b>. Row numbers identify related families.
Open a command for its inputs. Use targets and terms shown in your current scene.</p>
<form id="filters"><input id="query" aria-label="Search actions" type="search" placeholder="Search actions or row number">
<select id="family" aria-label="Filter by family"><option value="">All families</option>""")
    for family in data["families"]:
        cap = esc(family["capability_id"])
        parts.append(f'<option value="{cap}">{cap}</option>')
    parts.append("""</select><button type="reset">Reset</button><output id="count" aria-live="polite"></output></form>
<noscript>Use your browser's Find command or expand a section below.</noscript>""")
    for family in data["families"]:
        cap = esc(family["capability_id"])
        rows = " ".join(f"row {r} " for r in family["checklist_rows"])
        parts.append(f'<article data-family="{cap}" data-rows="{rows}"><h3>{cap}</h3>'
                     f'<p>{esc(family["purpose"])}</p><span class="tag">Related rows · {esc(names(family["checklist_rows"]))}</span>')
        for op in family["operations"]:
            fields = op["inputs"]
            values = {}
            for literal in fields["literals"]:
                path = literal["path"]
                if path in op["dispatch"]:
                    values[path] = [op["dispatch"][path]]
                    continue
                candidates = values.setdefault(path, [])
                candidates.extend(value for value in literal["values"] if value not in candidates)
            label = op["label"] if op["label"] != "(whole capability)" else cap
            purpose = f'<p>{esc(op["purpose"])}</p>' if op["purpose"] != family["purpose"] else ""
            parts.append(f'<details class="op"><summary>{esc(label)}</summary>{purpose}' + facts([
                ("Action ID", op["action_id"]), ("Required", names(fields["required"])),
                ("Optional", names(fields["optional"])),
                ("Values across variants", " · ".join(f"{field} — {names(vals)}" for field, vals in values.items()) or "None listed"),
            ]) + "</details>")
        parts.append("</article>")
    parts.append("""</main><script>
const q=document.querySelector('#query'), family=document.querySelector('#family');
const groups=Array.from(document.querySelectorAll('article'), block=>({
 block, common:block.dataset.family+' '+block.querySelector('p').textContent.toLowerCase(),
 items:Array.from(block.querySelectorAll('.op'), op=>[op, op.textContent.toLowerCase()])
}));
function filter(){
 const phrase=q.value.trim().toLowerCase(), row=phrase.match(/^(?:row +)?([0-9]+)$/);
 let n=0;
 for(const {block,common,items} of groups){
   const eligible=(!family.value||family.value===block.dataset.family)&&
     (!row||block.dataset.rows.includes('row '+row[1]+' '));
   let hits=0;
   for(const [op,text] of items){
     op.hidden=!eligible||(!row&&!text.includes(phrase)&&!common.includes(phrase));
     if(!op.hidden) hits++;
   }
   block.hidden=!hits;
   n+=hits;
 }
 document.querySelector('#count').textContent=n?n+' matching operations':'No matches. Try a broader term or reset filters.';
}
document.querySelector('#filters').addEventListener('submit',event=>event.preventDefault());
document.querySelector('#filters').addEventListener('reset',()=>setTimeout(filter,0));
q.addEventListener('input',filter);family.addEventListener('change',filter);filter();
</script></html>""")
    return "\n".join(parts) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    page = render(json.loads((DOCS / "action_controller_index.json").read_text(encoding="utf8")))
    target = DOCS / "ACTION_LOOKUP.html"
    if args.write:
        target.write_text(page, encoding="utf8", newline="\n")
    elif not target.is_file() or target.read_text(encoding="utf8") != page:
        raise SystemExit("Outdated offline manual. Run scripts/action_lookup.py --write.")
    print("Offline action lookup matches the index.")

