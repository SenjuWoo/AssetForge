"""Triangle and texture budgets for one mesh file.

A named budget is a starting point, not a quality ceiling: an explicit `tris` or
`texture` is the caller's own budget and is used as given, and `full` keeps every
triangle and texel. Only two of the numbers are somebody's published limit, both
Roblox: 20,000 triangles for one mesh (create.roblox.com/docs/art/modeling/specifications)
and 4,000 for a worn accessory (.../avatar/rigid-accessories/specifications), checked
2026-12-22. Unity, Godot and Unreal publish none; Unreal's Nanite takes a sculpt as it is.
"""

from __future__ import annotations

# Ask Blender for this fraction of a named budget: collapse can land a little over the
# ratio, and the written file is rejected above the cap.
HEADROOM_PERCENT = 85

BUDGETS = {
    "game": {"tris": 20_000, "texture": 2048},
    "hero": {"tris": 30_000, "texture": 2048},
    "accessory": {"tris": 4_000, "texture": 1024},
    "character": {"tris": 100_000, "texture": 4096},
    "full": {"tris": 0, "texture": 0},
}


def bake_mode(value) -> str:
    """`auto`, `0` or a map size, from what a person types."""
    text = str("auto" if value is None else value).strip().lower() or "auto"
    text = {"off": "0", "false": "0", "no": "0", "on": "auto", "true": "auto", "1k": "1024", "2k": "2048", "4k": "4096", "8k": "8192"}.get(text, text)
    if text not in ("auto", "0", "512", "1024", "2048", "4096", "8192"):
        raise ValueError(f"bake must be auto, off, 512, 1024, 2048, 4096 or 8192, got {value!r}")
    return text


def shape_check(shape: dict | None, baked: bool, not_baked: str) -> dict | None:
    """MESH-DETAIL: how far the game mesh shades from the source. A warning, never a stop: only a
    person knows whether the detail matters at the distance the model is seen from."""
    if not shape:
        return None
    text = (f"shading is {shape['median_deg']} deg off the source (median; p90 {shape['p90_deg']}, "
            f"{shape['over_20_pct']}% of the surface over 20)")
    lost = shape["median_deg"] > 8 or shape["over_20_pct"] > 25
    if baked:
        text += ", with the baked normal map"
    elif lost:
        text += f"; no detail was baked ({not_baked})" + (": set bake=2048" if not_baked == "bake=off" else ": raise tris")
    return {"id": "MESH-DETAIL", "status": "WARNING" if lost else "PASS", "detail": text}


def resolve_budget(budget: str, tris: int, texture: int) -> tuple[int, int, int]:
    """Return (triangles to ask Blender for, texture cap, hard cap); 0 means no limit.

    tris 0 asks for 85% of the named budget. An explicit tris is used as given; above the
    named budget it replaces it, so there is no hard cap left to fail and no texture cap
    unless one was asked for too.
    """
    name = str(budget or "").strip()
    row = BUDGETS.get(name)
    if row is None:
        raise ValueError(f"budget must be one of {', '.join(BUDGETS)}; or set tris and texture to any number")
    if tris < 0 or texture < 0:
        raise ValueError("tris and texture must be zero or positive")
    if tris and tris < 50:
        raise ValueError("tris must be at least 50, or 0 to use the budget")
    if texture and not 64 <= texture <= 16384:
        raise ValueError("texture must be 0 or between 64 and 16384")
    cap = int(row["tris"])
    target = int(tris) if tris else cap * HEADROOM_PERCENT // 100
    if tris > cap:
        return target, int(texture), 0
    return target, int(texture or row["texture"]), cap


def reject_over_cap(triangles: int, cap: int, budget: str) -> None:
    """Fail when the written mesh is over a named budget. Equal to the cap passes; cap 0 is no cap."""
    if cap and int(triangles) > int(cap):
        raise ValueError(
            f"{int(triangles)} triangles is over the {budget} budget of {int(cap)}; "
            "set tris to the number you want, or budget=full to keep them all."
        )


def fit_size(width: int, height: int, cap: int) -> tuple[int, int]:
    """Scale so the long edge is a power of two at or under cap. Leave smaller images alone."""
    width = int(width)
    height = int(height)
    longest = max(width, height)
    if longest <= 0 or cap <= 0 or longest <= cap:
        return width, height
    limit = min(longest, int(cap))
    pot = 1
    while pot * 2 <= limit:
        pot *= 2
    factor = pot / longest
    return max(1, int(round(width * factor))), max(1, int(round(height * factor)))
