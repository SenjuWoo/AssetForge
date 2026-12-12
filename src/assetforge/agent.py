"""Agent helpers shared by `capabilities` and `plan`: both are generated from the argparse parser,
so a new command is listed and routable with no hand-kept table. Standard library only."""
from __future__ import annotations

import argparse
import re

_STOP = frozenset("the and for with from into that this then than make want need please some any can how what "
                  "use using get have has just like also out off one two new all are was not but you your my".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in _STOP}


def score(request: str, text: str) -> int:
    """Keyword overlap: 2 per exact word, 1 per shared 5-letter stem (loudness ~ loud, captions ~ caption)."""
    doc, total = _words(text), 0
    for w in _words(request):
        if w in doc:
            total += 2
        elif len(w) >= 4 and any(len(d) >= 4 and d[:5] == w[:5] for d in doc):
            total += 1
    return total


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


def plan(request: str, parser: argparse.ArgumentParser, prog: str, extra: list[dict] | None = None,
         limit: int = 5) -> dict:
    """Rank commands (and optional extra routes such as recipes) against a plain-language request."""
    cands = [{"kind": "command", "id": c["command"], "help": c["help"],
              "text": c["command"] + " " + c["help"] + " " + " ".join(a["name"] + " " + a["help"] for a in c["arguments"]),
              "next": f"{prog} {c['command']} --help"} for c in commands(parser)]
    cands += extra or []
    ranked = sorted(((score(request, c["text"]), i, c) for i, c in enumerate(cands)), key=lambda t: (-t[0], t[1]))
    hits = [{k: v for k, v in c.items() if k != "text"} | {"score": s} for s, _, c in ranked if s > 0][:limit]
    return {"ok": True, "request": request, "matches": hits,
            "next": hits[0]["next"] if hits else f"{prog} capabilities",
            "note": "keyword routing over this version's commands; read the match's --help before running it"
                    + ("" if hits else ". Nothing matched: list every command with capabilities")}
