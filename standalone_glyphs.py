"""Deterministic ASCII art for the standalone player's published scene."""

from collections import Counter
from copy import deepcopy
from hashlib import blake2s
from unicodedata import normalize


CREAM = "#F5E6C9"
STONE = "#B8AFD6"
VIOLET = "#706989"
EDGE = "#39344F"
DIM = "#887F9C"
PATH = "#A47039"
GOLD = "#FBD36F"
AMBER = "#DEA054"
SHADOW = "#66442F"
LIGHT = "#FFF09B"
ROSE = "#EE629E"
ROOF_SHADE = "#9D486F"
MINT = "#87BCA6"
TEAL = "#32736B"
PINE = "#204A4D"
CANOPY = "#6E986A"
SCARLET = "#BC495D"
RUST = "#BD6641"
WATER = "#259DAC"
DEEP = "#184A69"
GLINT = "#6BE4D8"
CYAN = "#40FFF4"
RAIN = "#346983"


def _ascii(value):
    if not isinstance(value, str):
        return ""
    value = value.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"',
                                          "–": "-", "—": "-", "·": "/", "…": "..."}))
    value = normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return " ".join("".join(c for c in value if c.isprintable() or c.isspace()).split())


def _excerpt(value, width):
    if len(value) <= width:
        return value
    return value[:max(0, width - 3)].rstrip() + "." * min(3, width)


def _seed(*parts):
    return int.from_bytes(blake2s("\x1f".join(parts).encode("utf-8"), digest_size=4).digest(), "little")


def _grain(x, y, seed):
    value = ((x + 853) * 92837111 ^ (y + 619) * 689287499 ^ seed) & 0xFFFFFFFF
    return (value ^ (value >> 15)) * 23333 & 0xFFFF


class _Scene:
    def __init__(self, cols, rows):
        self.cols = cols
        self.rows = rows
        self.cells = [[None] * cols for _ in range(rows)]
        self.targets = []

    def put(self, x, y, text, color, *, clear=False):
        if 0 <= y < self.rows:
            row = self.cells[y]
            for offset, char in enumerate(text):
                pos = x + offset
                if 0 <= pos < self.cols and (clear or char != " "):
                    row[pos] = (char, color) if char != " " else None

    def center(self, x, y, text, color, *, quiet=False):
        left = x - len(text) // 2
        if quiet:
            self.put(left - 1, y, " " * (len(text) + 2), color, clear=True)
        self.put(left, y, text, color)

    def sprite(self, x, y, lines):
        for row, (color, text) in enumerate(lines):
            self.put(x, y + row, text, color, clear=True)

    def target(self, x, y, wide, high, label, indices):
        left, top = max(0, x), max(0, y)
        right, bottom = min(self.cols, x + wide), min(self.rows, y + high)
        if left < right and top < bottom:
            self.targets.append((left, top, right - left, bottom - top, label, tuple(indices)))

    def finish(self):
        runs = []
        for y, row in enumerate(self.cells):
            x = 0
            while x < self.cols:
                if row[x] is None:
                    x += 1
                    continue
                start = x
                first, color = row[x]
                chars = [first]
                x += 1
                while x < self.cols:
                    if row[x] is not None and row[x][1] == color:
                        chars.append(row[x][0])
                        x += 1
                    elif row[x] is None and x + 1 < self.cols and row[x + 1] is not None and row[x + 1][1] == color:
                        chars.append(" ")
                        x += 1
                    else:
                        break
                runs.append((start, y, "".join(chars), color))
        return runs, self.targets


def _lamp(scene, x, y, frame):
    scene.sprite(x, y, [(AMBER, "+--."),
                         (GOLD, r"|\ *"),
                         (AMBER, "| [ ]"),
                         (SHADOW, "|"),
                         (AMBER, "_|_")])
    scene.put(x + 3, y + 2, "+", LIGHT if frame % 13 < 10 else GOLD)


