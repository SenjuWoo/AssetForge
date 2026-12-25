"""Is a generated sound the kind of sound its prompt asked for?

CLAP's similarity to a long prompt is a poor judge on its own: two clicks pass as a breaking beam, a soft whinny
fails as itself. So the worker also scores every take against one fixed list of plain kinds of sound, and this module
decides from the order of that list. Pure functions over numbers: no model, no numpy, no files.

The list, the first three places, the floor and the two limits for a break come from one project's MOSS-SoundEffect
takes, judged with the same CLAP model; the least prompt match lies under the lowest correct take there (0.16). No
listening test stands behind them, so each one is a param of the recipe.
"""

from __future__ import annotations

import re

MATCH_PASS = 0.30      # CLAP of a take with its own prompt; calibration in docs/AUDIO.md
MATCH_WARN = 0.20
TOP = 3                # the asked kind counts as found among this many first places
MATCH_FLOOR = 0.10     # and under this prompt match no place in the list lifts a take: something else was asked as well
FLOOR = 0.15           # under this a place in the list says nothing, unless the prompt match passes by itself
BREAK_SECONDS = 0.10   # a break lasts: a click or two do not
BREAK_HIGH = 0.30      # and it is not a bass boom
LIMITS = {"match_pass": MATCH_PASS, "match_warn": MATCH_WARN, "kind_top": TOP, "kind_floor": FLOOR, "match_floor": MATCH_FLOOR,
          "break_seconds": BREAK_SECONDS, "break_high": BREAK_HIGH}

_METAL = r"metal\w*|steel|iron|brass|bronze|armou?r|swords?|blades?|coins?|pans?|anvil"
_WOOD = r"wood\w*|timbers?|branch\w*|planks?|beams?|sticks?|twigs?|logs?|trees?|boards?|crates?|barrels?"
_CLOTH = r"cloth\w*|fabric|cloaks?|banners?|flags?|sails?|robes?|curtains?|shirts?|silk|linen"
_HIT = r"hits?|hitting|str(?:ikes?|iking|uck)|knock\w*|thump\w*|bang\w*|ram(?:s|med|ming)|tap(?:s|ped|ping)?"
_FALL = r"falls?|falling|drop(?:s|ped|ping)?|tumbl\w*"
# These happen now. "cracked", "broken" and "snaps shut" do not: old wood lies there and a lid closes.
# A whip, thunder and a voice crack as well, and so does an egg.
_CRACK = r"(?<!whip )(?<!whips )(?<!thunder )(?<!voice )(?<!fire )(?<!lightning )(?<!egg )(?<!knuckles )(?:%s)(?! (?:(?:an?|the|some|two|three|his|her|their) )?(?:whips?|eggs?|nuts?|jokes?|knuckles?|smiles?|thunder)\b)(?! of (?:(?:an?|the) )?(?:whip|thunder|lightning|dawn|knuckles)\b)"
_BREAK = (_CRACK % "cracks|cracking") + (r"|break(?:s|ing)?(?! news)|snap(?:s|ping)?(?! (?:shut|closed|open|into|to))|smash(?:es|ing)?|split(?:s|ting)?|shatter(?:s|ing)?|crush(?:es|ing)?|splinter(?:s|ing)"
          r"|(?:is|are|being|gets?|and) broken|(?:broke|broken|snapped|cracked|smashed|splintered|shattered|split) (?:in (?:two|half)|apart|to pieces|into)")
_TEAR = r"rip(?:s|ped|ping)?|tears?|tearing|torn"
_BEAST = r"horses?|animals?|beasts?|bulls?|dogs?|wolf|wolves|monsters?|creatures?"
_PERSON = r"body|bodies|person|man|woman|soldier|knight"


def _does(noun: str, verb: str) -> str:
    """The thing does it: "a steel sword falls", "falling coins", "dropping a sword"; not "rain falling on a tree" and
    not "leaves falling from a tree", where something else does."""
    other = r"(?!(?:and|then|while|as|when|leaf|leaves|rain|snow|water|dust|tears)\b)[\w'-]+ "
    aside = r"(?!(?:on|onto|upon|from|off|in|into|against|at|through|over|by|with|near|under)\b)"
    return rf"(?:{noun}) (?:{other}){{0,3}}(?:{verb})|(?:{verb}) (?:{aside}{other}){{0,3}}{aside}(?:{noun})"


