"""Deterministic suggestion search over already-authorized public choices.

Results require player selection and approval. Ranking never authorizes an
action. Equal scores preserve input order, subject to the display limit.
Unknown words must match. Reject common explicit negatives instead of trying
to infer their scope. Never substitute quantities, infer IDs or execute.
"""

import re
import unicodedata

_WORD = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+", re.UNICODE)
_SKIP = frozenset("a an the to for with at from please".split())
_NEGATIVE = frozenset("no not never neither nor without avoid cannot dont wont cant shouldnt wouldnt".split())
_NEGATIVE_STEMS = frozenset(
    "don doesn didn won wouldn can couldn shouldn mustn isn aren wasn weren haven hasn hadn".split()
)

MOVEMENT_WORDS = ("move", "go", "travel", "walk", "head", "leave", "exit", "run", "cautious")

# Parse the command before matching the target. Never run a place name
# through the action thesaurus (Merchant Road and Vendor Road can coexist).
_TRAVEL_PREFIXES = {
    "go": ("make my way to", "make our way to", "head over to", "go over to",
           "head for", "set off for", "set out for", "leave for", "journey to",
           "proceed to", "get to", "travel towards", "travel toward", "head towards",
           "head toward", "go towards", "go toward"),
    "walk": ("go on foot to", "travel on foot to", "walk over to", "stroll to",
             "hike to", "walk toward", "walk towards"),
    "run": ("jog to", "sprint to", "dash to", "run over to", "run toward", "run towards"),
    "cautious": ("go cautiously to", "walk cautiously to", "move carefully to",
                 "move cautiously to", "approach cautiously", "cautiously approach",
                 "travel cautiously to", "carefully walk to", "cautiously walk to"),
}
_TRAVEL_COMMANDS = {tuple(phrase.split()): pace for pace, phrases in _TRAVEL_PREFIXES.items()
                    for phrase in phrases}
_TRAVEL_WIDTH = max(map(len, _TRAVEL_COMMANDS))

_GROUPS = {
    "transit": ("board bus", "take bus", "ride bus", "bus", "transit"),
    "observe": ("scout", "observe", "survey"),
    "mount": ("ride horse", "ride mount", "mount", "horseback"),
    "directions": ("ask directions", "get directions", "directions"),
    "talk": ("talk", "speak", "chat", "converse"),
    "buy": ("buy", "buying", "purchase"),
    "sell": ("sell", "selling"),
    "merchant": ("merchant", "vendor", "shopkeeper"),
    "work": ("take work", "accept work", "take job", "accept job", "work"),
    "negotiate": ("negotiate", "bargain"),
    "companion": ("companion", "follower"),
    "transfer": ("transfer", "give", "hand over", "gift"),
    "sneak": ("sneak", "slip past", "sneak past"),
    "close": ("close", "shut"),
    "supplies": ("supplies", "provisions"),
    "tool": ("tool", "tools"),
    "commission": ("commission", "commissioning", "place order"),
    "craft": ("craft", "crafting", "make", "manufacture"),
    "repair": ("repair", "mend", "fix"),
    "harvest": ("harvest", "reap"),
    "plant": ("plant", "sow"),
    "prepare_soil": ("prepare soil", "till soil"),
    "irrigate": ("irrigate", "water crops"),
    "dispatch": ("dispatch", "ship"),
    "collect": ("collect", "pick up"),
    "cancel": ("cancel", "call off"),
    "refuse": ("refuse", "decline", "turn down"),
    "recruit": ("recruit", "hire"),
    "dismiss": ("dismiss", "let go"),
    "study": ("study", "learn"),
    "build": ("build", "construct", "construction"),
    "search": ("search", "look for clues"),
    "inspect": ("inspect", "examine", "look at"),
    "illustration": ("illustration", "image", "picture", "artwork"),
    "withdraw": ("withdraw", "retreat", "flee"),
    "mission": ("mission", "quest"),
    "reputation": ("reputation", "standing"),
    "wildlife": ("wildlife", "wild animals"),
}
_ALIASES = {
    tuple(phrase.split()): root
    for root, phrases in _GROUPS.items()
    for phrase in phrases
}
_WIDTH = max(map(len, _ALIASES))


def _words(value):
    if not isinstance(value, str):
        return ()
    normalized = unicodedata.normalize("NFKC", value).casefold()
    return tuple(_WORD.findall(normalized))


def is_movement_request(words):
    """Keep business commands such as 'run the mill' out of travel."""
    return bool(words and words[0] in MOVEMENT_WORDS
                and not (words[0] == "run" and words[1:2] in (("a",), ("an",), ("the",))))


