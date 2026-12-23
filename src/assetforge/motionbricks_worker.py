"""Runs inside the MotionBricks runtime: poses from SOMA BVH clips in, one finished SOMA BVH clip out.

    python motionbricks_worker.py REQUEST.json RESULT.json

MotionBricks is a real-time runtime with viewers and no file writer. This worker is the missing piece: it reads
clips, asks the model for the motion between poses, places each piece on the ground and writes a BVH with the
source clip's own hierarchy, which motion-retarget reads like any other clip.

The model works in SOMA space: metres, Y up, 30 Hz, transforms as [x, y, z, qx, qy, qz, qw].
Only this file imports numpy, warp and motionbricks; AssetForge itself never does.
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import numpy as np

RATE = 30.0
CONTEXT = 4  # poses the model reads before a gap, and at most after it
SLOW = 0.25  # m/s; below it a character stands, and where it faces counts instead of where it drifts


# -- quaternions (xyzw) and ground placement ------------------------------------------------------------

def qmul(a, b):
    ax, ay, az, aw = np.moveaxis(np.asarray(a, float), -1, 0)
    bx, by, bz, bw = np.moveaxis(np.asarray(b, float), -1, 0)
    return np.stack([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz], axis=-1)


def qrot(q, v):
    q, v = np.asarray(q, float), np.asarray(v, float)
    t = 2.0 * np.cross(q[..., :3], v)
    return v + q[..., 3:4] * t + np.cross(q[..., :3], t)


def qconj(q):
    return np.asarray(q, float) * np.array([-1.0, -1.0, -1.0, 1.0])


def slerp(a, b, w):
    dot = np.sum(a * b, axis=-1, keepdims=True)
    b = np.where(dot < 0, -b, b)
    angle = np.arccos(np.clip(np.abs(dot), 0.0, 1.0))
    sine = np.sin(angle)
    near = sine < 1e-6
    safe = np.where(near, 1.0, sine)
    out = np.where(near, a * (1 - w) + b * w, (np.sin((1 - w) * angle) * a + np.sin(w * angle) * b) / safe)
    return out / np.linalg.norm(out, axis=-1, keepdims=True)


def spin(a, b):
    """The turn from a to b in a's own frame, as a rotation vector."""
    q = qmul(qconj(a), b)
    q = np.where(q[..., 3:4] < 0, -q, q)
    length = np.linalg.norm(q[..., :3], axis=-1, keepdims=True)
    return q[..., :3] * np.where(length < 1e-9, 2.0, 2 * np.arctan2(length, q[..., 3:4]) / np.maximum(length, 1e-9))


def turned(q, vector):
    angle = np.linalg.norm(vector, axis=-1, keepdims=True)
    half = np.where(angle < 1e-9, 0.5, np.sin(angle / 2) / np.maximum(angle, 1e-9))
    return qmul(q, np.concatenate([vector * half, np.cos(angle / 2)], axis=-1))


