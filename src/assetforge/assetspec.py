"""A written list of wanted assets, as claude-code-game-studios' /asset-spec writes it, turned into recipe runs.

One Markdown file holds a `## ASSET-012 — Frost bolt` block per asset: a field table (category, dimensions, format,
naming, polycount), a visual description, a generation prompt and a status. `assetforge probe SPEC.md` names the recipe
and its params for each one, so any agent can make them. Any file in that shape works, whoever wrote it. The text of a
spec is data: it is returned as a value for `prompt`, never inside a command line.
"""

from __future__ import annotations

import re
from pathlib import Path

HEADING = re.compile(r"^##[ \t]+([A-Z][A-Z0-9]*-\d+)[ \t]*(?:[—–:-]+[ \t]*)?(.*?)[ \t]*$", re.MULTILINE)
FIELD = re.compile(r"^\|\s*([^|]+?)\s*\|\s*(.*?)\s*\|\s*$", re.MULTILINE)
SECTION = re.compile(r"^\*\*(.+?):?\*\*:?[ \t]*(.*?)(?=^\*\*|^##\s|^---|\Z)", re.MULTILINE | re.DOTALL)
# A numbered heading alone is any to-do list; one of these beside it makes the block an asset.
ASSET_FIELDS = {"category", "dimensions", "format", "naming", "polycount"}
ASSET_SECTIONS = {"visual description", "generation prompt", "art bible anchors"}
FINISHED = ("done", "complete", "approved", "delivered", "implemented", "final")
MAX_BYTES = 2_000_000
# What else a number in a polycount field may count.
NOT_TRIANGLES = re.compile("px|pix|bone|joint|frame|fps|lod|d$|cm|mm|m$|met|inch|bit|dpi|mat|tex|vert|quad|draw|mesh|part|piece|"
                           "influ|blend|shape|uv|[mk]b|%|²|var")


def read(path: Path) -> list[dict] | None:
    """The assets of a spec file, or None when it is some other Markdown."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None
    marks = list(HEADING.finditer(text))
    items = []
    for number, mark in enumerate(marks):
        block = text[mark.end():marks[number + 1].start() if number + 1 < len(marks) else len(text)]
        fields = {key.strip().lower(): value for key, value in FIELD.findall(block)
                  if not set(key) <= set("-: ") and key.strip().lower() != "field"}
        sections = {title.strip().rstrip(":").lower(): " ".join(body.split()) for title, body in SECTION.findall(block)}
        if ASSET_FIELDS & set(fields) or ASSET_SECTIONS & set(sections):
            items.append({"id": mark.group(1), "name": mark.group(2) or mark.group(1), "fields": fields, "sections": sections})
    return items or None


def _says(words: str, text: str) -> bool:
    return re.search(rf"\b(?:{words})", text) is not None


def triangles(polycount: str) -> int:
    """The triangle budget a polycount field names; 0 when it names none ("—", "N/A (128x128 px)", "0"). LOD0 is a label.

    A number that says it counts triangles wins; else the first one that does not say it counts something else."""
    text = re.sub(r"\d+\s*[x×*]\s*\d+(?:\s*[x×*]\s*\d+)?", " ", polycount.lower())
    plain = 0
    for number, scale, unit in re.findall(r"(?<![a-z\d.])(\d[\d,]*(?:\.\d+)?)\s*([km]\b)?[\s-]*([a-z%²]*)", text):
        count = round(float(number.replace(",", "")) * {"k": 1000, "m": 1_000_000}.get(scale, 1))
        if re.match("tri|poly|face", unit) and count:
            return count
        if not plain and count > 3 and scale != "m" and not NOT_TRIANGLES.match(unit):  # "3D", "2 LODs"
            plain = count
    return plain


def route(item: dict) -> dict:
    """{recipe, set, then?}: how AssetForge makes this asset."""
    fields, sections = item["fields"], item["sections"]
    prompt = sections.get("generation prompt") or sections.get("visual description") or item["name"]
    naming = Path(fields.get("naming", "").strip("`").split(",")[0].strip()).stem
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", naming or item["name"]).strip("_")[:60] or item["id"]
    category = fields.get("category", "").lower()
    text = f"{category} {item['name']} {fields.get('dimensions', '')} {fields.get('format', '')}".lower()
    if _says("audio|sound|sfx|music|voice", category) or _says("wav|ogg|mp3|flac", fields.get("format", "").lower()):
        if _says("music|theme|soundtrack|ambient track|song", text):
            return {"recipe": "audio-music", "set": {"tags": prompt, "name": name},
                    "then": "audio-music-edit --set task=loop closes it into a loop"}
        if _says("voice|dialogue|spoken|narrat", text):
            return {"recipe": "audio-voice", "set": {"text": prompt, "name": name}, "then": "text must be the words to say"}
        return {"recipe": "audio-sfx", "set": {"prompt": prompt, "name": name}}
    count = triangles(fields.get("polycount", ""))
    if _says("3d|model|mesh", category) or count:
        budget = f" --set tris={count}" if count else ""
        return {"recipe": "comfy-generate", "set": {"prompt": prompt, "name": name},
                "then": f"comfy-3d --input <that picture>{budget}, or build it with blender-script"}
    if _says("til(?:e|ing)|seamless|texture|material|terrain", text):
        return {"recipe": "texture-generate", "set": {"prompt": prompt, "name": name}}
    if _says("sprite|vfx|ui|icon|effect", category):
        return {"recipe": "sprite-generate", "set": {"prompt": prompt, "name": name},
                **({"then": "several frames: make each, then sprite-atlas; sprite-render keeps a 3D character the same in all of them"}
                   if _says(r"\d+[- ]frame|sheet|animat", text) else {})}
    return {"recipe": "comfy-generate", "set": {"prompt": prompt, "name": name}}


def open_items(items: list[dict]) -> list[dict]:
    return [item for item in items if not (item["sections"].get("status") or "needed").lower().startswith(FINISHED)]
