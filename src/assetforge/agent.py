"""Agent helpers shared by `capabilities` and `plan`: both are generated from the argparse parser,
so a new command is listed and routable with no hand-kept table. Standard library only."""
from __future__ import annotations

import argparse
import math
import re

_STOP = frozenset("the and for with from into that this then than make want need please some any can how what "
                  "use using get have has just like also out off one two new all are was not but you your my game good nice "
                  "really thing something".split())
_HOUSEKEEPING = frozenset("brief doctor verify capabilities providers plan recipes jobs cancel status mcp gimp-mcp run init".split())


# What people call a thing -> the words this catalogue uses for it.
_SAME = {
    "animate": "animation motion", "background": "cutout", "bgm": "music", "collider": "collision", "compress": "optimize",
    "dance": "motion", "decimate": "gameready collapse", "dialog": "voice", "dialogue": "voice", "enemy": "character",
    "hitbox": "collision", "idle": "motion", "jump": "motion", "landscape": "terrain", "lod": "gameready",
    "lowpoly": "gameready", "material": "texture pbr", "mocap": "motion bvh retarget", "mountain": "terrain",
    "narration": "voice", "npc": "character", "ost": "music", "pathfinding": "navmesh", "poly": "gameready mesh",
    "photo": "picture image", "polycount": "gameready", "printable": "print", "reduce": "gameready collapse", "rig": "rigged", "run": "motion",
    "say": "voice", "seamless": "tileable", "sfx": "sound effect", "song": "music", "soundtrack": "music",
    "speech": "voice", "spoken": "voice", "spritesheet": "sprite sheet", "stl": "print", "tiling": "tileable", "tts": "voice",
    "remix": "music cover", "walk": "motion",
}


def _stem(word: str) -> str:
    """Light English stem: textures ~ texture, running ~ run, generated ~ generate."""
    for tail in ("ing", "ed", "es", "s", "e"):
        if word.endswith(tail) and len(word) - len(tail) >= 3 and not word.endswith("ss"):
            word = word[:-len(tail)]
            break
    return word[:-1] if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "ls" else word


def _words(text: str) -> set[str]:
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower())
            if (len(w) > 2 or w in ("2d", "3d")) and w not in _STOP}


_SAME_STEMS = {_stem(key): _words(value) for key, value in _SAME.items()}


def rank(request: str, candidates: list[dict]) -> list[tuple[float, dict]]:
    """Best first. A word counts by how rare it is across the catalogue, three times as much in a
    candidate's name or title as in its description, and half when it is only a synonym of a word asked for."""
    asked = _words(request)
    wanted = dict.fromkeys(asked, 1.0)
    for word in asked:
        for other in _SAME_STEMS.get(word, ()):
            wanted.setdefault(other, 0.5)
    docs = [(_words(f"{c['id']} {c['help']}"), _words(c["text"])) for c in candidates]
    seen = {word: sum(word in name or word in text for name, text in docs) for word in wanted}
    out = []
    for index, (candidate, (name, text)) in enumerate(zip(candidates, docs)):
        total = sum(weight * math.log(1 + len(docs) / seen[word]) * (3 if word in name else 1)
                    for word, weight in wanted.items() if word in name or word in text)
        out.append((round(total * candidate.get("weight", 1.0), 2), index, candidate))
    return [(total, candidate) for total, _, candidate in sorted(out, key=lambda row: (-row[0], row[1]))]


def commands(parser: argparse.ArgumentParser, prefix: str = "") -> list[dict]:
    """Every sub-command with its help line and arguments, nested sub-commands flattened as "a b"."""
    out: list[dict] = []
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        helps = {c.dest: c.help or "" for c in action._choices_actions}
        for name, sub in action.choices.items():
            args = []
            nested = False
            for a in sub._actions:
                if isinstance(a, argparse._HelpAction) or a.help == argparse.SUPPRESS:
                    continue
                if isinstance(a, argparse._SubParsersAction):
                    nested = True
                    continue
                item = {"name": "/".join(a.option_strings) or a.dest, "help": a.help or ""}
                if not a.option_strings:
                    item["positional"] = True
                elif a.required:
                    item["required"] = True
                if a.choices:
                    item["choices"] = [str(c) for c in a.choices]
                args.append(item)
            out.append({"command": f"{prefix}{name}", "help": helps.get(name, ""), "arguments": args})
            if nested:
                out.extend(commands(sub, f"{prefix}{name} "))
    return out


def brief(parser: argparse.ArgumentParser) -> dict[str, str]:
    return {c["command"]: c["help"] for c in commands(parser)}


# A word list never knows tomorrow's task, so every plan also names the two routes without a fixed scope.
OPEN = {"comfy-workflow": "any model or medium the installed ComfyUI can run (video, segmentation, a model released today)",
        "blender-script": "anything Blender can do: write the Python, the result gets the same record, checks and look"}


def plan(request: str, parser: argparse.ArgumentParser, prog: str, extra: list[dict] | None = None,
         limit: int = 5) -> dict:
    """Rank commands (and optional extra routes such as recipes) against a plain-language request.
    After the first three, matches far behind the best one are noise and are left out."""
    cands = [{"kind": "command", "id": c["command"], "help": c["help"],
              "text": " ".join(a["name"] + " " + a["help"] for a in c["arguments"]),
              # Installing or serving a tool answers a request for that, not for an asset.
              "weight": 0.4 if c["command"].endswith("-setup") or c["command"] in _HOUSEKEEPING else 0.8,
              "next": f"{prog} {c['command']} --help"} for c in commands(parser)]
    cands += extra or []
    ranked = [(total, c) for total, c in rank(request, cands) if total > 0]
    hits = [{k: v for k, v in c.items() if k not in ("text", "weight")} | {"score": total}
            for place, (total, c) in enumerate(ranked) if place < 3 or total >= ranked[0][0] * 0.3][:limit]
    return {"ok": True, "request": request, "matches": hits,
            "next": hits[0]["next"] if hits else f"{prog} capabilities",
            "open": OPEN,
            "note": "ranked by words, not meaning: choose by the goal, from this list or from every recipe in `brief`"
                    + ("" if hits else ". Nothing matched: list every command with capabilities")}
