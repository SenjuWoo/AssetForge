"""A BVH motion clip as numbers and as a picture, without Blender.

`read()` parses any BVH; `sheet()` draws it: the body at even moments from the front and the side, and its path on the
ground from above, so whoever judges the clip can see a slide, a snap or a turn the wrong way. Pillow draws the picture.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

LEFT, RIGHT, MIDDLE = (214, 92, 70), (64, 118, 200), (70, 74, 82)
INK, FAINT, PAPER, MADE = (40, 42, 46), (205, 208, 214), (250, 250, 248), (232, 243, 232)


class BvhError(ValueError):
    pass


CHANNELS = tuple(f"{axis}{kind}" for kind in ("position", "rotation") for axis in "xyz")


def _numbers(words: list[str]) -> list[float]:
    values = [float(word) for word in words]
    if not all(map(math.isfinite, values)):
        raise ValueError("a value is not a finite number")
    return values


def seconds(clip: dict) -> float:
    return (len(clip["frames"]) - 1) * clip["frame_time"]


def read(path: Path) -> dict:
    """{joints: [{name, parent, offset, channels, first}], end: {joint: offset}, frames: [[...]], frame_time}."""
    joints: list[dict] = []
    ends: dict[int, tuple] = {}
    stack: list[int] = []
    in_end, columns = False, 0
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                words = line.split()
                if not words:
                    continue
                if words[0] in ("ROOT", "JOINT"):
                    joints.append({"name": words[1].rsplit(":", 1)[-1] if len(words) > 1 else f"joint{len(joints)}",
                                   "parent": stack[-1] if stack else -1, "offset": (0.0, 0.0, 0.0), "channels": [], "first": 0})
                    stack.append(len(joints) - 1)
                elif words[0] == "End":
                    in_end = True
                elif words[0] == "OFFSET":
                    offset = tuple(_numbers(words[1:4]))
                    if len(offset) != 3:
                        raise ValueError("an OFFSET has fewer than three numbers")
                    if in_end:
                        ends[stack[-1]] = offset
                    else:
                        joints[-1]["offset"] = offset
                elif words[0] == "CHANNELS":
                    if any(word.lower() not in CHANNELS for word in words[2:]):
                        raise ValueError(f"unknown channels: {' '.join(words[2:])[:80]}")
                    joints[stack[-1]].update(channels=[word.lower() for word in words[2:]], first=columns)
                    columns += len(words) - 2
                elif words[0] == "}":
                    if in_end:
                        in_end = False
                    else:
                        stack.pop()
                elif words[0] == "MOTION":
                    break
            count = int(_numbers(next(handle).split()[-1:])[0])
            step = _numbers(next(handle).split()[-1:])[0]
            frames = [_numbers(line.split()) for line in handle if line.strip()]
    except (OSError, ValueError, IndexError, StopIteration) as exc:
        raise BvhError(f"{Path(path).name} is not a readable BVH: {exc}") from exc
    if not joints or not frames:
        raise BvhError(f"{Path(path).name} holds no joints or no frames")
    if any(len(row) != columns for row in frames):
        raise BvhError(f"{Path(path).name}: a frame has another number of values than its {columns} channels")
    if count > len(frames):
        raise BvhError(f"{Path(path).name} is cut short: it holds {len(frames)} of the {count} frames it names")
    return {"joints": joints, "ends": ends, "frames": frames[:count] if count > 0 else frames, "frame_time": step if step > 0 else 1 / 30}


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _apply(m, v):
    return tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))


def _turn(axis: str, degrees: float):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return {"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]], "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[axis]


def positions(clip: dict, frame: int, only: int | None = None) -> tuple[list, dict]:
    """World positions of every joint (up to index `only`) and of the end sites at one frame."""
    row, place, turn = clip["frames"][frame], [], []
    for index, joint in enumerate(clip["joints"]):
        if only is not None and index > only:
            break
        offset, spin = list(joint["offset"]), [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        for number, channel in enumerate(joint["channels"]):
            value = row[joint["first"] + number]
            if channel.endswith("position"):
                offset["xyz".index(channel[0])] = value
            elif channel.endswith("rotation"):
                spin = _mul(spin, _turn(channel[0], value))
        parent = joint["parent"]
        if parent < 0:
            place.append(tuple(offset))
            turn.append(spin)
        else:
            moved = _apply(turn[parent], offset)
            place.append(tuple(place[parent][axis] + moved[axis] for axis in range(3)))
            turn.append(_mul(turn[parent], spin))
    ends = {} if only is not None else {
        joint: tuple(place[joint][axis] + _apply(turn[joint], offset)[axis] for axis in range(3)) for joint, offset in clip["ends"].items()}
    return place, ends


def _side(name: str) -> tuple:
    if re.search(r"left|(^|[._\- ])l([._\- ]|$)", name, re.I):
        return LEFT
    return RIGHT if re.search(r"right|(^|[._\- ])r([._\- ]|$)", name, re.I) else MIDDLE


def sheet(path: Path, out: Path, poses: int = 16, made: list | None = None, width: int = 1568) -> dict:
    """Draw the clip. `made` lists (first, last) frame ranges that were generated; their moments are tinted."""
    from PIL import Image, ImageDraw

    clip = read(path)
    count, step = len(clip["frames"]), clip["frame_time"]
    poses = max(2, min(poses, count)) if count > 1 else 1
    picks = [round(index * (count - 1) / max(1, poses - 1)) for index in range(poses)]
    posed = [positions(clip, frame) for frame in picks]
    hips = next((index for index, joint in enumerate(clip["joints"]) if re.search("hip|pelvis", joint["name"], re.I)), 0)
    # A root above the hips stays at the origin while the body walks away from it: it is not part of the picture.
    above_hips, joint = set(), clip["joints"][hips]["parent"]
    while joint >= 0:
        above_hips.add(joint)
        joint = clip["joints"][joint]["parent"]
    body = [number for number in range(len(clip["joints"])) if number not in above_hips]
    first = [posed[0][0][number] for number in body]
    spread = [max(point[axis] for point in first) - min(point[axis] for point in first) for axis in range(3)]
    up = 1 if spread[1] >= 0.6 * spread[2] else 2  # BVH is Y up by custom; some tools write Z up
    across, depth = 0, 3 - up
    everything = [point for joints, ends in posed for point in (*(joints[number] for number in body), *ends.values())]
    floor = min(point[up] for point in everything)
    height = max(1e-6, max(point[up] for point in everything) - floor)
    reach = max(max(abs(point[axis] - joints[hips][axis]) for axis in (across, depth))
                for joints, ends in posed for point in (*(joints[number] for number in body), *ends.values()))
    columns = min(8, poses)
    rows = math.ceil(poses / columns)
    cell = width / columns
    scale = min((cell * 0.94) / (2 * max(reach, 1e-6)), cell * 1.5 / height)
    tall = height * scale + 26
    head, plan_height = 30, 360
    picture = Image.new("RGB", (width, round(head + rows * 2 * tall + plan_height + 30)), PAPER)
    draw = ImageDraw.Draw(picture)

    def generated(frame: int) -> bool:
        return any(first <= frame <= last for first, last in made or [])

    draw.text((8, 8), f"{Path(path).name}: {count} frames, {(count - 1) * step:.2f} s at {1 / step:.0f} fps.  Upper row front, lower row side.  "
              "Red left, blue right." + ("  Green moments were generated." if made else ""), fill=INK)
    for index, (frame, (joints, ends)) in enumerate(zip(picks, posed)):
        column, line = index % columns, index // columns
        for view, axis in enumerate((across, depth)):
            left, top = column * cell, head + (line * 2 + view) * tall
            base = top + tall - 14
            if generated(frame):
                draw.rectangle((left + 1, top, left + cell - 2, base + 12), fill=MADE)
            draw.line((left + 2, base, left + cell - 3, base), fill=FAINT)
            middle = left + cell / 2

            def at(point, axis=axis, middle=middle, base=base, centre=joints[hips]):
                return middle + (point[axis] - centre[axis]) * scale, base - (point[up] - floor) * scale

            bones = [(joints[clip["joints"][number]["parent"]], joints[number], clip["joints"][number]["name"])
                     for number in body if number != hips and clip["joints"][number]["parent"] >= 0]
            bones += [(joints[number], point, clip["joints"][number]["name"]) for number, point in ends.items()]
            for start, end, name in bones:
                draw.line((*at(start), *at(end)), fill=_side(name), width=2)
            if view == 0:
                draw.text((left + 4, top + 2), f"{frame * step:.2f} s", fill=INK)
    # The path on the ground from above.
    top = head + rows * 2 * tall + 6
    every = range(0, count, max(1, count // 600))
    way = [positions(clip, frame, only=hips)[0][hips] for frame in every]
    feet = [index for index, joint in enumerate(clip["joints"]) if re.search(r"foot|ankle", joint["name"], re.I)][:2]
    marks = [(joints[foot], clip["joints"][foot]["name"]) for joints, _ends in posed for foot in feet]
    points = [*way, *(mark for mark, _name in marks)]
    low = [min(point[axis] for point in points) for axis in (across, depth)]
    size = max(1e-6, *(max(point[axis] for point in points) - least for axis, least in zip((across, depth), low)))
    ratio = (plan_height - 40) / size

    def above(point):
        return 24 + (point[across] - low[0]) * ratio, top + plan_height - 12 - (point[depth] - low[1]) * ratio

    draw.text((8, top), "Path on the ground from above, start at the ring; feet at the moments shown.", fill=INK)
    for frame, start, end in zip(every, way, way[1:]):
        draw.line((*above(start), *above(end)), fill=(60, 150, 80) if generated(frame) else INK, width=2)
    x, y = above(way[0])
    draw.ellipse((x - 5, y - 5, x + 5, y + 5), outline=INK, width=2)
    for mark, name in marks:
        x, y = above(mark)
        draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill=_side(name))
    out.parent.mkdir(parents=True, exist_ok=True)
    picture.save(out)
    travel = [way[-1][axis] - way[0][axis] for axis in (across, depth)]
    return {"frames": count, "seconds": round((count - 1) * step, 3), "fps": round(1 / step, 3), "poses": poses,
            "travel": round(math.hypot(*travel), 3), "up": "xyz"[up], "picture": str(out)}