class Whole(tuple):
    """Two patterns looked for in the whole prompt; a plain pair must stand in one clause."""


# kind: (what CLAP is asked, [the words of a prompt that ask for it: one pattern, or two that must both appear])
KINDS: dict[str, tuple[str, list]] = {
    "metal_hit": ("a metal object being struck, a clang", [r"clang\w*|clank\w*|clink\w*|clash\w*|anvil", (_HIT + "|ping|ting", _METAL)]),
    "metal_fall": ("metal objects falling and clattering on the ground", [(r"clatter\w*|rattl\w*", _METAL), _does(_METAL, _FALL)]),
    "scrape": ("metal scraping against metal", [(r"scrap(?:e|es|ing)|grind\w*", _METAL), r"shing|unsheath\w*",
                                                (r"drawn?|draws", r"swords?|blades?|daggers?|knife|scabbard")]),
    "chain": ("chains or small metal rings jingling", [r"jingling|jingles? of|chains?(?! reaction)|chainmail", (r"jingl\w*", _METAL + "|keys?|harness|tack|rings?|spurs?")]),
    "bell": ("a bell or a metal ring ringing", [r"bells?|chimes?|gongs?"]),
    "wood_hit": ("wood being struck, a knock on wood", [r"knock\w*", (_HIT, _WOOD), _does(_WOOD, _FALL)]),
    "wood_break": ("wood cracking and breaking", [r"splinter(?:ing|ed)", Whole((_BREAK + "|" + _CRACK % "crack", _WOOD))]),
    "thud": ("a heavy dull thud", [r"thuds?|thudding|thump\w*|punch\w*|boom(?:s|ing|y)?"]),
    "body": ("a body falling on the ground", [_does(_PERSON, r"falls?|falling|collaps\w*")]),
    "cloth": ("cloth or fabric rustling and flapping", [(r"rustl\w*|flap\w*|flutter\w*|flop\w*|swish\w*", _CLOTH), _does(_CLOTH, _FALL)]),
    "tear": ("fabric being torn", [(_TEAR, _CLOTH + "|paper|canvas")]),
    "leather": ("leather creaking", [(r"creak\w*|stretch\w*|squeak\w*|slaps?", r"leather|saddles?|boots?|straps?|belts?")]),
    "creak": ("a creaking sound", [r"creak\w*"]),
    "whoosh": ("a whoosh of something swinging through the air", [r"w?hoosh\w*|swoosh\w*|swish\w*",
                                                                  (r"swing\w*|swung|slash\w*", r"air|swords?|blades?|staff|axe|whip")]),
    "straw": ("straw or dry grass rustling", [r"straw|hay", (r"rustl\w*", r"grass|leaves|reeds")]),
    "hoof": ("horse hooves on the ground", [r"hoof\w*|hooves|gallop\w*", (r"walk\w*|trot\w*|canter\w*", r"horses?|pony|ponies")]),
    "horse": ("a horse neighing or whinnying", [r"neigh\w*|whinn\w*|nicker\w*", (r"squeal\w*|scream\w*", r"horses?|pony")]),
    "snort": ("an animal snorting or breathing", [r"snort\w*|nostrils?", (r"breath\w*|panting|growl\w*", _BEAST)]),
    "crowd": ("a crowd of people shouting or murmuring", [r"crowds?|audience|spectators|murmur\w*"]),
    "cheer": ("a crowd cheering", [r"cheer(?:s|ing)?"]),
    "applause": ("applause, people clapping", [r"applau\w*|clapping|hand ?claps?|(?:crowds?|people|audience|spectators|hands?) claps?"]),
    "laugh": ("people laughing", [r"laugh\w*|giggl\w*|chuckl\w*"]),
    # An animal has horns too; drums, waves and static are also said of rain, spells and a camera.
    "trumpet": ("a trumpet or horn playing", [r"trumpets?|bugles?|fanfares?|(?:war|hunting|battle|signal|french|brass) ?-?horns?|horns? (?:call|blast|section|play\w*|blow\w*|sound\w*)",
                                             (r"blow\w*|blast", r"horns?")]),
    "drum": ("drums playing", [r"drums?|drum ?beats?|drum ?rolls?|drummers?|timpani|taiko"]),
    "click": ("a small click", [r"clicks?|clicking|ticks?|ticking"]),
    "speech": ("a person speaking", [r"speak\w*|speech|talk\w*|voices?|whisper\w*"]),
    "music": ("a song with instruments", [r"music|songs?|melody|melodies"]),
    "tone": ("an electronic beep or tone", [r"beep\w*|blips?|electronic tone|synth(?:s|esi[sz]er)?"]),
    "noise": ("static noise or hiss", [r"hiss\w*|white noise|(?:radio|tv) static|static (?:noise|hiss|crackl\w*)"]),
    "engine": ("an engine or machine running", [r"engines?|motors?|machine(?!\s*gun)\w*|generator"]),
    "water": ("water splashing", [r"water(?!fall)\w*|splash\w*|(?:ocean|sea) waves?|waves (?:crash|lap|break|roll)\w*"]),
    "bird": ("birds singing", [r"birds?|chirp\w*|gulls?|seagulls?"]),
    "gun": ("a gunshot or explosion", [r"gun(?:s|shots?|fire)?|shotgun|explo\w*|cannons?|rifle|pistol"]),
    "glass": ("glass breaking", [Whole((_BREAK, r"glass|windows?|bottles?|vases?"))]),
    "wind": ("wind blowing", [r"winds?(?![ -]up)|gusts?|gale"]),
}
BREAKS = ("wood_break", "glass", "tear")
BLOWS = ("metal_hit", "metal_fall", "wood_hit", "thud", "body")     # a break is made of these
IMPACTS = BLOWS + ("gun",)

