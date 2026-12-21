"""Read-only field guide. No session, save or campaign lookup."""
import re
from .codex_life import ENTRIES as LIFE
from .codex_world import ENTRIES as WORLD
from .codex_adventure import ENTRIES as ADVENTURE
from .codex_sections import SECTIONS, CAUTIONS

ARTICLES = {**LIFE, **WORLD, **ADVENTURE}
# Each overview points to the same numbered topics as the master plan.
SYSTEMS = {
    "Living world": ("Time changes local conditions. Compare what you see before and after a journey or a rest. A depleted hunting ground and an empty market can tell different stories.", (23, 84)),
    "Economy": ("Follow a good from its source to a workshop and then a market. Check who owns it, where it is stored and what a buyer will pay before you spend money.", (43, 51, 62, 72)),
    "Civilization": ("Look for a settlement, its rulers and its supplies. A title can grant specific decisions. Check which orders your office allows before committing people or goods.", (113, 124)),
    "Social life": ("Start with what someone knows. Ask a local question, then revisit the person after events change. Familiarity alone does not make a person a follower.", (8, 31, 102)),
    "Combat and crime": ("Look for witnesses, allies and an escape route. Surviving a fight and escaping its legal consequences are separate problems.", (93, 102)),
    "Exploration": ("Start with visible exits. Check the route, time and supplies before leaving. An illustration can suggest a landmark. Use the available destinations to travel.", (15, 72, 151)),
    "Setting rules": ("Different worlds offer different training, powers and ways to travel. Look for a local teacher, facility or vehicle and check its requirements.", (133, 151)),
    "Quests and continuity": ("Choose a save and character, then review your situation and current objectives. Return to the same save to see the consequences of earlier choices.", (1, 133, 142)),
}

def words(text):
    return re.findall(r"\w+", text.casefold())

def find(query):
    if query.strip().isdecimal():
        number = int(query.strip()) if len(query.strip()) <= 6 else 0
        return [number] if number in ARTICLES else []
    terms = words(query)
    hits = []
    for section, ids in SECTIONS.items():
        for key in ids:
            title, body, aliases = ARTICLES[key]
            primary = " ".join(words(title + " " + aliases))
            full = primary + " " + " ".join(words(section + " " + body))
            if all(term in full for term in terms):
                hits.append((sum(0 if t in primary.split() else 1 if t in primary else 2 for t in terms), key))
    return [key for _, key in sorted(hits)]

def note(key):
    return {"PARTIAL": "Limited scope. Check the options offered in this scene.",
            "MISSING": "Related ideas only. A direct action for this topic is unconfirmed."}.get(
                CAUTIONS.get(key), "Check Play → Actions for choices available here.")

