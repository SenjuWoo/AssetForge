"""navmesh-check: bake a navigation mesh over a level GLB in headless Godot (Recast) and check it.

Godot bakes and dumps the baked polygons plus the parsed source triangles; everything
measured here (walkable area, islands, coverage of the walkable floor, spawn points) is pure
Python over that dump, so it is unit-tested without Godot.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .. import adapters
from ..adapters import AdapterError
from .base import Context, RunFailed, _base, _num_param, _provider, _worst

Vec = tuple[float, float, float]


def _points(flat: list) -> list[Vec]:
    return [(float(flat[i]), float(flat[i + 1]), float(flat[i + 2])) for i in range(0, len(flat) - 2, 3)]


def _sub(a: Vec, b: Vec) -> Vec:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _length(a: Vec) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


def triangle_area(a: Vec, b: Vec, c: Vec) -> float:
    return _length(_cross(_sub(b, a), _sub(c, a))) / 2


def polygon_area(points: list[Vec], polygon: list[int]) -> float:
    """Area of a convex polygon (fan triangulation), in square metres."""
    return sum(triangle_area(points[polygon[0]], points[polygon[i]], points[polygon[i + 1]])
               for i in range(1, len(polygon) - 1))


def _centre(points: list[Vec], polygon: list[int]) -> Vec:
    n = len(polygon)
    return (sum(points[i][0] for i in polygon) / n, sum(points[i][1] for i in polygon) / n,
            sum(points[i][2] for i in polygon) / n)


def islands(points: list[Vec], polygons: list[list[int]]) -> list[int]:
    """Island id per polygon: polygons sharing an edge (welded to 1 cm) are connected."""
    parent = list(range(len(polygons)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def key(index: int) -> tuple:
        x, y, z = points[index]
        return (round(x * 100), round(y * 100), round(z * 100))

    owner: dict[tuple, int] = {}
    for poly_id, polygon in enumerate(polygons):
        for i in range(len(polygon)):
            a, b = key(polygon[i]), key(polygon[(i + 1) % len(polygon)])
            edge = (a, b) if a <= b else (b, a)
            if edge in owner:
                ra, rb = find(owner[edge]), find(poly_id)
                if ra != rb:
                    parent[rb] = ra
            else:
                owner[edge] = poly_id
    roots: dict[int, int] = {}
    return [roots.setdefault(find(i), len(roots)) for i in range(len(polygons))]


def walkable_source_area(source_vertices: list, source_indices: list, max_slope: float) -> float:
    """Area of the upward-facing parsed source triangles no steeper than max_slope.

    Godot hands Recast its source triangles wound so that cross(b-a, c-a) points out of
    the front face; Recast walks front faces only, so the underside of a slab is no floor."""
    points = _points(source_vertices)
    limit = math.cos(math.radians(max_slope))
    total = 0.0
    for i in range(0, len(source_indices) - 2, 3):
        try:
            a, b, c = points[source_indices[i]], points[source_indices[i + 1]], points[source_indices[i + 2]]
        except IndexError:
            continue
        normal = _cross(_sub(b, a), _sub(c, a))
        size = _length(normal)
        if size > 1e-12 and normal[1] / size >= limit - 1e-9:
            total += size / 2
    return total


def _inside_xz(point: Vec, poly: list[Vec]) -> bool:
    sign = 0
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        cross = (b[0] - a[0]) * (point[2] - a[2]) - (b[2] - a[2]) * (point[0] - a[0])
        if abs(cross) < 1e-9:
            continue
        current = 1 if cross > 0 else -1
        if sign == 0:
            sign = current
        elif current != sign:
            return False
    return True


def _segment_distance_xz(p: Vec, a: Vec, b: Vec) -> float:
    dx, dz = b[0] - a[0], b[2] - a[2]
    span = dx * dx + dz * dz
    t = 0.0 if span < 1e-12 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[2] - a[2]) * dz) / span))
    return math.hypot(p[0] - (a[0] + t * dx), p[2] - (a[2] + t * dz))


def locate(point: Vec, points: list[Vec], polygons: list[list[int]], agent_height: float) -> tuple[int, float]:
    """(polygon index, distance in metres) of the navmesh polygon nearest a spawn point.

    A point over a polygon (top view) within agent_height of it is on the mesh (distance 0
    horizontally, vertical gap counted); otherwise the nearest polygon edge is used."""
    best, best_distance = -1, math.inf
    for index, polygon in enumerate(polygons):
        poly = [points[i] for i in polygon]
        height = sum(p[1] for p in poly) / len(poly)
        gap = abs(point[1] - height)
        if _inside_xz(point, poly) and gap <= agent_height:
            distance = gap
        else:
            edge = min(_segment_distance_xz(point, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))
            distance = math.hypot(edge, gap)
        if distance < best_distance:
            best, best_distance = index, distance
    return best, best_distance


def _finite(point: Vec, what: str) -> Vec:
    if not all(math.isfinite(v) for v in point):
        raise RunFailed(f"spawn {what} has a coordinate that is not a finite number")
    return point


def parse_spawns(text: str, *, from_file: bool = False) -> list[Vec]:
    """`x,y,z;x,y,z` or JSON ([[x,y,z],...], [{"x":..,"y":..,"z":..}], or {"spawns": [...]}).
    Text from a spawns file is always read as JSON."""
    text = (text or "").strip()
    if not text:
        return []
    if from_file or text[0] in "[{":
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise RunFailed(f"spawns is not valid JSON: {exc}") from exc
        if isinstance(data, dict):
            data = data.get("spawns") or data.get("points") or []
        if not isinstance(data, list):
            raise RunFailed("spawns JSON must be a list of points or {\"spawns\": [...]}")
        spawns = []
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict):
                item = [item.get("x"), item.get("y"), item.get("z")]
            try:
                spawns.append(_finite((float(item[0]), float(item[1]), float(item[2])), repr(item)))
            except (TypeError, ValueError, IndexError):
                raise RunFailed(f"spawn {item!r} is not three numbers") from None
        return spawns
    spawns = []
    for chunk in text.split(";"):
        if not chunk.strip():
            continue
        parts = chunk.split(",")
        try:
            x, y, z = (float(part) for part in parts)
        except ValueError:
            raise RunFailed(f"spawn {chunk!r} must be x,y,z") from None
        spawns.append(_finite((x, y, z), repr(chunk)))
    return spawns


def navmesh_stats(dump: dict, *, max_slope: float, agent_height: float, spawns: list[Vec]) -> dict:
    points = _points(dump.get("nav_vertices") or [])
    polygons = [list(map(int, polygon)) for polygon in (dump.get("polygons") or []) if len(polygon) >= 3]
    areas = [polygon_area(points, polygon) for polygon in polygons]
    island_of = islands(points, polygons) if polygons else []
    island_area: dict[int, float] = {}
    island_centre: dict[int, list[float]] = {}
    for index, island in enumerate(island_of):
        island_area[island] = island_area.get(island, 0.0) + areas[index]
        c = _centre(points, polygons[index])
        acc = island_centre.setdefault(island, [0.0, 0.0, 0.0, 0.0])
        acc[0] += c[0] * areas[index]
        acc[1] += c[1] * areas[index]
        acc[2] += c[2] * areas[index]
        acc[3] += areas[index]
    total = sum(areas)
    ranked = sorted(island_area, key=lambda i: island_area[i], reverse=True)
    main = ranked[0] if ranked else -1
    centres = {i: [round(v / acc[3], 2) if acc[3] else 0.0 for v in acc[:3]] for i, acc in island_centre.items()}
    floor = walkable_source_area(dump.get("source_vertices") or [], dump.get("source_indices") or [], max_slope)
    spawn_rows = []
    for spawn in spawns:
        polygon, distance = locate(spawn, points, polygons, agent_height) if polygons else (-1, math.inf)
        island = island_of[polygon] if polygon >= 0 else -1
        spawn_rows.append({"point": list(spawn), "distance": round(distance, 3) if math.isfinite(distance) else None,
                           "island": island, "main_island": island == main and island >= 0})
    return {
        "polygons": len(polygons),
        "area": round(total, 3),
        "walkable_floor_area": round(floor, 3),
        "coverage": round(100.0 * total / floor, 1) if floor > 0 else None,
        "islands": len(ranked),
        "island_areas": [round(island_area[i], 3) for i in ranked],
        "island_centres": [centres[i] for i in ranked],
        "largest_share": round(100.0 * island_area[main] / total, 1) if total > 0 else 0.0,
        "spawns": spawn_rows,
    }


def navmesh_verdict(stats: dict, *, min_coverage: float, min_connected: float, tolerance: float,
                    bake: dict | None = None) -> list[dict]:
    """Checks from navmesh_stats. Pure, so it is unit-tested."""
    bake = bake or {}
    checks = []
    if not stats["polygons"]:
        checks.append({"id": "NAV-BAKE", "status": "FAIL",
                       "detail": "the bake produced no walkable polygon: no floor wide enough for the agent, or no "
                                 "mesh/static collider Godot could parse"})
        return checks
    checks.append({"id": "NAV-BAKE", "status": "PASS",
                   "detail": f"{stats['polygons']} polygon(s), {stats['area']:.1f} m2 walkable"
                             + (f", baked in {bake['bake_ms']} ms" if bake.get("bake_ms") is not None else "")
                             + (f" ({bake['engine']} {bake.get('engine_version')})" if bake.get("engine") else "")})
    coverage = stats.get("coverage")
    if coverage is None:
        checks.append({"id": "NAV-COVERAGE", "status": "WARNING",
                       "detail": "no source triangle is flat enough to walk on, so coverage is not measured"})
    else:
        low = min_coverage > 0 and coverage < min_coverage
        checks.append({"id": "NAV-COVERAGE", "status": "WARNING" if low else "PASS",
                       "detail": f"navmesh covers {coverage:.1f}% of the {stats['walkable_floor_area']:.1f} m2 of floor no "
                                 "steeper than max_slope (the agent radius keeps it off walls and edges)"
                                 + (f"; below min_coverage {min_coverage:g}%" if low else "")})
    share = stats["largest_share"]
    if stats["islands"] <= 1 or share >= min_connected:
        checks.append({"id": "NAV-CONNECTED", "status": "PASS",
                       "detail": f"{stats['islands']} island(s); the largest holds {share:.1f}% of the walkable area"})
    else:
        strays = "; ".join(f"{area:.1f} m2 at {centre}" for area, centre in
                           list(zip(stats["island_areas"], stats["island_centres"]))[1:6])
        checks.append({"id": "NAV-CONNECTED", "status": "WARNING",
                       "detail": f"{stats['islands']} islands; the largest holds only {share:.1f}% (min_connected "
                                 f"{min_connected:g}%); unreachable from it: {strays}. A stray island is a gap wider "
                                 "than max_climb, a prop top, or a floor hidden inside a closed mesh (Recast walks it): "
                                 "bridge it, remove the hidden floor, or exclude the prop from the bake"})
    for row in stats.get("spawns") or []:
        point = ", ".join(f"{v:g}" for v in row["point"])
        distance = row.get("distance")
        if distance is None or distance > tolerance:
            checks.append({"id": "NAV-SPAWN", "status": "FAIL",
                           "detail": f"spawn ({point}) is off the navmesh"
                                     + (f" ({distance:.2f} m from the nearest polygon)" if distance is not None else "")})
        elif not row.get("main_island"):
            checks.append({"id": "NAV-SPAWN", "status": "FAIL",
                           "detail": f"spawn ({point}) is on island {row['island']}, not the main walkable area: an agent "
                                     "there cannot reach the rest of the level"})
        else:
            checks.append({"id": "NAV-SPAWN", "status": "PASS",
                           "detail": f"spawn ({point}) is on the main walkable area ({distance:.2f} m from it)"})
    return checks


PALETTE = ("#4caf50", "#f44336", "#2196f3", "#ffc107", "#9c27b0", "#00bcd4")


def island_map(dump: dict, out_path: Path, size: int = 768) -> Path | None:
    """Top-down SVG of the navmesh (x right, z down), one colour per island, the main
    island green; spawn points as crosses (white on the main island, black otherwise)."""
    points = _points(dump.get("nav_vertices") or [])
    polygons = [list(map(int, p)) for p in (dump.get("polygons") or []) if len(p) >= 3]
    if not polygons:
        return None
    island_of = islands(points, polygons)
    areas: dict[int, float] = {}
    for polygon, island in zip(polygons, island_of):
        areas[island] = areas.get(island, 0.0) + polygon_area(points, polygon)
    rank = {island: order for order, island in enumerate(sorted(areas, key=lambda i: areas[i], reverse=True))}
    spawns = dump.get("spawns") or []
    xs = [p[0] for p in points] + [s["point"][0] for s in spawns]
    zs = [p[2] for p in points] + [s["point"][2] for s in spawns]
    span = max(max(xs) - min(xs), max(zs) - min(zs), 1e-6)
    scale = (size - 32) / span

    def px(x: float, z: float) -> str:
        return f"{16 + (x - min(xs)) * scale:.1f},{16 + (z - min(zs)) * scale:.1f}"

    shapes = []
    for polygon, island in zip(polygons, island_of):
        fill = PALETTE[rank[island] % len(PALETTE)]
        shapes.append(f'<polygon points="{" ".join(px(points[i][0], points[i][2]) for i in polygon)}" '
                      f'fill="{fill}" stroke="#111" stroke-width="0.5"/>')
    for spawn in spawns:
        x, _, z = spawn["point"]
        cx, cz = (float(v) for v in px(x, z).split(","))
        colour = "#fff" if spawn.get("main_island") else "#000"
        shapes.append(f'<path d="M{cx - 6:.1f},{cz - 6:.1f}L{cx + 6:.1f},{cz + 6:.1f}M{cx - 6:.1f},{cz + 6:.1f}'
                      f'L{cx + 6:.1f},{cz - 6:.1f}" stroke="{colour}" stroke-width="2.5"/>')
    out_path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
                        f'viewBox="0 0 {size} {size}"><rect width="100%" height="100%" fill="#181818"/>'
                        + "".join(shapes) + "</svg>\n", encoding="utf-8")
    return out_path

def _godot_navmesh(ctx: Context) -> dict:
    provider = _provider(ctx, "godot")
    source = Path(ctx.mesh())
    params = ctx.params
    agent_radius = _num_param(params, "agent_radius", 0.5, 0.0, 100_000.0)
    agent_height = _num_param(params, "agent_height", 1.8, 0.001, 100_000.0)
    max_slope = _num_param(params, "max_slope", 45.0, 0.0, 89.0)
    max_climb = _num_param(params, "max_climb", 0.25, 0.0, 100_000.0)
    cell_size = _num_param(params, "cell_size", 0.25, 0.001, 100_000.0)
    cell_height = _num_param(params, "cell_height", 0.25, 0.001, 100_000.0)
    min_coverage = _num_param(params, "min_coverage", 0.0, 0.0, 100.0)
    min_connected = _num_param(params, "min_connected", 95.0, 0.0, 100.0)
    text = str(params.get("spawns") or "")
    if "spawns" in ctx.copied:
        text = Path(ctx.copied["spawns"]).read_text(encoding="utf-8")
    spawns = parse_spawns(text, from_file="spawns" in ctx.copied)
    save = str(params.get("save_navmesh") or "false").lower() in ("1", "true", "yes", "on")
    base = _base(source)
    dump_path = ctx.asset.path("outputs", f"{base}-navmesh-polygons.json")
    dump_path.parent.mkdir(parents=True, exist_ok=True)
    saved = ctx.asset.path("outputs", f"{base}-navmesh.tres") if save else None
    try:
        bake = adapters.godot_navmesh_bake(provider, source, dump_path, agent_radius=agent_radius,
                                           agent_height=agent_height, max_slope=max_slope, max_climb=max_climb,
                                           cell_size=cell_size, cell_height=cell_height, save_to=saved,
                                           timeout=float(params.get("timeout") or 300))
    except AdapterError as exc:
        raise RunFailed(str(exc)) from exc
    try:
        dump = json.loads(dump_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RunFailed(f"Godot baked but its polygon dump is unreadable: {exc}") from exc
    stats = navmesh_stats(dump, max_slope=max_slope, agent_height=agent_height, spawns=spawns)
    report = {"params": {"agent_radius": agent_radius, "agent_height": agent_height, "max_slope": max_slope,
                         "max_climb": max_climb, "cell_size": cell_size, "cell_height": cell_height},
              "bake": bake, **stats}
    ctx.outputs["navmesh"] = report
    ctx.report(f"{base}-navmesh.json", report)
    ctx.artifact(dump_path, "report", "navmesh polygons")
    picture = island_map({**dump, "spawns": stats["spawns"]}, ctx.asset.path("outputs", f"{base}-navmesh-islands.svg"))
    if picture:
        ctx.artifact(picture, "preview", "navmesh islands (top view)")
    if saved and saved.is_file():
        ctx.artifact(saved, "navmesh", "Godot NavigationMesh")
    checks = navmesh_verdict(stats, min_coverage=min_coverage, min_connected=min_connected,
                             tolerance=max(cell_size * 2, agent_radius), bake=bake)
    if saved:
        reloaded = int(bake.get("reloaded_polygons") or 0)
        checks.append({"id": "NAV-SAVED", "status": "PASS" if reloaded == stats["polygons"] and reloaded else "FAIL",
                       "detail": f"{saved.name} reloads in a second Godot run with {reloaded} polygon(s)"})
    for check in checks:
        ctx.validation.append({"artifact": source.name, **check})
    status = _worst(check["status"] for check in checks)
    failed = [check["id"] for check in checks if check["status"] == "FAIL"]
    return {"status": status,
            "detail": f"{stats['polygons']} polygon(s), {stats['area']:.1f} m2, {stats['islands']} island(s)"
                      + (f", {len(spawns)} spawn(s)" if spawns else "")
                      + (f"; FAIL: {', '.join(sorted(set(failed)))} (see the validation list)" if failed else "")}