def _cottage(scene, x, y, variant=0):
    courses = [(ROOF_SHADE, "       _      "),
               (ROSE, "   ___/ \\___  "),
               (ROSE, "  /~~/|~|\\~~\\ "),
               (ROSE, " /~~/_|_|_\\~~\\"),
               (ROOF_SHADE, "/_____________\\"),
               (CREAM, "| .---. .---. |"),
               (STONE, "| |:::| |:::| |"),
               (CREAM, "| '---' .-+-. |"),
               (STONE, "+-------'   '-+")]
    scene.sprite(x, y, courses)
    scene.put(x + 3, y + 6, "#:#", LIGHT if variant != 2 else DIM)
    scene.put(x + 9, y + 6, "#:#", GOLD if variant != 1 else AMBER)
    scene.put(x + 10, y + 7, "+", AMBER)


def _inn(scene, x, y):
    scene.sprite(x, y, [(ROOF_SHADE, "                      _[]_"),
                        (ROSE, "    __________/\\_____|  |__"),
                        (ROSE, "   /~;~;~;~;/|  |\\~;~;~;~;~\\"),
                        (ROSE, "  /~;~;~;~~/ | /| \\~~;~;~;~~\\"),
                        (ROOF_SHADE, " /________/___/_|__\\_________\\"),
                        (CREAM, "+-----------------------------+"),
                        (STONE, "| .--. | .--.  | .--.  | .--. |"),
                        (GOLD, "| :##: | :##:  | :##:  | :##: |"),
                        (CREAM, "+------'-------'-------'------+"),
                        (STONE, "| .---. |   .-----\\.   | .---. |"),
                        (GOLD, "| |#:#| |   |  +  ||   | |#:#| |"),
                        (CREAM, "| '---' |   |     ||   | '---' |"),
                        (STONE, "+-------'---'     '----'-------+")])
    scene.put(x + 14, y + 8, "o", LIGHT)
    scene.put(x + 15, y + 10, "+", LIGHT)


def _stall(scene, x, y, *, warm=True, compact=False):
    fabric = GOLD if warm else ROSE
    seam = AMBER if warm else ROOF_SHADE
    if compact:
        scene.sprite(x, y, [(seam, " .--------."),
                            (fabric, "/|/|/|/|/|/\\"),
                            (fabric, "|uuuuuuuuuu|"),
                            (AMBER, "|oo  $  ^^^|"),
                            (AMBER, "|==========|"),
                            (SHADOW, "|          |")])
        scene.put(x + 5, y + 3, "$", LIGHT)
        return
    scene.sprite(x, y, [(seam, "   .--------. "),
                        (fabric, "  /|/|/|/|/|\\ "),
                        (fabric, " /___________\\"),
                        (fabric, " |uuuuuuuuuuu|"),
                        (AMBER, " |   .   .   |"),
                        (AMBER, " |___|___|___|"),
                        (SHADOW, " |===========|"),
                        (AMBER, "_|           |_")])
    scene.put(x + 2, y + 4, "oO    ^^^", LIGHT if warm else MINT)
    scene.put(x + 6, y + 5, "$", CREAM)


def _tree(scene, x, y, color, shade, trunk, variant):
    sprites = [("    ^*^  ", "  *^^*^^* ", " ^^*^*^^*^", "^*^^*^*^*^", " *^   ^^* "),
               ("   *^^*   ", "  ^^**^*  ", " *^^^**^^ ", "*^*^*^^^*^", "  ^^  ^^  "),
               ("      ^* ", "   *^^*^^", "  ^*^^*^*", " ^^^*^*^ ", " *^  *^^ ")]
    crown = sprites[variant % len(sprites)]
    scene.sprite(x, y, [(color if row in (1, 2) else shade, text) for row, text in enumerate(crown)]
                 + [(trunk, r"  \|\|/ "), (trunk, "    || "), (trunk, r"   /||\ ")])
    for row, text in enumerate(crown):
        for offset, char in enumerate(text):
            if char == "*" and (row + offset + variant) % 4 == 0:
                scene.put(x + offset, y + row, "*", color)


def _boat(scene, x, y):
    scene.sprite(x, y, [(AMBER, "     |"),
                        (GOLD, r"    /|\."),
                        (CREAM, r"   / | \\"),
                        (GOLD, r"  /__|___\ "),
                        (AMBER, r"\==========/"),
                        (PATH, r" \________/")])


def _dog(scene, x, y, color=CREAM):
    scene.sprite(x, y, [(color, "     /\\"),
                        (color, r"\____/ o>"),
                        (color, r" |  |")])