# What a prompt rules out runs to the end of its clause: "no music", "without any voices or music".
_NEGATED = re.compile(r"\b(?:no|not|nor|never|without|minus|free of|instead of|rather than)\b(?:(?!\b(?:but|only|just|then|while)\b)[^,.;:!?()])*|\b\w+-free\b")
_CLAUSE = re.compile(r"[,.;:!?()]+")
# Rain that hits metal is rain, and a wooden sword is wood: neither is the metal of a blow.
_WEATHER = re.compile(rf"\b(?:rain\w*|hail\w*|water|waves?|winds?|snow|sand|dust|sleet|surf)\b(?: [\w'-]+){{0,3}}? (?:{_HIT}|{_FALL}|ping\w*|ting|clatter\w*|rattl\w*)\b")
_WOODEN = re.compile(rf"\bwooden (?:{_METAL})\b")


def _own(kind: str) -> list[str]:
    words = [word.strip() for word in str(kind or "").split(",")]
    return [word.lower() if word.lower() in KINDS else word for word in words if word and word.lower() not in ("auto", "off")]


def named(kind: str) -> bool:
    """The caller said which kind; without it the kind is read from the words of the prompt, which can be misread."""
    return bool(_own(kind))


def texts(own: str = "") -> dict[str, str]:
    """What CLAP scores a take against: {kind: description}, with the caller's own descriptions beside the list."""
    found = {name: spec[0] for name, spec in KINDS.items()}
    for word in _own(own):
        found.setdefault(word, word)
    return found


def asked(prompt: str, kind: str = "") -> list[str]:
    """The kinds a prompt asks for, [] when that cannot be told. `kind` is the caller's word for it: names from KINDS,
    or descriptions of one's own; "off" asks for none.

    Read from the words, so a prompt can name several. What it rules out ("no music") is not asked for, and in a
    prompt for something that breaks the blows and falls do not count: they come with the break."""
    if str(kind or "").strip().lower() == "off":
        return []
    if named(kind):
        return _own(kind)
    said = _NEGATED.sub(" ", " ".join(str(prompt or "").lower().split()))
    said = _WOODEN.sub("wooden thing", _WEATHER.sub(lambda found: found[0].split()[0], said))
    clauses = [" ".join(part.split()) for part in _CLAUSE.split(said) if part.strip()]

    def has(pattern: str, where: list[str]) -> bool:
        return any(re.search(rf"\b(?:{pattern})\b", part) for part in where)

    def asks(rule) -> bool:
        if isinstance(rule, str):
            return has(rule, clauses)
        if isinstance(rule, Whole):
            return all(has(part, clauses) for part in rule)
        return any(all(has(part, [clause]) for part in rule) for clause in clauses)

    found = [name for name, (_, rules) in KINDS.items() if any(asks(rule) for rule in rules)]
    if any(name in BREAKS for name in found) and has(f"{_BREAK}|{_TEAR}|splinter\\w*", clauses):
        found = [name for name in found if name not in BLOWS]
    return found