def _destination_words(words):
    tail = words[1:]
    if tail[:1] in (("to",), ("for",)):
        tail = tail[1:]
    return tail[:-1] if tail[-1:] == ("please",) else tail


def movement_name_rank(words, name):
    """Match only the displayed name, keeping partial matches in word order."""
    return public_name_rank(_destination_words(words), name)


def public_name_rank(target, name):
    """Compare public names without synonym or identifier substitution."""
    place = _words(name)
    if not target or not place:
        return 0
    if target == place:
        return 4
    if target[:1] == ("the",):
        target = target[1:]
    if place[:1] == ("the",):
        place = place[1:]
    if not target or not place:
        return 0
    if target == place:
        return 4
    if any(word[0].isdigit() for word in target):
        return 0
    width = len(target)
    return 2 if any(place[i:i + width] == target for i in range(len(place) - width + 1)) else 0


def market_name_rank(target, name):
    """A trailing market noun can be part of a name or describe the venue."""
    score = public_name_rank(target, name)
    if score or not target or target[-1] not in {"stall", "market", "shop", "bazaar"}:
        return score
    # Only a complete shorter name counts. Never drop a number or a qualifier.
    shorter = target[:-1]
    return 1 if public_name_rank(shorter, name) == 4 else 0


def _concepts(words):
    words = tuple(w for w in words if w not in _SKIP)
    result = []
    i = 0
    while i < len(words):
        for width in range(min(_WIDTH, len(words) - i), 0, -1):
            root = _ALIASES.get(words[i:i + width])
            if root is not None:
                result.append(root)
                i += width
                break
        else:
            result.append(words[i])
            i += 1
    return tuple(result)


_COUNTS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten")

_NAMED_COMMANDS = {
    "talk": ("npc.dialogue.context", "talk"),
    "speak": ("npc.dialogue.context", "talk"),
    "chat": ("npc.dialogue.context", "talk"),
    "converse": ("npc.dialogue.context", "talk"),
    "browse": ("economy.interact", "browse"),
    "equip": ("equipment.interact", "equip"),
    "wear": ("equipment.interact", "equip"),
    "wield": ("equipment.interact", "equip"),
    "unequip": ("equipment.interact", "unequip"),
    "remove": ("equipment.interact", "unequip"),
}


def named_target_request(words):
    if not words or words[0] not in _NAMED_COMMANDS:
        return None
    capability, action = _NAMED_COMMANDS[words[0]]
    target = words[1:]
    if target[:1] in (("to",), ("with",)) and action == "talk":
        target = target[1:]
    if target[-1:] == ("please",):
        target = target[:-1]
    return (capability, action, target) if target else None


def named_choice_capability(text):
    """Identify a named search with a scoped public discovery path."""
    words = request_words(text)
    if is_movement_request(words) and _destination_words(words):
        return "actor.move"
    named = named_target_request(words)
    return named[0] if named else None


def _named_offer_score(named, label, params):
    capability, action, target = named
    # The first component names the target. Terms after the separator cannot
    # supply missing words or a number in the name.
    offered = named_target_request(_words(label.split(" · ", 1)[0]))
    if not offered or offered[:2] != (capability, action):
        return 0
    if action != "talk" and params.get("action") != action:
        return 0
    if action == "talk" and "about" in target:
        # Prefer a person whose full name contains "about". Otherwise a
        # topic is a separate parameter and cannot match a general chat.
        if target != offered[2]:
            index = target.index("about")
            if not target[index + 1:] or target[index + 1:] != _words(params.get("topic")):
                return 0
            target = target[:index]
    matcher = market_name_rank if action == "browse" else public_name_rank
    return matcher(target, " ".join(offered[2]))