def match_speed(poses, before, after, upper):
    """Let the `upper` joints leave with the speed of `before` and arrive with the speed of `after`.

    The model meets the poses on both sides, not always their speed, which shows as a twitch in the hands. The difference
    fades out over up to ten frames; the end poses stay as they are. Hips and legs stay the model's own: blending them
    made planted feet slide twice as fast."""
    reach = min(10, (len(poses) - 1) // 2)
    if reach < 3:
        return poses
    k = np.arange(1, reach)
    fade = (k * (1 - k / reach) ** 2 / (1 - 1 / reach) ** 2)[:, None, None] * upper[:, None]
    out = poses.copy()
    if len(before) > 1:
        gap = spin(before[-2, :, 3:], before[-1, :, 3:]) - spin(poses[0, :, 3:], poses[1, :, 3:])
        out[k, :, 3:] = turned(out[k, :, 3:], fade * gap)
    if len(after) > 1:
        gap = spin(after[1, :, 3:], after[0, :, 3:]) - spin(poses[-1, :, 3:], poses[-2, :, 3:])
        out[-1 - k, :, 3:] = turned(out[-1 - k, :, 3:], fade * gap)
    return out


def yaw_quat(yaw):
    return np.array([0.0, math.sin(yaw / 2), 0.0, math.cos(yaw / 2)])


def turn(vector, yaw):
    return qrot(yaw_quat(yaw), np.asarray(vector, float))


def angle_between(a, b):
    return (b - a + math.pi) % (2 * math.pi) - math.pi


def place(poses, pivot, yaw, ground):
    """Turn poses about the vertical through `pivot` and carry that point to `ground` (both x, z)."""
    out = np.array(poses, float)
    root = out[..., 0, :3] - np.array([pivot[0], 0.0, pivot[1]])
    out[..., 0, :3] = turn(root, yaw) + np.array([ground[0], 0.0, ground[1]])
    out[..., 0, 3:] = qmul(np.broadcast_to(yaw_quat(yaw), out[..., 0, 3:].shape), out[..., 0, 3:])
    return out


# -- clips ----------------------------------------------------------------------------------------------

class Clip:
    """A SOMA BVH resampled to 30 Hz, with whatever stands above Hips folded into Hips."""

    def __init__(self, path: str, wanted: list[str]):
        from motionbricks.io.bvh import load_bvh

        source = load_bvh(path)
        names, parents = source.skeleton.joint_names, [source.skeleton.joint_parent(i) for i in range(source.skeleton.num_joints)]
        missing = [name for name in wanted if name not in names]
        if missing:
            raise SystemExit(f"{Path(path).name} is not on the SOMA skeleton: it has no {', '.join(missing[:6])}"
                             f"{' ...' if len(missing) > 6 else ''}. motion-generate writes SOMA clips; another rig's clip "
                             "has to be retargeted to SOMA first")
        hips = names.index("Hips")
        raw = source.poses.numpy().astype(float)
        above, joint = [], parents[hips]
        while joint >= 0:
            above.append(joint)
            joint = parents[joint]
        for joint in above:
            position = raw[:, joint, :3] + qrot(raw[:, joint, 3:], raw[:, hips, :3])
            raw[:, hips, 3:] = qmul(raw[:, joint, 3:], raw[:, hips, 3:])
            raw[:, hips, :3] = position
        keep = [index for index in range(len(names)) if index not in above]
        if keep[0] != hips:
            raise SystemExit(f"{Path(path).name}: Hips must be the first joint under the root")
        self.path = path
        self.names = [names[index] for index in keep]
        self.parents = [keep.index(parents[index]) if parents[index] in keep else -1 for index in keep]
        rest = source.skeleton.reference_local_transforms.numpy().astype(float)
        self.rest = rest[keep]
        self.rate, frames = float(source.sample_rate), raw[:, keep]
        self.seconds = (len(frames) - 1) / self.rate
        count = max(1, int(math.floor(self.seconds * RATE + 1e-6)) + 1)
        at = np.minimum(np.arange(count) * self.rate / RATE, len(frames) - 1)
        low = np.floor(at + 1e-9).astype(int)
        high = np.minimum(low + 1, len(frames) - 1)
        blend = (at - low)[:, None, None].clip(0, 1)
        self.poses = np.concatenate([frames[low, :, :3] * (1 - blend) + frames[high, :, :3] * blend,
                                     slerp(frames[low, :, 3:], frames[high, :, 3:], blend)], axis=-1)

    def cut(self, start, end):
        first = min(max(int(round((start or 0.0) * RATE)), 0), len(self.poses) - 1)
        last = len(self.poses) - 1 if end is None else min(int(round(end * RATE)), len(self.poses) - 1)
        if last - first + 1 < CONTEXT:
            raise SystemExit(f"{Path(self.path).name}: {start or 0:g}-{'end' if end is None else format(end, 'g')} s holds "
                             f"{max(0, last - first + 1)} frame(s) at 30 fps; at least {CONTEXT} are needed "
                             f"(the clip lasts {self.seconds:.2f} s)")
        return self.poses[first:last + 1]


def world(poses, parents):
    """Joint positions of poses shaped [frames, joints, 7]."""
    positions, rotations = np.empty(poses.shape[:2] + (3,)), np.empty(poses.shape[:2] + (4,))
    for joint, parent in enumerate(parents):
        if parent < 0:
            positions[:, joint], rotations[:, joint] = poses[:, joint, :3], poses[:, joint, 3:]
        else:
            positions[:, joint] = positions[:, parent] + qrot(rotations[:, parent], poses[:, joint, :3])
            rotations[:, joint] = qmul(rotations[:, parent], poses[:, joint, 3:])
    return positions


def ground(pose):
    return np.array([pose[0, 0], pose[0, 2]])


class Body:
    """Where a character faces and moves, read from its poses."""

    def __init__(self, clip: Clip):
        self.parents = clip.parents
        self.left, self.right = clip.names.index("LeftLeg"), clip.names.index("RightLeg")

    def facing(self, pose) -> float:
        joints = world(pose[None], self.parents)[0]
        side = joints[self.left] - joints[self.right]
        forward = np.cross(side, [0.0, 1.0, 0.0])
        return math.atan2(forward[0], forward[2])

    @staticmethod
    def velocity(poses) -> np.ndarray:
        """Ground velocity in m/s over up to a third of a second."""
        return (ground(poses[-1]) - ground(poses[0])) * RATE / max(1, len(poses) - 1)

    def heading(self, poses, pose) -> float:
        """The travel direction when it moves, else where it faces."""
        speed = self.velocity(poses)
        return math.atan2(speed[0], speed[1]) if np.linalg.norm(speed) > SLOW else self.facing(pose)


# -- the model ------------------------------------------------------------------------------------------

class Model:
    def __init__(self, clip: Clip, request: dict):
        import warp as wp
        from motionbricks.animation.skeleton import Skeleton
        from motionbricks.model import contract
        from motionbricks.model.soma.contract import SOMA_N1_FP32_ONNX_PATH
        from motionbricks.model.soma.engine import MotionBricksSOMAEngine

        self.wp = wp
        wp.init()
        wp.set_device(request.get("device") or "cuda:0")
        self.least, self.most = contract.MODEL_MIN_TOKEN_COUNT, contract.MODEL_MAX_TOKEN_COUNT
        self.names = clip.names
        self.known = np.isin(clip.names, wanted_joints())
        legs = {clip.names.index("LeftLeg"), clip.names.index("RightLeg")}
        for joint, parent in enumerate(clip.parents):
            if parent in legs:
                legs.add(joint)
        self.upper = np.array([joint not in legs and parent >= 0 for joint, parent in enumerate(clip.parents)])
        self.skeleton = Skeleton(clip.names, clip.parents, clip.rest.astype(np.float32))
        self.engine = MotionBricksSOMAEngine(SOMA_N1_FP32_ONNX_PATH, cache_dir=request["cache"])
        self.context = self.engine.create_input(self.skeleton)
        self.target = self.engine.create_input(self.skeleton)
        self.output = self.engine.create_output(self.skeleton)
        self.calls = 0

    def tokens(self, seconds) -> tuple[int, ...]:
        """The token count that lasts `seconds`; every count the model has when None."""
        if seconds is None:
            return tuple(range(self.least, self.most + 1))
        count = round((seconds * RATE + 7) / 4)
        if not self.least <= count <= self.most:
            raise SystemExit(f"one gap lasts {self.length(self.least):.2f} to {self.length(self.most):.2f} s with this model, not "
                             f"{seconds:g} s; for a longer one put a pose in between (mode=keys)")
        return (count,)

    @staticmethod
    def length(tokens: int) -> float:
        return (4 * tokens - 7) / RATE

    def fill(self, before, after, tokens):
        """Frames from the last pose of `before` to the first pose of `after`, both included."""
        from motionbricks.model.config import MotionBricksInferenceConfig

        wp, engine = self.wp, self.engine
        with wp.ScopedStream(engine.stream):
            self.context.update_from_poses(wp.array(before[-CONTEXT:].astype(np.float32), dtype=wp.transform), stream=engine.stream)
            self.target.update_from_poses(wp.array(after[:CONTEXT].astype(np.float32), dtype=wp.transform), stream=engine.stream)
            engine.generate_animation(self.context, self.target, self.output,
                                      config=MotionBricksInferenceConfig(allowed_token_counts=tokens))
        frames = self.output.num_frames
        poses = self.output.poses[:frames].numpy().astype(float)
        contacts = self.output.foot_contacts[:frames].numpy().astype(float)
        # The model does not move fingers and end joints: carry them from one side of the gap to the other.
        weight = np.linspace(0.0, 1.0, frames)[:, None, None]
        carried = ~self.known
        first, last = before[-1][None], after[0][None]
        poses[:, carried, :3] = (first[..., :3] * (1 - weight) + last[..., :3] * weight)[:, carried]
        poses[:, carried, 3:] = slerp(np.broadcast_to(first[..., 3:], poses[..., 3:].shape),
                                      np.broadcast_to(last[..., 3:], poses[..., 3:].shape), weight)[:, carried]
        self.calls += 1
        return match_speed(poses, before, after[:CONTEXT], self.upper), contacts


def wanted_joints() -> list[str]:
    from motionbricks.model.soma.contract import SOMA_N1_CONTRACT

    return list(SOMA_N1_CONTRACT.joint_names)


# -- what can be asked for ------------------------------------------------------------------------------

class Take:
    """The clip being built: frames so far, which are generated, and their foot contacts."""

    def __init__(self, frames):
        self.frames = [np.array(frames, float)]
        self.made = [np.zeros(len(frames), bool)]
        self.contacts = [np.zeros((len(frames), 4))]
        self.seams: list[int] = []

    def __len__(self):
        return sum(map(len, self.frames))

    def tail(self):
        return np.concatenate(self.frames)[-CONTEXT:]

    def add(self, frames, contacts=None):
        """Append frames whose first one repeats the current last pose."""
        self.seams.append(len(self) - 1)
        self.frames.append(frames[1:])
        self.made.append(np.full(len(frames) - 1, contacts is not None))
        self.contacts.append(np.zeros((len(frames) - 1, 4)) if contacts is None else contacts[1:])


def bridge(model, body, take, after, seconds, closed=False):
    """Put `after` where the character would be `seconds` later, moving on in the same direction, and fill the gap.
    `closed`: `after` is the clip's own start, so it keeps its direction, and its place when the clip stays put."""
    context = take.tail()
    tokens = model.tokens(seconds)
    length = model.length(tokens[0]) if len(tokens) == 1 else 1.0
    leaving, arriving = context, after[:10]
    yaw = 0.0 if closed else angle_between(body.heading(arriving, after[0]), body.heading(leaving, context[-1]))
    speed_in = np.array([0.0, 0.0, 0.0])
    speed_in[[0, 2]] = body.velocity(arriving)
    pace = (body.velocity(leaving) + turn(speed_in, yaw)[[0, 2]]) / 2
    stays = closed and max(np.linalg.norm(body.velocity(leaving)), np.linalg.norm(body.velocity(arriving))) < SLOW
    after = place(after, ground(after[0]), yaw, ground(after[0]) if stays else ground(context[-1]) + pace * length)
    frames, contacts = model.fill(context, after, tokens)
    take.add(frames, contacts)
    return after


def join(model, body, clips, request):
    take = Take(clips["source"].cut(request.get("start"), request.get("end")))
    after = clips["to"].cut(request.get("to_start"), request.get("to_end"))
    take.add(bridge(model, body, take, after, request.get("seconds")))
    return take


def loop(model, body, clips, request):
    frames = clips["source"].cut(request.get("start"), request.get("end"))
    take = Take(frames)
    bridge(model, body, take, frames, request.get("seconds"), closed=True)
    return take


def pace(gait) -> float:
    """How fast a clip travels, in metres a second."""
    return float(np.linalg.norm(gait[1:, 0, [0, 2]] - gait[:-1, 0, [0, 2]], axis=1).sum()) * RATE / (len(gait) - 1)


def precheck(clips, request) -> None:
    """What only the clips can tell, told before the model loads."""
    if request["mode"] != "keys" and pace(clips["source"].cut(request.get("start"), request.get("end"))) < 0.1 and request["mode"] == "path":
        raise SystemExit("the source clip stands still: path needs a walking, jogging or running clip")


def path(model, body, clips, request):
    """Walk the clip's gait along points on the ground (x, z in metres)."""
    points = np.array(request["path"], float)
    legs = np.linalg.norm(np.diff(points, axis=0), axis=1)
    if len(points) < 2 or not legs.min() > 0.01:
        raise SystemExit("path needs two or more different points: \"0,0 4,0 4,4\" (x,z in metres)")
    total, stops = legs.sum(), np.concatenate([[0.0], np.cumsum(legs)])

    def at(distance):
        leg = min(int(np.searchsorted(stops, distance, side="right")) - 1, len(legs) - 1)
        way = (points[leg + 1] - points[leg]) / legs[leg]
        return points[leg] + way * (distance - stops[leg]), math.atan2(way[0], way[1])

    gait = clips["source"].cut(request.get("start"), request.get("end"))
    own = pace(gait)
    speed = request.get("speed") or own
    tokens = model.tokens(request.get("seconds") or 1.1)
    step = int(4 * tokens[0] - 7)

    def poses_at(clock, distance):
        """Four gait poses starting at frame `clock` of the clip, set down on the path at `distance`."""
        first = int(clock) % (len(gait) - CONTEXT + 1)
        window = gait[first:first + CONTEXT]
        around = gait[max(0, first - 5):first + CONTEXT + 5]
        spot, way = at(min(distance, total))
        placed = place(window, ground(window[0]), angle_between(body.heading(around, window[0]), way), spot)
        if speed != own:  # the poses' own travel has to match the pace asked for
            start = ground(placed[0])
            for pose in placed[1:]:
                pose[0, [0, 2]] = start + (ground(pose) - start) * speed / own
        return placed

    take, clock, distance = Take(poses_at(0, 0.0)), CONTEXT - 1, speed * (CONTEXT - 1) / RATE
    while distance < total - 1e-6:
        clock, distance = clock + step, distance + speed * step / RATE
        frames, contacts = model.fill(take.tail(), poses_at(clock, distance), tokens)
        take.add(frames, contacts)
    return take


def keys(model, body, clips, request):
    """The open form: any poses from the clips, anywhere on the ground, any time apart."""
    rows = request["keys"]
    if len(rows) < 2:
        raise SystemExit("keys needs two or more poses")
    take = None
    for number, row in enumerate(rows):
        name = str(row.get("clip") or "source")
        if name not in clips:
            raise SystemExit(f"keys[{number}]: no clip {name!r}; this run has {', '.join(clips)}")
        begin = float(row.get("time") or 0.0)
        until = row.get("until")
        frames = clips[name].cut(begin, begin + (CONTEXT - 1) / RATE if until is None else float(until))
        until_given = until is not None
        if row.get("at") is not None or row.get("facing") is not None:
            yaw = 0.0 if row.get("facing") is None else angle_between(body.facing(frames[0]), math.radians(float(row["facing"])))
            frames = place(frames, ground(frames[0]), yaw, ground(frames[0]) if row.get("at") is None else row["at"])
            if take is None:
                take = Take(frames)
                continue
            count = int(row.get("poses") or CONTEXT)
            made, contacts = model.fill(take.tail(), frames[:max(1, min(count, CONTEXT))], model.tokens(row.get("seconds")))
            take.add(made, contacts)
        elif take is None:
            take = Take(frames)
            continue
        else:
            frames = bridge(model, body, take, frames, row.get("seconds"))
        if until_given or number == len(rows) - 1:
            take.add(frames)
        # otherwise the pose was only passed through: the next gap leaves from what was generated
    return take


# -- measurements and the BVH ----------------------------------------------------------------------------

def jolt(joints):
    """The change of each frame-to-frame step in cm, of the joint where it is largest."""
    return np.linalg.norm(np.diff(joints, n=2, axis=0), axis=2).max(axis=1) * 100


def measure(take, parents, names, closed, own):
    """How far joints jump at the seams compared with the clip's own motion, and how much planted feet slide."""
    frames = np.concatenate(take.frames)
    joints = world(frames, parents)
    cycle = np.concatenate([joints, joints[1:3] + (joints[-1, :1] - joints[0, :1]) * [1, 0, 1]]) if closed else joints
    jerk = jolt(cycle)
    seams = list(take.seams) + ([len(frames) - 1] if closed else [])
    at_seam = [float(jerk[max(0, seam - 1):seam + 1].max()) for seam in seams if len(jerk[max(0, seam - 1):seam + 1])]
    made, contacts = np.concatenate(take.made), np.concatenate(take.contacts)
    feet = [names.index(name) for name in ("LeftFoot", "LeftToeBase", "RightFoot", "RightToeBase")]
    slide = np.linalg.norm(np.diff(joints[:, feet][:, :, [0, 2]], axis=0), axis=2) * RATE * 100
    planted = (np.minimum(contacts[1:], contacts[:-1]) > 0.5) & made[1:, None] & made[:-1, None]
    return {
        "frames": len(frames), "seconds": round((len(frames) - 1) / RATE, 3), "generated_frames": int(made.sum()),
        "seam_jump_cm": round(max(at_seam, default=0.0), 3), "clip_jump_cm": round(own, 3),
        "largest_jump_cm": round(float(jerk.max()), 3),
        "planted_foot_slide_cm_s": round(float(slide[planted].mean()), 2) if planted.any() else None,
        "travel_m": round(float(np.linalg.norm(ground(frames[-1]) - ground(frames[0]))), 3),
        "path_m": round(float(np.linalg.norm(np.diff(frames[:, 0, [0, 2]], axis=0), axis=1).sum()), 3),
        "generated": ranges(made), "end_xz": [round(float(value), 3) for value in ground(frames[-1])],
    }


def ranges(flags) -> list[list[int]]:
    """[first, last] of every run of true flags."""
    edges = np.flatnonzero(np.diff(np.concatenate([[False], flags, [False]]).astype(int)))
    return [[int(first), int(last) - 1] for first, last in zip(edges[::2], edges[1::2])]


def euler_columns(quats, order):
    """Angles in degrees for intrinsic rotations applied in `order` (three different axes, e.g. "zyx")."""
    i, j, k = ("xyz".index(axis) for axis in order)
    sign = 1.0 if (j - i) % 3 == 1 else -1.0
    unit = np.eye(3)
    columns = [qrot(quats, np.broadcast_to(unit[axis], quats.shape[:-1] + (3,))) for axis in range(3)]
    m = np.stack(columns, axis=-1)
    second = np.arcsin(np.clip(sign * m[..., i, k], -1.0, 1.0))
    first = np.arctan2(-sign * m[..., j, k], m[..., k, k])
    third = np.arctan2(-sign * m[..., i, j], m[..., i, i])
    return np.degrees(np.stack([first, second, third], axis=-1))


def write_bvh(source: str, names, frames, out: str):
    """The source file's own hierarchy with new motion: joints above Hips stay at the origin."""
    header, channels, stack, joint, end = [], [], [], None, False
    for line in Path(source).read_text(encoding="utf-8").splitlines():
        words = line.split()
        if words and words[0] == "MOTION":
            break
        header.append(line)
        if not words:
            continue
        if words[0] in ("ROOT", "JOINT"):
            joint = words[1].rsplit(":", 1)[-1]
            stack.append(joint)
        elif words[:2] == ["End", "Site"]:
            end = True
        elif words[0] == "CHANNELS":
            channels.append((joint, [word.lower() for word in words[2:]]))
        elif words[0] == "}":
            if end:
                end = False
            else:
                stack.pop()
    columns = []
    for joint, wanted in channels:
        index = names.index(joint) if joint in names else None
        spin = [word[0] for word in wanted if word.endswith("rotation")]
        angles = None
        if index is not None and len(spin) == 3:
            angles = np.unwrap(euler_columns(frames[:, index, 3:], "".join(spin)), axis=0, period=360.0)
        for word in wanted:
            if index is None:
                columns.append(np.zeros(len(frames)))
            elif word.endswith("position"):
                columns.append(frames[:, index, "xyz".index(word[0])] * 100.0)
            elif angles is None:
                raise SystemExit(f"{joint}: a joint with {len(spin)} rotation channel(s) cannot hold generated motion")
            else:
                columns.append(angles[:, spin.index(word[0])])
    table = np.stack(columns, axis=1)
    with open(out, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(header) + f"\nMOTION\nFrames: {len(frames)}\nFrame Time: {1 / RATE:.8f}\n")
        np.savetxt(handle, table, fmt="%.6f")


MODES = {"join": join, "loop": loop, "path": path, "keys": keys}


def main() -> None:
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    sys.path.insert(0, request["root"])  # the checkout is the package; -I leaves it out
    started = time.time()
    if request["mode"] == "prepare":  # setup: load the model once, so TensorRT builds its plan for this card
        import warp as wp
        from motionbricks.model.soma.contract import SOMA_N1_FP32_ONNX_PATH
        from motionbricks.model.soma.engine import MotionBricksSOMAEngine

        wp.init()
        wp.set_device(request.get("device") or "cuda:0")
        with MotionBricksSOMAEngine(SOMA_N1_FP32_ONNX_PATH, cache_dir=request["cache"]):
            ready = {"gpu": wp.get_device().name, "load_seconds": round(time.time() - started, 1)}
        Path(sys.argv[2]).write_text(json.dumps(ready), encoding="utf-8")
        return
    clips = {name: Clip(file, wanted_joints()) for name, file in request["clips"].items()}
    source = clips["source"]
    for name, clip in clips.items():
        if clip.names != source.names or not np.allclose(clip.rest[1:, :3], source.rest[1:, :3], atol=0.02):
            raise SystemExit(f"clip {name!r} has another skeleton than the source clip (joints or bone lengths differ)")
        clip.poses[:, 1:, :3] = source.rest[1:, :3]  # one body: the source clip's bone lengths
    precheck(clips, request)
    model = Model(source, request)
    ready = time.time()
    take = MODES[request["mode"]](model, Body(source), clips, request)
    frames = np.concatenate(take.frames)
    write_bvh(source.path, source.names, frames, request["out"])
    back = Clip(request["out"], wanted_joints())
    drift = float(np.abs(world(back.poses, back.parents) - world(frames, source.parents)).max()) * 100
    own = max(float(jolt(world(clip.poses, clip.parents)).max()) for clip in clips.values() if len(clip.poses) > 2)
    result = measure(take, source.parents, source.names, request["mode"] == "loop", own)
    result.update({"mode": request["mode"], "generations": model.calls, "readback_error_cm": round(drift, 4),
                   "load_seconds": round(ready - started, 1), "generate_seconds": round(time.time() - ready, 2)})
    Path(sys.argv[2]).write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