def _player(scene, x, y, label, indices):
    scene.sprite(x - 3, y - 1, [(TEAL, "+-   -+"),
                                  (CYAN, "|  @  |"),
                                  (TEAL, "+-   -+")])
    name = _excerpt(_ascii(label), min(32, max(8, scene.cols // 3)))
    if name:
        scene.center(x, y + 2, name, CREAM, quiet=True)
    width = max(7, len(name) + 2)
    scene.target(x - width // 2, y - 1, width, 4, label, indices)


def _weather(state):
    weather = state.get("weather")
    if isinstance(weather, dict):
        return _ascii(weather.get("condition")).replace("_", " ")
    return ""


def _rain(scene, weather, seed, frame):
    weather = weather.lower()
    if (not any(word in weather for word in ("rain", "drizzle", "shower", "thunderstorm"))
            or any(word in weather for word in ("snow", "sand", "dust"))):
        return
    for y in range(2, scene.rows - 2):
        for x in range(2, scene.cols - 2):
            value = _grain(x, y, seed)
            if value % 127 in (0, 1, 2) and (value // 127 + frame) % 11 < 8:
                if not any(scene.cells[y][n] for n in (x - 1, x, x + 1)):
                    scene.put(x, y, "/", RAIN)


def _trim(scene):
    cols, rows = scene.cols, scene.rows
    for y in (0, rows - 1):
        scene.put(0, y, "+-" + "-" * (cols - 4) + "-+", EDGE)
        if cols >= 13:
            scene.center(cols // 2, y, "<-=-<+>-=->", VIOLET)
            scene.put(1, y, "==.", DIM)
            scene.put(cols - 4, y, ".==", DIM)
    for x in (0, cols - 1):
        for y in range(1, rows - 1):
            scene.put(x, y, "|" if y % 7 else ":", EDGE)


def _options(state):
    by_exit, by_person, by_service, by_building, by_creature = {}, {}, {}, {}, {}
    for index, option in enumerate(state.get("options") or ()):
        params = option.get("parameters", {})
        if option.get("capability") == "actor.move" and params.get("destination"):
            by_exit.setdefault(params["destination"], []).append(index)
        for key, entries in (("npc_id", by_person), ("service_id", by_service), ("market_id", by_service),
                             ("building_id", by_building), ("creature_id", by_creature)):
            if isinstance(params.get(key), str) and params[key]:
                entries.setdefault(params[key], []).append(index)
    return by_exit, by_person, by_service, by_building, by_creature


def _rows(raw):
    return tuple(row if isinstance(row, dict) else {"name": row} for row in raw or ()
                 if isinstance(row, (dict, str)))


def _identity(row):
    return str(row.get("id") or row.get("destination_id") or row.get("name") or row.get("destination_name") or "")


def _order(rows):
    return sorted(rows, key=_identity)


def _named(rows, key):
    identities = Counter(str(row[key]).casefold() for row in rows if row.get(key))
    displayed = Counter()
    for row in rows:
        name = row.get(key)
        if not name:
            continue
        identity = name.casefold()
        displayed[identity] += 1
        yield row, f"{name} ({displayed[identity]})" if identities[identity] > 1 else name


def _line(scene, start, end, salt=0):
    """Dotted schematic connections in screen space."""
    x1, y1 = start
    x2, y2 = end
    count = max(abs(x1 - x2), abs(y1 - y2), 1)
    for step in range(count + 1):
        x = x1 + (x2 - x1) * step // count
        y = y1 + (y2 - y1) * step // count
        if (step + salt) % 3:
            scene.put(x, y, "." if (step + salt) % 5 else ":", PATH)


def _ambient(scene, seed):
    """Engrave the margins of the diagram without claiming terrain."""
    cols, rows = scene.cols, scene.rows
    for y in range(2, rows - 2):
        for x in range(2, cols - 2):
            grain = _grain(x, y, seed)
            outer = min(x, cols - 1 - x, 2 * y, 2 * (rows - 1 - y))
            if outer <= 8 and grain % 31 < 4:
                scene.put(x, y, "." if grain % 7 else ":", EDGE)
    if cols >= 34 and rows >= 15:
        for x, y, horizontal, vertical in ((3, 3, 1, 1), (cols - 4, 3, -1, 1),
                                           (3, rows - 4, 1, -1), (cols - 4, rows - 4, -1, -1)):
            scene.put(x, y, "+", STONE)
            for i in range(1, 6):
                scene.put(x + i * horizontal, y, "-" if i < 5 else ".", VIOLET)
            for i in range(1, 4):
                scene.put(x, y + i * vertical, ":" if i < 3 else ".", VIOLET)
    if cols >= 72 and rows >= 22:
        for edge, direction in ((6, 1), (cols - 7, -1)):
            for line in (4, rows - 5):
                for step in range(1, 19):
                    x = edge + step * direction
                    scene.put(x, line, "=" if step < 12 else "-", EDGE)
                    if step in (1, 3, 6, 11, 17):
                        scene.put(x, line, "+" if step % 2 else ":", VIOLET)


def _hub(scene, x, y):
    """Engrave the hub around the player marker."""
    if scene.cols >= 54 and scene.rows >= 20:
        crest = [
            (EDGE, "        . . .--===--. . .        "),
            (VIOLET, "       .---'         '---.       "),
            (VIOLET, "    .-'                   '-.    "),
            (VIOLET, "   .'                       '.   "),
            (EDGE, "  /                           \\  "),
            (VIOLET, " <                             > "),
            (EDGE, "  \\                           /  "),
            (VIOLET, "   '.                       .'   "),
            (VIOLET, "    '-.                   .-'    "),
            (VIOLET, "       '---.         .---'       "),
            (EDGE, "        ' ' '--===--' ' '        "),
        ]
        for dy, (color, text) in enumerate(crest, -5):
            scene.center(x, y + dy, text, color)
        for dx, dy in ((0, -5), (-15, 0), (15, 0), (0, 5)):
            scene.put(x + dx, y + dy, "+", AMBER)
    for dy, text in enumerate((" .     . ", ".       .", ".       .", ".       .", " .     . "), -2):
        scene.center(x, y + dy, text, AMBER)
    scene.center(x, y - 3, ".:==<>==:.", VIOLET)
    scene.center(x, y + 3, "':==<>==:'", VIOLET)


def _exit_targets(scene, exits, offers, x, y):
    cols, rows = scene.cols, scene.rows
    exits = tuple(_named(exits, "destination_name"))
    if not exits:
        return
    lane = min(max(10, cols // 4), 35)
    left, right = 3, cols - lane - 3
    count = (len(exits) + 1) // 2
    lower, upper = 4, rows - 5
    small = rows < 12 or cols < 44
    pitch = max(1, min(6, (upper - lower) // max(1, count - 1)))
    center = rows // 2
    start = max(lower, center - (count - 1) * pitch // 2)
    for i in range(len(exits)):
        on_left = not i % 2
        stop_x = left if on_left else right
        stop_y = (start + (i // 2) * pitch) if not small else min(rows - 2, 2 + i // 2)
        _line(scene, (stop_x + lane if on_left else stop_x - 1, stop_y),
              (x - 5 if on_left else x + 5, y), i // 2)

    for i, (row, name) in enumerate(exits):
        on_left = not i % 2
        stop_x = left if on_left else right
        stop_y = (start + (i // 2) * pitch) if not small else min(rows - 2, 2 + i // 2)
        choices = offers.get(row.get("destination_id"), ())
        label = _excerpt(_ascii(name) or "Exit", lane - 5)
        if pitch >= 3 and not small:
            scene.put(stop_x, stop_y - 1, "/-" + "-" * len(label) + "-\\", EDGE)
            scene.put(stop_x, stop_y + 1, "\\-" + "-" * len(label) + "-/", EDGE)
        scene.put(stop_x - 1, stop_y, " " * (lane + 2), EDGE, clear=True)
        scene.put(stop_x, stop_y, ("> " if choices else ": ") + label + " ]",
                  AMBER if choices else DIM, clear=True)
        scene.put(stop_x + 2, stop_y, label, CREAM if choices else DIM)
        scene.target(stop_x, stop_y - (pitch >= 3 and not small), len(label) + 4,
                     3 if pitch >= 3 and not small else 1, name, choices)


def _display_entities(scene, state, lookup, middle):
    _, people, services, buildings, creatures = lookup
    visible = []
    service_key = "map_services" if "map_services" in state else "services"
    for key, kind, associations in (("people", "person", people), ("wild_creatures", "wildlife", creatures),
                                    (service_key, "service", services), ("map_buildings", "building", buildings)):
        for row, label in _named(_order(_rows(state.get(key))), "name"):
            choices = associations.get(row.get("id"), ())
            visible.append((kind, row, label, choices))
    if not visible:
        return

    cols, rows = scene.cols, scene.rows
    x, y = middle
    # Keep the local labels between the exit rails.
    left = min(max(10, cols // 4), 35) + 5
    right = cols - left
    width = right - left
    if width < 12 or rows < 11:
        return
    lanes = 4 if width >= 62 else 3 if width >= 39 else 2
    slot = width // lanes
    pitch = 1 if len(visible) > lanes * 8 else 2
    positions = [(left + index * slot, row)
                 for row in (list(range(y - 6, 2, -pitch)) + list(range(y + 6, rows - 2, pitch)))
                 for index in range(lanes)]
    # Interleave the two sides of the hub so a sparse scene still feels balanced.
    positions.sort(key=lambda pos: (abs(pos[1] - y), pos[1] > y, pos[0]))
    big = len(visible) <= min(8, width // 16 * 2) and width >= 32 and rows >= 31
    if big:
        lanes = max(2, (len(visible)+1)//2)
        slot = width // lanes
        positions = [(left + index * slot, row)
                     for row in (y - 6, rows - 3) for index in range(lanes)]
    for (kind, row, label, choices), (px, py) in zip(visible, positions):
        short = label.removeprefix(str(state.get("location") or "") + " ") if kind == "service" else label
        shown = _excerpt(_ascii(short) or kind.title(), slot - 3)
        height = 4 if big else 1
        glyph, tint = {"person": ("o", MINT), "wildlife": ("d", MINT),
                       "service": ("$", GOLD), "building": ("^", ROSE)}[kind]
        if kind == "person" and _ascii(label):
            glyph = _ascii(label)[0].lower()
        if big:
            cx = px + slot // 2
            if kind == "person":
                scene.sprite(cx - 2, py - 3, [(TEAL, ".-o-."), (MINT, r" /|\ "), (TEAL, r" / \ ")])
                scene.put(cx, py - 3, "o", CREAM)
            elif kind == "wildlife":
                species = _ascii(row.get("species")).lower()
                if species in {"dog", "stray dog"}:
                    _dog(scene, cx - 4, py - 3)
                else:
                    scene.center(cx, py - 2, "< " + (_ascii(row.get("species"))[:9] or "*") + " >", MINT)
            elif row.get("kind") in {"trade", "shop", "market", "food_market", "store", "merchant", "stall"}:
                height = 9
                _stall(scene, cx - 7, py - 8)
            elif kind in {"service","building"}:
                height = 10
                _cottage(scene, cx - 7, py - 9, _seed(label) % 3)
            else:
                scene.sprite(cx - 4, py - 3, [(VIOLET, ".-------."),
                                                     (tint, "  < " + glyph + " >  "),
                                                     (VIOLET, "'-------'")])
        scene.put(px, py, " " * (slot - 1), EDGE, clear=True)
        scene.put(px, py, glyph + " ", tint)
        scene.put(px + 2, py, shown, CREAM)
        scene.target(px - 1, py - height + 1, slot, height, label, choices)


def _schematic(scene, state, player, lookup):
    cols, rows = scene.cols, scene.rows
    seed = _seed(str(state.get("location_id") or state.get("location") or ""))
    _ambient(scene, seed)
    cx, cy = cols // 2, rows // 2
    exits = () if state.get("creature") or state.get("watch_hold") == "Combat needs your attention." else (
        _order(_rows(state.get("exits"))))
    _exit_targets(scene, exits, lookup[0], cx, cy)
    _hub(scene, cx, cy)
    if state.get("watch_hold") == "Combat needs your attention.":
        scene.center(cx, cy + 5, "Combat choices at @", AMBER, quiet=True)
    elif not state.get("creature"):
        _display_entities(scene, state, lookup, (cx, cy))
    _player(scene, cx, cy, player, range(len(state.get("options") or ())))
    return seed


def _riverside(scene, state, player, frame, lookup):
    """Reference-only scene, composed from the same production glyph primitives."""
    cols, rows = scene.cols, scene.rows
    seed = 645729
    if cols < 64 or rows < 23:
        return _schematic(scene, state, player, lookup)

    def point(x, y):
        return round(x * cols / 112), round(y * rows / 38)

    def banks(y):
        left = cols * (0.19 + 0.06 * abs((y * 3 / rows) % 2 - 1))
        right = left + cols * (0.145 + 0.03 * abs((y * 5 / rows) % 2 - 1))
        return int(left), int(right)

    bridge_y = point(0, 20)[1]
    warm_x, warm_y = point(60, 19)
    for y in range(2, rows - 2):
        left, right = banks(y)
        for x in range(2, cols - 2):
            grain = _grain(x, y, seed)
            if x in (left, right):
                scene.put(x, y, "|_="[grain % 3], VIOLET)
            elif left < x < right:
                if y % 2 == 0 and (x + frame // 4 + y) % 11 < 8:
                    scene.put(x, y, "~", WATER if grain % 6 else GLINT)
                elif grain % 12 < 3:
                    scene.put(x, y, "~-."[grain % 3], DEEP if grain % 11 < 5 else WATER)
                elif (x + y * 3) % 13 in (0, 1, 2) and grain % 15 < 11:
                    scene.put(x, y, "~", GLINT if grain % 9 == 0 else WATER)
                elif y > bridge_y and abs(x - (left + 4)) <= 2 and grain % 7 < 2:
                    scene.put(x, y, "-."[(frame // 4 + y) % 2], PATH)
            else:
                horizon = min(abs(y - bridge_y), abs(y - (rows - 7)))
                if (grain % 37 < max(3, 9 - 2 * horizon)
                        or abs(y - warm_y) < 3 and abs(x - warm_x) < 10 and grain % 29 < 6):
                    scene.put(x, y, "." if grain % 5 else ":", PATH if horizon < 4 else SHADOW)
                elif grain % 97 == 0 and abs(y - bridge_y) > 2:
                    scene.put(x, y, r"\|/" if grain % 7 else "^^", TEAL)
        for x in (left - 2, right + 1):
            if _grain(x, y, seed) % 5 == 0 and abs(y - bridge_y) > 3:
                scene.put(x, y, "|^", MINT)
    for x, y, color, shade, trunk, variant in (
        (2, 3, MINT, PINE, TEAL, 1), (17, 2, SCARLET, RUST, SHADOW, 0),
        (43, 2, RUST, SCARLET, PATH, 1), (53, 3, SCARLET, SHADOW, PATH, 0),
        (70, 2, MINT, PINE, TEAL, 2), (103, 2, CANOPY, TEAL, SHADOW, 1),
        (2, 22, SCARLET, RUST, SHADOW, 2), (14, 26, RUST, SHADOW, PATH, 0),
        (45, 25, CANOPY, TEAL, SHADOW, 2), (79, 27, RUST, SCARLET, SHADOW, 0),
        (101, 27, MINT, PINE, TEAL, 1), (88, 30, SCARLET, SHADOW, PATH, 1),
    ):
        px, py = point(x, y)
        _tree(scene, px, py, color, shade, trunk, variant)

    if cols >= 87:
        _cottage(scene, *point(2, 11), 2)
        _cottage(scene, point(4, 28)[0], rows-10, 1)
        _cottage(scene, *point(44, 10), 0)
        if rows >= 40:
            _cottage(scene, point(66, 26)[0], rows - 10, 0)
    for y in (13, 30):
        px, py = point(27, y)
        if cols >= 80 or y == 13:
            _boat(scene, px, py - 5)
            bank = banks(py)[0] - 4
            scene.sprite(bank, py, [(AMBER, "+=====+"), (SHADOW, "|=|=|=|"), (AMBER, "| | | |")])
    left, right = banks(bridge_y)
    bridge_left, bridge_right = left - 3, right + 3
    span = bridge_right - bridge_left
    scene.sprite(bridge_left, bridge_y - 1, [(STONE, "+" + "=" * span + "+"),
                                                 (CREAM, "[" + "#:" * (span // 2) + "#" * (span % 2) + "]"),
                                                 (STONE, "+" + "=" * span + "+")])
    for py in range(bridge_y + 2, bridge_y + 5):
        inset = (py - bridge_y) // 2
        scene.put(bridge_left + inset, py, "|#\\", VIOLET)
        scene.put(bridge_right - inset, py, "/#|", VIOLET)
    _lamp(scene, bridge_left - 2, bridge_y - 6, frame)
    _lamp(scene, bridge_right - 3, bridge_y - 6, frame + 4)

    ix, iy = point(81, 5)
    if cols >= 100:
        ix = min(ix - 3, cols - 34)
        inn_width, inn_height = 31, 13
        _inn(scene, ix, iy)
    else:
        ix = min(ix, cols - 17)
        inn_width, inn_height = 15, 9
        _cottage(scene, ix, iy)
    scene.target(ix, iy, inn_width, inn_height, "Riverhaven Inn", lookup[2].get("inn", ()))

    compact = cols < 88
    px, py = point(67 if compact else 65, 16)
    if compact:
        py = max(py, iy + inn_height)
        stall_width, stall_height = 12, 6
    else:
        px = min(px, ix - 15)
        stall_width, stall_height = 15, 8
    _stall(scene, px, py, compact=compact)
    dog_y = py + stall_height
    _dog(scene, px + 2, dog_y)
    scene.put(px + 5, dog_y, "d", CREAM)
    scene.target(px + 2, dog_y, 9, 3, "Stray dog", ())
    scene.target(px, py, stall_width, stall_height, "Market stall", lookup[2].get("market", ()))

    for x, y, text in [(12, 22, "p"), (59, 14, "m"), (90, 25, "t"), (54, 31, "h")]:
        scene.put(*point(x, y), text, CREAM, clear=True)
    _lamp(scene, *point(89, 24), frame + 7)
    ex, ey = point(88, 34)
    scene.center(ex, ey, "} . . . . . . . ->", AMBER, quiet=True)
    scene.center(ex, ey + 1, "Market Road", CREAM, quiet=True)
    scene.target(ex - 9, ey, 20, 2, "Market Road", lookup[0].get("market-road", ()))
    player_x, player_y = point(57, 21)
    _player(scene, min(player_x, px - 6), player_y, player, range(len(state.get("options") or ())))
    return seed


def render(state, cols, rows, frame=0):
    """Return horizontal glyph runs and half-open hit rectangles in cell coordinates.

    Each target carries its display label and indices into the exact options
    supplied with this render. A target with no indices is inspection-only.
    The caller owns stale-state validation, keyboard focus and all commands.
    """
    if not state or cols < 8 or rows < 6:
        return [], []
    scene = _Scene(cols, rows)
    lookup = _options(state)
    player = state.get("player_name") or "Your character"
    if is_demo_state(state):
        seed = _riverside(scene, state, player, frame, lookup)
    else:
        seed = _schematic(scene, state, player, lookup)
    _rain(scene, _weather(state), seed, frame)
    _trim(scene)
    return scene.finish()


# A copy can pass through Tk's snapshot boundary. Serialized save data cannot
# activate the illustration.
class _ArtFixture(dict):
    pass


_DEMO = _ArtFixture({
    "location": "Riverhaven",
    "location_id": "display-riverhaven",
    "player_name": "Wayfarer",
    "world_time": "Dusk",
    "weather": {"condition": "Light rain"},
    "scene": "A stray dog takes shelter beneath the merchant's awning.",
    "exits": [{"destination_id": "market-road", "destination_name": "Market Road", "travel_hours": 1}],
    "people": [{"id": "merchant", "name": "Merchant"}],
    "services": [{"id": "inn", "name": "Riverhaven Inn", "kind": "lodging"},
                 {"id": "market", "name": "Market stall", "kind": "market"}],
    "wild_creatures": [{"name": "Stray dog", "species": "dog"}],
    "options": [
        {"label": "Walk to Market Road", "capability": "actor.move",
         "parameters": {"destination": "market-road", "pace": "walk"}},
        {"label": "Rent a bed at Riverhaven Inn", "capability": "player.interact",
         "parameters": {"action": "rent_lodging", "service_id": "inn"}},
        {"label": "Browse the market stall", "capability": "player.interact",
         "parameters": {"action": "browse", "service_id": "market"}},
    ],
})


def is_demo_state(state):
    """Identify an explicitly constructed display fixture."""
    return isinstance(state, _ArtFixture)


def demo_state():
    """Create a fresh, display-only Riverhaven art fixture."""
    return deepcopy(_DEMO)