def request_words(text):
    """Reject explicit negatives before either ranking or fallback discovery."""
    words = _words(text)
    # _words splits both straight and curly apostrophes, as in "don't".
    if _NEGATIVE.intersection(words) or any(
        left in _NEGATIVE_STEMS and right == "t" for left, right in zip(words, words[1:])
    ):
        return ()
    for prefix in (("please",), ("can", "i"), ("could", "i"), ("could", "you"),
                   ("can", "you"), ("may", "i"), ("can", "we"), ("could", "we"),
                   ("may", "we"), ("let", "s"), ("i", "would", "like", "to"),
                   ("i", "want", "to"), ("i", "d", "like", "to"), ("please",)):
        if words[:len(prefix)] == prefix:
            words = words[len(prefix):]
    # Preserve duration constraints. "Sleep for two hours" is neither a
    # request for a rules rest nor permission to substitute a timed wait.
    if words in (("sleep",), ("go", "to", "sleep"), ("take", "a", "rest")):
        return ("rest",)
    if words in (("take", "a", "short", "rest"), ("take", "a", "long", "rest")):
        return words[2:]
    for width in range(min(_TRAVEL_WIDTH, len(words) - 1), 0, -1):
        verb = _TRAVEL_COMMANDS.get(words[:width])
        if verb is not None:
            return (verb, "to", *words[width:])
    if words[:2] == ("look", "at"):
        words = ("inspect", *words[2:])
    if words[:4] in (("have", "a", "chat", "with"), ("have", "a", "word", "with")):
        words = ("talk", "with", *words[4:])
    if words[:2] == ("take", "off"):
        words = ("unequip", *words[2:])
    if words[:4] == ("place", "an", "order", "for"):
        words = ("commission", *words[4:])
    elif words[:2] == ("place", "order"):
        words = ("commission", *words[2:])
    if words[:1] == ("commission",) and words[-4:] == ("and", "have", "them", "delivered"):
        words = (*words[:-4], "delivery")
    if (len(words) > 1 and words[0] in {"commission", "buy", "purchase", "sell", "give", "gift",
                                       "transfer", "harvest", "consume", "eat", "drink"}
            and words[1] in _COUNTS):
        words = (words[0], str(_COUNTS.index(words[1])), *words[2:])
    return words


def rank_choices(text: str, choices: list[dict], limit: int = 12) -> list[dict]:
    """Return original choice references, never synthesized parameters."""
    if type(limit) is not int or limit <= 0:
        raise ValueError("limit must be a positive integer")
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    text = text.strip()
    words = request_words(text)
    if not words:
        return []
    query = _concepts(words)
    # A generic movement request can match all quoted paces. Keep explicit
    # walking specific. Never treat costs, times or private IDs as place names.
    moving = is_movement_request(words)
    destination = _destination_words(words) if moving else ()
    named = named_target_request(words)
    required = set(query)
    numbers = [w for w in query if w[0].isdigit()]
    ranked = []

    for choice in choices:
        if not isinstance(choice, dict):
            continue
        label = choice.get("label")
        if not isinstance(label, str) or not label.strip():
            continue
        visible = _words(label)
        concepts = _concepts(visible)
        terms = set(concepts)

        # A price, duration or route number cannot stand in for a requested
        # inventory quantity. Whole display labels can still be selected.
        params = choice.get("parameters")
        if not isinstance(params, dict):
            params = {}
        exact_label = label.strip().casefold() == text.casefold()
        if (named and choice.get("capability") == named[0] and not exact_label):
            score = _named_offer_score(named, label, params)
            if score:
                ranked.append(((score, len(named[2])), choice))
            continue
        if choice.get("capability") == "actor.move" and not exact_label:
            parts = label.split(" · ")
            if len(parts) >= 3 and params.get("pace") and words[0] in MOVEMENT_WORDS:
                if not moving or (words[0] in {"walk", "run", "cautious"} and params["pace"] != words[0]):
                    continue
                if destination:
                    score = movement_name_rank(words, parts[1])
                    if score:
                        ranked.append(((score, len(destination)), choice))
                    continue
        if numbers and not exact_label:
            quantity = params.get("qty", params.get("quantity"))
            if (len(numbers) != 1 or type(quantity) not in (int, float)
                    or float(numbers[0]) != quantity or re.search(r"[-+−/]\s*\d|(?<!\d)\.\d", text)):
                continue
        if exact_label:
            score = (5, 0)
        elif words == visible:
            score = (4, 0)
        elif not required or not set(numbers) <= set(visible):
            continue
        elif query == concepts:
            score = (3, 0)
        elif required <= terms:
            score = (2, len(required))
        else:
            public = set()
            for value in (
                choice.get("capability"),
                params.get("action"),
                params.get("pace"),
            ):
                public.update(_concepts(_words(value)))
            if not required <= terms | public:
                continue
            score = (1, len(required & terms))
        ranked.append((score, choice))

    if named:
        named_offers = [pair for pair in ranked if pair[1].get("capability") == named[0]]
        if named_offers:
            ranked = named_offers
    if moving and destination:
        # A route preview also contains the word "travel". A matching
        # movement offer takes priority over previews or requests for directions.
        routes = [pair for pair in ranked if pair[1].get("capability") == "actor.move"]
        if routes:
            ranked = routes
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [choice for _, choice in ranked[:limit]]