def judge(kinds: list[str], match: float, scores: dict | None = None, signal: dict | None = None, limits: dict | None = None, named: bool = False) -> dict:
    """One take against what was asked. `match` is CLAP with the whole prompt, `scores` CLAP with every kind,
    `signal` the worker's two measurements. Returns status, rule ("kind" or "prompt"), kind, rank, heard and detail.

    `named`: the caller chose the kinds, and hearing one of them is enough. Kinds read from the prompt must all be
    heard to lift a take over its prompt match, and hearing none costs a PASS but never makes a FAIL. `unheard` marks
    that case: the words of the prompt and the kind read from them disagree about the take; `thin` one that is only
    clicks or a boom where a break was asked."""
    limit = {**LIMITS, **(limits or {})}
    status = "PASS" if match >= limit["match_pass"] else "WARNING" if match >= limit["match_warn"] else "FAIL"
    prompt = f"CLAP prompt match {match:.2f} (pass >= {limit['match_pass']:g})"
    order = sorted((scores or {}).items(), key=lambda pair: -pair[1])
    out = {"status": status, "rule": "prompt", "asked": kinds, "kind": None, "rank": None, "of": len(order), "unheard": False, "thin": False,
           "heard": [[name, round(float(score), 3)] for name, score in order[:5]], "detail": prompt}
    places = [(place, name, score) for place, (name, score) in enumerate(order, 1) if name in kinds]
    if places:
        place, name, score = places[0]
        out.update(kind=name, rank=place)
        first = limit["kind_top"] + (0 if named else len(places) - 1)      # two kinds cannot both be first
        faint = places[0] if named else max((spot for spot in places if spot[0] <= first), default=places[0])
        missing = [f"{other} is number {at}" for at, other, _ in places if at > first]
        if place > first:
            out.update(status="WARNING" if status == "PASS" else "FAIL" if named else status, rule="kind", unheard=status == "PASS" and not named,
                       detail=f"asked for {' or '.join(kinds)}, but CLAP ranks {name} only number {place} of {len(order)} kinds of sound "
                              f"(pass: first {first:g}); nearer to {', '.join(kind for kind, _ in order[:3])}; prompt match {match:.2f}"
                              + ("" if named else "; the kind was read from the prompt, kind= names another"))
        elif missing and not named:
            out["detail"] = f"{prompt}; CLAP ranks {name} number {place} of {len(order)} kinds of sound, but {' and '.join(missing)}"
        elif match < limit["match_floor"]:
            out["detail"] = f"{prompt}; {name} is number {place} of {len(order)} kinds of sound, but the rest of the prompt is not heard (least match {limit['match_floor']:g})"
        elif faint[2] < limit["kind_floor"] and match < limit["match_pass"]:
            out["detail"] = f"{prompt}; {faint[1]} is number {faint[0]} of {len(order)} kinds of sound, but at {faint[2]:.2f} CLAP does not hear it clearly"
        else:
            out.update(status="PASS", rule="kind",
                       detail=f"CLAP ranks {name} number {place} of {len(order)} kinds of sound (pass: first {first:g}); "
                              f"prompt match {match:.2f}")
    if signal and any(kind in BREAKS + IMPACTS for kind in kinds):
        lasts, high = signal["seconds_within_20db"], signal["share_above_200hz"]
        out["detail"] += f"; {lasts:.2f} s within 20 dB of the peak, {high:.0%} of the energy above 200 Hz"
        # A thud may be all bass and a knock may be over at once, so an impact is only measured; a break is neither, also
        # beside other sounds. Of kinds the caller named one is enough, and that may be the thud.
        if (all if named else any)(kind in BREAKS for kind in kinds):
            wrong = []
            if lasts < limit["break_seconds"]:
                wrong.append(f"shorter than a break (limit {limit['break_seconds']:g} s), perhaps only clicks")
            if high < limit["break_high"]:
                wrong.append(f"darker than a break (limit {limit['break_high']:.0%}), perhaps only a boom")
            if wrong:
                out["detail"] += "; " + "; ".join(wrong)
                out.update(status="FAIL" if out["status"] == "FAIL" else "WARNING", thin=True)
    return out


_ORDER = {"PASS": 2, "WARNING": 1, "FAIL": 0}


def preference(verdict: dict | None) -> int:
    """What a verdict counts when takes are ranked. Without a kind there is only the prompt match, which the score holds."""
    return _ORDER[verdict["status"]] if verdict and verdict["asked"] else 0
