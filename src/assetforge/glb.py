"""GLB inspection and structural validation using only the standard library.

The GLB container is simple: a 12-byte header and JSON/BIN chunks. Reading it
directly keeps the core dependency-free; official Khronos validation remains a
separate optional provider because this module checks structure, not conformance.
"""

from __future__ import annotations

import base64
import hashlib
import io
import itertools
import json
import math
import os
import re
import struct
from pathlib import Path
from urllib.parse import unquote

from .util import _replace, human_bytes

# Extensions GLB-011 does not warn about when they are *required*: every
# Khronos-ratified KHR_ extension plus the multi-vendor EXT_ ones in the
# registry (github.com/KhronosGroup/glTF/tree/main/extensions, checked
# 2026-12). A required extension outside this set is one a target engine is
# unlikely to load; GLB-011 names it. Whether a given engine ships a decoder
# for a ratified one (Draco, Basis) is the export profile's concern.
KNOWN_EXTENSIONS = frozenset({
    "KHR_animation_pointer", "KHR_draco_mesh_compression", "KHR_gaussian_splatting", "KHR_interactivity",
    "KHR_lights_punctual", "KHR_materials_anisotropy", "KHR_materials_clearcoat", "KHR_materials_diffuse_transmission",
    "KHR_materials_dispersion",
    "KHR_materials_emissive_strength", "KHR_materials_ior", "KHR_materials_iridescence",
    "KHR_materials_retroreflection", "KHR_materials_sheen", "KHR_materials_specular",
    "KHR_materials_transmission", "KHR_materials_unlit", "KHR_materials_variants", "KHR_materials_volume",
    "KHR_mesh_quantization", "KHR_meshopt_compression", "KHR_node_hoverability", "KHR_node_selectability", "KHR_node_visibility",
    "KHR_texture_basisu", "KHR_texture_transform", "KHR_xmp_json_ld",
    "EXT_mesh_gpu_instancing", "EXT_meshopt_compression", "EXT_texture_webp",
})

GLB_MAGIC = 0x46546C67
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942

COMPONENT_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
TYPE_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
INDEX_TYPES = {5121: ("<B", 1), 5123: ("<H", 2), 5125: ("<I", 4)}
DEGENERATE_LIMIT = 300_000


class GlbError(RuntimeError):
    pass


def _parse(path: Path):
    data = Path(path).read_bytes()
    view = memoryview(data)  # chunk slices without copying the BIN chunk
    if len(data) < 12:
        raise GlbError("file is shorter than a GLB header")
    magic, version, declared = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC:
        raise GlbError("not a GLB file (bad magic)")
    if version != 2:
        raise GlbError(f"unsupported GLB container version {version}")
    problems = []
    if declared != len(data):
        problems.append(f"header declares {declared} bytes, file has {len(data)}")
    chunks = []
    offset = 12
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        offset += 8
        payload = view[offset : offset + length]
        if len(payload) != length:
            problems.append(f"chunk at {offset - 8} is truncated")
        chunks.append((kind, payload))
        offset += length
    json_chunk = next((payload for kind, payload in chunks if kind == CHUNK_JSON), None)
    if json_chunk is None:
        raise GlbError("GLB has no JSON chunk")
    try:
        text = bytes(json_chunk).decode("utf-8").rstrip("\x00 \t\r\n")
        doc = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GlbError(f"JSON chunk does not parse: {exc}") from exc
    except RecursionError:
        raise GlbError("JSON chunk nests too deeply to read") from None
    _require_shape(doc)
    bin_chunk = next((payload for kind, payload in chunks if kind == CHUNK_BIN), b"")
    return doc, bin_chunk, {"bytes": len(data), "declared": declared, "problems": problems}


OBJECT_ARRAYS = ("accessors", "animations", "bufferViews", "buffers", "images", "materials", "meshes",
                 "nodes", "samplers", "scenes", "skins", "textures")


def _require_shape(doc) -> None:
    """The readers below index into these arrays; a file whose JSON parses but
    is not shaped like glTF is rejected here, with a reason, instead of
    surfacing later as a Python error."""
    if not isinstance(doc, dict):
        raise GlbError("JSON chunk is not a glTF object")
    for key in OBJECT_ARRAYS:
        value = doc.get(key)
        if value is None and key not in doc:
            continue
        if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
            raise GlbError(f"glTF {key!r} must be an array of objects")
    for index, mesh in enumerate(doc.get("meshes", [])):
        primitives = mesh.get("primitives", [])
        if not isinstance(primitives, list) or any(not isinstance(item, dict) for item in primitives):
            raise GlbError(f"mesh {index} primitives must be an array of objects")
        if any(not isinstance(item.get("attributes", {}), dict) for item in primitives):
            raise GlbError(f"mesh {index} has a primitive whose attributes are not an object")


def _uint(value, default: int | None = 0) -> int | None:
    """A glTF index, offset or count: a non-negative integer, or None.

    JSON integers arrive as int, sometimes as an integral float (3.0). A bool,
    a negative number, a fraction, an infinity or a string is not one; Python
    would otherwise accept -1 as "the last item" or raise on 1e400."""
    if value is None:
        return default
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer() and value >= 0:
        return int(value)
    return None


def _stride(view: dict, element: int) -> int | None:
    """A bufferView's byteStride: absent means tightly packed (`element`);
    present it must be a multiple of 4 from 4 to 252 (glTF 2.0, 3.6.2.4)."""
    value = view.get("byteStride")
    if value is None:
        return element
    stride = _uint(value, None)
    if stride is None or not 4 <= stride <= 252 or stride % 4:
        return None
    return stride


def _layout(doc: dict, accessor: dict, element: int):
    """(view, start, stride, count) of an accessor in buffer 0, every field
    checked: non-negative integer indexes, offsets and count and a valid
    stride. None when any is malformed; the bounds check reports it."""
    view_index = _uint(accessor.get("bufferView"), None)
    views = doc.get("bufferViews") or []
    if view_index is None or view_index >= len(views):
        return None
    view = views[view_index]
    buffer_index = _uint(view.get("buffer"))
    view_offset = _uint(view.get("byteOffset"))
    accessor_offset = _uint(accessor.get("byteOffset"))
    count = _uint(accessor.get("count"))
    stride = _stride(view, element)
    if None in (buffer_index, view_offset, accessor_offset, count, stride):
        return None
    return view, buffer_index, view_offset + accessor_offset, stride, count


def _accessor_count(doc: dict, index) -> int:
    try:
        return int(doc["accessors"][int(index)].get("count", 0))
    except (KeyError, TypeError, ValueError, IndexError):
        return 0


def _primitive_triangles(doc: dict, primitive: dict) -> int:
    mode = primitive.get("mode", 4)
    if mode not in (4, 5, 6):
        return 0  # points and lines draw no triangles
    if primitive.get("indices") is not None:
        count = _accessor_count(doc, primitive["indices"])
    else:
        position = (primitive.get("attributes") or {}).get("POSITION")
        count = _accessor_count(doc, position) if position is not None else 0
    # A strip or a fan of n vertices draws n - 2 triangles.
    return count // 3 if mode == 4 else max(count - 2, 0)


def _bbox(doc: dict):
    low = [float("inf")] * 3
    high = [float("-inf")] * 3
    found = False
    for mesh in doc.get("meshes", []):
        for primitive in mesh.get("primitives", []):
            index = (primitive.get("attributes") or {}).get("POSITION")
            if index is None:
                continue
            try:
                accessor = doc["accessors"][int(index)]
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            minimum, maximum = accessor.get("min"), accessor.get("max")
            if not (isinstance(minimum, list) and isinstance(maximum, list) and len(minimum) >= 3 and len(maximum) >= 3):
                continue
            found = True
            for axis in range(3):
                low[axis] = min(low[axis], float(minimum[axis]))
                high[axis] = max(high[axis], float(maximum[axis]))
    if not found:
        return None
    return {"min": low, "max": high, "size": [round(high[i] - low[i], 6) for i in range(3)]}


def _node_matrix(node: dict) -> list[float]:
    """Column-major 4x4 local matrix of a glTF node (matrix, or T * R * S)."""
    matrix = node.get("matrix")
    if isinstance(matrix, list) and len(matrix) == 16:
        return [float(v) for v in matrix]
    tx, ty, tz = (node.get("translation") or [0, 0, 0])[:3]
    qx, qy, qz, qw = (node.get("rotation") or [0, 0, 0, 1])[:4]
    sx, sy, sz = (node.get("scale") or [1, 1, 1])[:3]
    return [(1 - 2 * (qy * qy + qz * qz)) * sx, (2 * (qx * qy + qz * qw)) * sx, (2 * (qx * qz - qy * qw)) * sx, 0.0,
            (2 * (qx * qy - qz * qw)) * sy, (1 - 2 * (qx * qx + qz * qz)) * sy, (2 * (qy * qz + qx * qw)) * sy, 0.0,
            (2 * (qx * qz + qy * qw)) * sz, (2 * (qy * qz - qx * qw)) * sz, (1 - 2 * (qx * qx + qy * qy)) * sz, 0.0,
            float(tx), float(ty), float(tz), 1.0]


def _mat_mul(a: list[float], b: list[float]) -> list[float]:
    return [sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4)]


def _scene_bbox(doc: dict):
    """Bounding box of the default scene in world space: each mesh's accessor box
    corners through its node's full transform. None when nothing is placed."""
    meshes = doc.get("meshes") or []
    nodes = doc.get("nodes") or []
    scenes = doc.get("scenes") or []
    scene = scenes[doc.get("scene", 0)] if isinstance(doc.get("scene", 0), int) and 0 <= doc.get("scene", 0) < len(scenes) else None
    roots = (scene or {}).get("nodes") or ([] if scenes else list(range(len(nodes))))
    low, high, found = [float("inf")] * 3, [float("-inf")] * 3, False
    stack = [(int(i), [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0], 0) for i in roots if isinstance(i, int)]
    while stack:
        index, parent, depth = stack.pop()
        if not 0 <= index < len(nodes) or depth > 64:
            continue
        node = nodes[index]
        world = _mat_mul(parent, _node_matrix(node))
        mesh_index = node.get("mesh")
        if isinstance(mesh_index, int) and 0 <= mesh_index < len(meshes):
            for primitive in meshes[mesh_index].get("primitives", []):
                box = _bbox({"meshes": [{"primitives": [primitive]}], "accessors": doc.get("accessors") or []})
                if not box:
                    continue
                for corner in range(8):
                    p = [box["max"][a] if corner >> a & 1 else box["min"][a] for a in range(3)]
                    for axis in range(3):
                        v = world[axis] * p[0] + world[4 + axis] * p[1] + world[8 + axis] * p[2] + world[12 + axis]
                        low[axis], high[axis] = min(low[axis], v), max(high[axis], v)
                    found = True
        stack.extend((int(child), world, depth + 1) for child in node.get("children") or [] if isinstance(child, int))
    if not found:
        return None
    return {"min": [round(v, 6) for v in low], "max": [round(v, 6) for v in high],
            "size": [round(high[i] - low[i], 6) for i in range(3)]}


def _read_indices(doc: dict, binary: bytes, accessor_index: int, limit: int | None = None):
    """Return index values, at most `limit` of them, or None when the
    accessor layout is unsupported or malformed."""
    index = _uint(accessor_index, None)
    accessors = doc.get("accessors") or []
    if index is None or index >= len(accessors):
        return None
    accessor = accessors[index]
    if accessor.get("type") != "SCALAR" or accessor.get("componentType") not in INDEX_TYPES:
        return None
    fmt, width = INDEX_TYPES[accessor["componentType"]]
    layout = _layout(doc, accessor, width)
    if layout is None or accessor.get("sparse") or layout[1] != 0:
        return None
    _, _, start, stride, count = layout
    if start + stride * max(count - 1, 0) + width > len(binary):
        return None
    if limit is not None:
        count = min(count, max(int(limit), 0))
    if stride == width:
        # Tightly packed (the usual case): one cast instead of a call per value.
        return memoryview(binary)[start:start + count * width].cast(fmt[1]).tolist()
    return [struct.unpack_from(fmt, binary, start + i * stride)[0] for i in range(count)]


def _degenerate_triangles(doc: dict, binary: bytes):
    total = 0
    bad = 0
    capped = False
    for mesh in doc.get("meshes", []):
        for primitive in mesh.get("primitives", []):
            if primitive.get("mode", 4) != 4 or primitive.get("indices") is None:
                continue
            if total >= DEGENERATE_LIMIT:
                capped = True
                break
            # Decode no more indices than the remaining cap can inspect.
            values = _read_indices(doc, binary, primitive["indices"], limit=(DEGENERATE_LIMIT - total) * 3)
            if values is None:
                capped = True
                continue
            for i in range(0, len(values) - 2, 3):
                total += 1
                a, b, c = values[i], values[i + 1], values[i + 2]
                if a == b or b == c or a == c:
                    bad += 1
                if total >= DEGENERATE_LIMIT:
                    capped = True
                    break
    return bad, total, capped


FLOAT = 5126
SAMPLE_LIMIT = 200_000
ANIMATION_PATHS = {"translation", "rotation", "scale", "weights"}
TEXTURE_SLOTS = ("baseColorTexture", "metallicRoughnessTexture")
MATERIAL_SLOTS = ("normalTexture", "occlusionTexture", "emissiveTexture")
COMPONENT_FORMAT = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}


def image_size(data: bytes):
    """Width, height and format of an encoded image, from its header only.

    Covers the formats a glTF image may carry: PNG, JPEG, WebP and KTX2. Returns
    None when the header is not one of them or is cut short.
    """
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
            width, height = struct.unpack_from(">II", data, 16)
            return width, height, "png"
        if data[:2] == b"\xff\xd8":
            offset = 2
            while offset + 9 < len(data):
                if data[offset] != 0xFF:
                    offset += 1
                    continue
                marker = data[offset + 1]
                if marker in (0xD8, 0x01, 0xFF) or 0xD0 <= marker <= 0xD7:
                    offset += 1 if marker == 0xFF else 2
                    continue
                length = struct.unpack_from(">H", data, offset + 2)[0]
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    height, width = struct.unpack_from(">HH", data, offset + 5)
                    return width, height, "jpeg"
                offset += 2 + length
            return None
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            kind = data[12:16]
            if kind == b"VP8X":
                width = int.from_bytes(data[24:27], "little") + 1
                height = int.from_bytes(data[27:30], "little") + 1
                return width, height, "webp"
            if kind == b"VP8L":
                bits = struct.unpack_from("<I", data, 21)[0]
                return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1, "webp"
            if kind == b"VP8 ":
                width, height = struct.unpack_from("<HH", data, 26)
                return width & 0x3FFF, height & 0x3FFF, "webp"
            return None
        if data[:12] == b"\xabKTX 20\xbb\r\n\x1a\n":
            width, height = struct.unpack_from("<II", data, 20)
            return width, height, "ktx2"
    except (struct.error, IndexError):
        return None
    return None


def _view_bytes(doc: dict, binary: bytes, view_index):
    index = _uint(view_index, None)
    views = doc.get("bufferViews") or []
    if index is None or index >= len(views):
        return None
    view = views[index]
    start = _uint(view.get("byteOffset"))
    length = _uint(view.get("byteLength"))
    if _uint(view.get("buffer")) != 0 or start is None or length is None:
        return None
    end = start + length
    if end > len(binary):
        return None
    return bytes(binary[start:end])


_URI_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def external_image_path(folder: Path, uri: str) -> Path | None:
    """The file an external image URI names, or None when the URI may not be
    opened: one with a scheme (http:, file:, a drive letter), an absolute or
    UNC path (`/x`, `\\x`, `//host/share`), a colon anywhere (an NTFS stream)
    or one that leaves the GLB's folder through `..`. Decided on the decoded
    text alone, before anything touches the filesystem, so a hostile URI
    cannot make AssetForge reach a network share (and send it credentials)."""
    text = unquote(str(uri or ""))
    if not text or "\x00" in text or _URI_SCHEME.match(text) or ":" in text:
        return None
    if text.startswith(("/", "\\")):
        return None
    base = os.path.abspath(str(folder))  # lexical: no filesystem access
    joined = os.path.abspath(os.path.join(base, text))
    try:
        if os.path.commonpath([base, joined]) != base:
            return None
    except ValueError:  # different drives
        return None
    return Path(joined)


def _image_details(doc: dict, binary: bytes, folder: Path) -> list[dict]:
    """Decoded size of every image, embedded or beside the file."""
    details = []
    for index, image in enumerate(doc.get("images", [])):
        item = {"index": index, "name": image.get("name"), "source": None, "bytes": None,
                "format": None, "width": None, "height": None}
        data = None
        if image.get("bufferView") is not None:
            item["source"] = "embedded"
            data = _view_bytes(doc, binary, image["bufferView"])
        elif str(image.get("uri") or "").startswith("data:"):
            item["source"] = "data-uri"
            try:
                data = base64.b64decode(str(image["uri"]).split(",", 1)[1])
            except (IndexError, ValueError):
                data = None
        elif image.get("uri"):
            item["source"] = "external"
            target = external_image_path(folder, image["uri"])
            try:
                if target is not None:
                    with open(target, "rb") as handle:
                        data = handle.read(1 << 16)
                    item["bytes"] = target.stat().st_size
            except OSError:
                data = None
        if data is not None:
            if item["bytes"] is None:
                item["bytes"] = len(data)
            size = image_size(data)
            if size:
                item["width"], item["height"], item["format"] = size
        details.append(item)
    return details


_PICTURE_FAULTS: dict[bytes, str] = {}  # what is wrong with a picture already read, by its hash


def picture_fault(data: bytes) -> str:
    """Why this encoded picture cannot be read whole, "" when nothing is known against it. Pillow decodes all of it;
    without Pillow only the header is judged. KTX2, DDS and AVIF, which an extension may bring, are not decoded."""
    from . import images

    size = image_size(data)
    if data[:4] == b"DDS " or data[4:8] == b"ftyp" or size and size[2] == "ktx2":
        return ""
    if not images.available():
        return "" if size or data[:2] == b"BM" or data[:4] == b"GIF8" else "it has no header of a picture"
    key = hashlib.sha256(data).digest()
    if key not in _PICTURE_FAULTS:
        from PIL import UnidentifiedImageError

        library = images._pillow()
        fault = ""
        try:
            with library.open(io.BytesIO(data)) as picture:
                picture.load()
        except (MemoryError, library.DecompressionBombError):
            pass  # too large to read here, which is not a fault of the file
        except UnidentifiedImageError:
            fault = "its data is no picture"
        except Exception as exc:  # Pillow raises several unrelated exception types
            # A long text inside a PNG stops Pillow as well; that is its own limit and no damage.
            fault = "" if "MAX_TEXT" in str(exc) else str(exc) or type(exc).__name__
        _PICTURE_FAULTS[key] = fault
    return _PICTURE_FAULTS[key]


def picture_faults(doc: dict, binary: bytes, folder: Path) -> tuple[int, list[str]]:
    """How many pictures of the document were read, and one line for each that is damaged. Engines load such a model
    without the picture, some without a word. A file that is missing or outside the folder is counted elsewhere."""
    read, faults = 0, []
    for index, image in enumerate(doc.get("images") or []):
        uri = str(image.get("uri") or "")
        data = None
        if image.get("bufferView") is not None:
            data = _view_bytes(doc, binary, image["bufferView"])
            if data is None:
                faults.append(f"picture {index} names data that is not in the file (bufferView {image['bufferView']})")
        elif uri.startswith("data:"):
            try:
                data = base64.b64decode(uri.split(",", 1)[1])
            except (IndexError, ValueError):
                data = b""
        elif uri:
            target = external_image_path(folder, uri)
            try:
                data = target.read_bytes() if target is not None else None
            except OSError:
                data = None
        if data is None:
            continue
        read += 1
        fault = picture_fault(data)
        if fault:
            name = image.get("name") or ("" if uri.startswith("data:") else uri)
            faults.append(f"picture {index}{f' ({name})' if name else ''} cannot be read: {fault}")
    return read, faults


def _read_accessor(doc: dict, binary: bytes, accessor_index, limit: int = SAMPLE_LIMIT):
    """Rows of an accessor as tuples, at most `limit` rows. None when the layout
    is sparse, external, malformed or out of bounds; the bounds check reports those."""
    index = _uint(accessor_index, None)
    accessors = doc.get("accessors") or []
    if index is None or index >= len(accessors):
        return None
    accessor = accessors[index]
    code = COMPONENT_FORMAT.get(accessor.get("componentType"))
    width = TYPE_COUNT.get(accessor.get("type"))
    if code is None or width is None or accessor.get("sparse"):
        return None
    element = COMPONENT_SIZE[accessor["componentType"]] * width
    layout = _layout(doc, accessor, element)
    if layout is None or layout[1] != 0:
        return None
    _, _, start, stride, count = layout
    count = min(count, limit)
    if start + stride * max(count - 1, 0) + element > len(binary):
        return None
    fmt = "<" + code * width
    return [struct.unpack_from(fmt, binary, start + row * stride) for row in range(count)]


def _normalized(accessor: dict, value) -> float:
    if accessor.get("componentType") == FLOAT or not accessor.get("normalized"):
        return float(value)
    scale = {5121: 255.0, 5123: 65535.0, 5120: 127.0, 5122: 32767.0}.get(accessor.get("componentType"), 1.0)
    return float(value) / scale


def _material_textures(material: dict):
    """Yield (slot, texture info) for every texture a material names."""
    pbr = material.get("pbrMetallicRoughness") or {}
    for slot in TEXTURE_SLOTS:
        if isinstance(pbr.get(slot), dict):
            yield slot, pbr[slot]
    for slot in MATERIAL_SLOTS:
        if isinstance(material.get(slot), dict):
            yield slot, material[slot]
    for extension in (material.get("extensions") or {}).values():
        if isinstance(extension, dict):
            for key, value in extension.items():
                if key.endswith("Texture") and isinstance(value, dict) and "index" in value:
                    yield key, value


def _material_checks(doc: dict) -> list[dict]:
    """Dangling material, texture and image references, and textured surfaces
    that carry no UV set to map them with."""
    materials = doc.get("materials", [])
    textures = doc.get("textures", [])
    images = doc.get("images", [])
    dangling = []
    no_uv = 0
    unassigned = 0
    for index, texture in enumerate(textures):
        source = texture.get("source")
        if source is None:
            for extension in (texture.get("extensions") or {}).values():
                if isinstance(extension, dict) and extension.get("source") is not None:
                    source = extension["source"]
        if source is not None and not (isinstance(source, int) and 0 <= source < len(images)):
            dangling.append(f"texture {index} names missing image {source}")
    for index, material in enumerate(materials):
        for slot, info in _material_textures(material):
            ref = info.get("index")
            if not (isinstance(ref, int) and 0 <= ref < len(textures)):
                dangling.append(f"material {index} {slot} names missing texture {ref}")
    for mesh_index, mesh in enumerate(doc.get("meshes", [])):
        for primitive in mesh.get("primitives", []):
            ref = primitive.get("material")
            if ref is None:
                unassigned += 1
                continue
            if not (isinstance(ref, int) and 0 <= ref < len(materials)):
                dangling.append(f"mesh {mesh_index} names missing material {ref}")
                continue
            attributes = primitive.get("attributes") or {}
            for _, info in _material_textures(materials[ref]):
                if f"TEXCOORD_{int(info.get('texCoord', 0) or 0)}" not in attributes:
                    no_uv += 1
                    break
    if dangling:
        more = f" (+{len(dangling) - 4} more)" if len(dangling) > 4 else ""
        return [_check("GLB-015", "FAIL", "; ".join(dangling[:4]) + more)]
    if no_uv:
        return [_check("GLB-015", "WARNING", f"{no_uv} textured primitive(s) have no matching TEXCOORD set")]
    if not materials:
        return [_check("GLB-015", "NOT_TESTED", "document has no materials")]
    detail = f"{len(materials)} material(s), {len(textures)} texture(s) resolve"
    if unassigned:
        detail += f"; {unassigned} primitive(s) use the default material"
    return [_check("GLB-015", "PASS", detail)]


def _transform_checks(doc: dict) -> list[dict]:
    """Node transforms an engine importer commonly trips on."""
    import math

    zero = mirrored = broken = 0
    for node in doc.get("nodes", []):
        values = []
        for key in ("scale", "translation", "rotation", "matrix"):
            if isinstance(node.get(key), list):
                values.extend(node[key])
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values):
            broken += 1
            continue
        scale = node.get("scale")
        if isinstance(scale, list) and len(scale) == 3:
            if any(abs(v) < 1e-9 for v in scale):
                zero += 1
            elif scale[0] * scale[1] * scale[2] < 0:
                mirrored += 1
    if broken:
        return [_check("GLB-016", "FAIL", f"{broken} node(s) carry a non-finite transform")]
    if zero or mirrored:
        parts = []
        if zero:
            parts.append(f"{zero} node(s) scaled to zero on an axis")
        if mirrored:
            parts.append(f"{mirrored} node(s) mirrored by a negative scale (flips triangle winding)")
        return [_check("GLB-016", "WARNING", "; ".join(parts))]
    return [_check("GLB-016", "PASS", f"{len(doc.get('nodes', []))} node transform(s) are finite and non-degenerate")]


def rig_stats(doc: dict) -> dict:
    skins = doc.get("skins", [])
    animations = doc.get("animations", [])
    duration = 0.0
    for animation in animations:
        for sampler in animation.get("samplers", []):
            try:
                top = doc["accessors"][int(sampler["input"])].get("max")
            except (KeyError, TypeError, ValueError, IndexError):
                continue
            if isinstance(top, list) and top and isinstance(top[0], (int, float)):
                duration = max(duration, float(top[0]))
    return {
        "joints": [len(skin.get("joints") or []) for skin in skins],
        "max_joints": max((len(skin.get("joints") or []) for skin in skins), default=0),
        "animation_names": [animation.get("name") for animation in animations],
        "animation_channels": sum(len(animation.get("channels") or []) for animation in animations),
        "animation_seconds": round(duration, 4),
    }


def _mesh_label(mesh: dict, index: int) -> str:
    name = mesh.get("name") if isinstance(mesh, dict) else None
    return f"mesh {index} ({name})" if name else f"mesh {index}"


def _morph_checks(doc: dict, binary: bytes) -> list[dict]:
    """GLB-017: morph targets survived the export. Per mesh: every primitive has the same number of
    targets, each target attribute is a VEC3 accessor with one row per vertex and finite values, a
    POSITION target moves at least one vertex, extras.targetNames and weights match the count, and
    an animation `weights` channel carries one value per target per key. A morph no animation drives
    is a WARNING: engines differ on the default weights, so the consumer must drive it."""
    meshes = doc.get("meshes", [])
    accessors = doc.get("accessors", [])
    nodes = doc.get("nodes", [])
    fails: list[str] = []
    warns: list[str] = []
    morphed: dict[int, int] = {}
    named: list[str] = []
    for mi, mesh in enumerate(meshes):
        label = _mesh_label(mesh, mi)
        primitives = mesh.get("primitives") or []
        counts = {len(p.get("targets") or []) for p in primitives}
        if not counts or counts == {0}:
            continue
        if len(counts) > 1:
            fails.append(f"{label}: primitives carry different target counts {sorted(counts)}")
        count = max(counts)
        morphed[mi] = count
        names = (mesh.get("extras") or {}).get("targetNames") if isinstance(mesh.get("extras"), dict) else None
        if names is None:
            warns.append(f"{label}: {count} morph target(s) without extras.targetNames (engines show them by index)")
        elif not isinstance(names, list) or len(names) != count:
            fails.append(f"{label}: extras.targetNames lists {len(names) if isinstance(names, list) else 'no'} "
                         f"name(s) for {count} target(s)")
        else:
            named.extend(str(n) for n in names)
        weights = mesh.get("weights")
        if weights is not None and (not isinstance(weights, list) or len(weights) != count):
            fails.append(f"{label}: default weights has {len(weights) if isinstance(weights, list) else 'no'} "
                         f"value(s) for {count} target(s)")
        moving = [False] * count
        for pi, primitive in enumerate(primitives):
            vertex_count = _accessor_count(doc, (primitive.get("attributes") or {}).get("POSITION"))
            for ti, target in enumerate(primitive.get("targets") or []):
                where = f"{label} primitive {pi} target {ti}"
                if not isinstance(target, dict) or not target:
                    fails.append(f"{where} has no attributes")
                    continue
                for attribute, ref in target.items():
                    if attribute not in ("POSITION", "NORMAL", "TANGENT"):
                        warns.append(f"{where}: {attribute} morphs are not read by every engine")
                    index = _uint(ref, None)
                    if index is None or index >= len(accessors):
                        fails.append(f"{where}: {attribute} names a missing accessor")
                        continue
                    accessor = accessors[index]
                    if attribute in ("POSITION", "NORMAL", "TANGENT") and accessor.get("type") != "VEC3":
                        fails.append(f"{where}: {attribute} is {accessor.get('type')}, not VEC3")
                        continue
                    if int(accessor.get("count", 0)) != vertex_count:
                        fails.append(f"{where}: {attribute} has {accessor.get('count', 0)} row(s) for {vertex_count} vertices")
                        continue
                    if attribute != "POSITION":
                        continue
                    if accessor.get("sparse") is not None and accessor.get("bufferView") is None:
                        # Sparse with no base view: only the listed vertices move, and they are listed.
                        moving[ti] = moving[ti] or int((accessor.get("sparse") or {}).get("count", 0)) > 0
                        continue
                    rows = _read_accessor(doc, binary, index)
                    if rows is None:
                        warns.append(f"{where}: POSITION deltas could not be decoded")
                        moving[ti] = True
                        continue
                    if any(not math.isfinite(v) for row in rows for v in row):
                        fails.append(f"{where}: POSITION deltas are not all finite")
                        continue
                    if any(abs(v) > 1e-7 for row in rows for v in row):
                        moving[ti] = True
        still = [i for i, moved in enumerate(moving) if not moved]
        if still:
            target_names = names if isinstance(names, list) and len(names) == count else None
            shown = [str(target_names[i]) if target_names else str(i) for i in still[:6]]
            warns.append(f"{label}: {len(still)} target(s) move no vertex (empty morphs): {', '.join(shown)}")
    if not morphed:
        return [_check("GLB-017", "NOT_TESTED", "no morph targets in this asset")]

    for ni, node in enumerate(nodes):
        mesh_ref = node.get("mesh")
        weights = node.get("weights")
        if isinstance(mesh_ref, int) and mesh_ref in morphed and weights is not None:
            if not isinstance(weights, list) or len(weights) != morphed[mesh_ref]:
                fails.append(f"node {ni}: weights has {len(weights) if isinstance(weights, list) else 'no'} "
                             f"value(s) for {morphed[mesh_ref]} target(s)")
    driven: set[int] = set()
    for ai, animation in enumerate(doc.get("animations", [])):
        samplers = animation.get("samplers") or []
        for channel in animation.get("channels") or []:
            target = channel.get("target") or {}
            if target.get("path") != "weights":
                continue
            node_ref = target.get("node")
            if not (isinstance(node_ref, int) and 0 <= node_ref < len(nodes)):
                continue
            mesh_ref = nodes[node_ref].get("mesh")
            if not (isinstance(mesh_ref, int) and mesh_ref in morphed):
                fails.append(f"animation {ai} drives weights on node {node_ref}, which has no morph targets")
                continue
            driven.add(mesh_ref)
            sampler_ref = channel.get("sampler")
            if not (isinstance(sampler_ref, int) and 0 <= sampler_ref < len(samplers)):
                continue
            sampler = samplers[sampler_ref]
            refs = (sampler.get("input"), sampler.get("output"))
            if any(not (isinstance(r, int) and 0 <= r < len(accessors)) for r in refs):
                continue
            keys = int(accessors[refs[0]].get("count", 0))
            per_key = morphed[mesh_ref] * (3 if sampler.get("interpolation") == "CUBICSPLINE" else 1)
            if int(accessors[refs[1]].get("count", 0)) != keys * per_key:
                fails.append(f"animation {ai}: {keys} key(s) x {per_key} weight(s) expected, "
                             f"{accessors[refs[1]].get('count', 0)} value(s) found")
    undriven = [_mesh_label(meshes[mi], mi) for mi in morphed if mi not in driven]
    if undriven:
        warns.append(f"no animation drives the morphs of {', '.join(undriven[:4])}: the consumer must set the "
                     "weights (engines differ on the default)")
    summary = (f"{sum(morphed.values())} morph target(s) on {len(morphed)} mesh(es)"
               + (f" ({', '.join(named[:8])}{' ...' if len(named) > 8 else ''})" if named else "")
               + f"; {len(driven)} driven by an animation")
    if fails:
        return [_check("GLB-017", "FAIL", _summarize(fails))]
    if warns:
        return [_check("GLB-017", "WARNING", summary + "; " + _summarize(warns))]
    return [_check("GLB-017", "PASS", summary)]


def _static_animation_checks(doc: dict, binary: bytes) -> list[dict]:
    """GLB-018: an animation whose every channel holds one value from first key to last changes
    nothing on screen: an export that baked the rest pose, or keys that never moved. Structural
    checks pass it, so it is named here."""
    animations = doc.get("animations", [])
    accessors = doc.get("accessors", [])
    if not animations:
        return [_check("GLB-018", "NOT_TESTED", "no animations in this asset")]
    static, moving, unread = [], 0, 0
    for ai, animation in enumerate(animations):
        samplers = animation.get("samplers") or []
        changes = False
        readable = False
        for channel in animation.get("channels") or []:
            sampler_ref = channel.get("sampler")
            if not (isinstance(sampler_ref, int) and 0 <= sampler_ref < len(samplers)):
                continue
            output = samplers[sampler_ref].get("output")
            keys_ref = samplers[sampler_ref].get("input")
            if not (isinstance(output, int) and 0 <= output < len(accessors)):
                continue
            rows = _read_accessor(doc, binary, output)
            if rows is None:
                continue
            readable = True
            path = (channel.get("target") or {}).get("path")
            if path == "weights":
                # A weights output is one scalar per target per key: compare whole keys.
                keys = _accessor_count(doc, keys_ref) if isinstance(keys_ref, int) else 0
                width = len(rows) // keys if keys and len(rows) % keys == 0 else 0
                if width and keys > 1:
                    first = rows[:width]
                    if any(abs(rows[k * width + j][0] - first[j][0]) > 1e-6
                           for k in range(1, keys) for j in range(width)):
                        changes = True
            elif len(rows) > 1 and any(abs(a - b) > 1e-6 for row in rows[1:] for a, b in zip(row, rows[0])):
                changes = True
            if changes:
                break
        if not readable:
            unread += 1
        elif changes:
            moving += 1
        else:
            static.append(str(animation.get("name") or ai))
    detail = f"{moving} of {len(animations)} animation(s) change a value over time"
    if unread:
        detail += f"; {unread} could not be decoded"
    if static:
        return [_check("GLB-018", "WARNING", detail + f"; static (every channel holds one value): "
                                                     f"{', '.join(static[:6])}")]
    return [_check("GLB-018", "PASS" if moving else "NOT_TESTED", detail)]


GENUS_TRIANGLE_LIMIT = 3_000_000


def _float_rows(doc: dict, binary: bytes, accessor_index):
    """An accessor as a float numpy array (n, width), or None (numpy missing, sparse, malformed)."""
    try:
        import numpy as np
    except ImportError:
        return None
    index = _uint(accessor_index, None)
    accessors = doc.get("accessors") or []
    if index is None or index >= len(accessors):
        return None
    accessor = accessors[index]
    code = COMPONENT_FORMAT.get(accessor.get("componentType"))
    width = TYPE_COUNT.get(accessor.get("type"))
    if code is None or width is None or accessor.get("sparse"):
        return None
    element = COMPONENT_SIZE[accessor["componentType"]] * width
    layout = _layout(doc, accessor, element)
    if layout is None or layout[1] != 0:
        return None
    _, _, start, stride, count = layout
    if count == 0 or start + stride * (count - 1) + element > len(binary):
        return None
    dtype = np.dtype("<" + code)
    rows = np.lib.stride_tricks.as_strided(
        np.frombuffer(binary, dtype=np.uint8, count=stride * (count - 1) + element, offset=start),
        shape=(count, element), strides=(stride, 1))
    return np.ascontiguousarray(rows).view(dtype).reshape(count, width).astype(np.float64)


def _index_rows(doc: dict, binary: bytes, accessor_index):
    """Index accessor as an int64 numpy array (tightly packed only), or None."""
    import numpy as np

    index = _uint(accessor_index, None)
    accessors = doc.get("accessors") or []
    if index is None or index >= len(accessors):
        return None
    accessor = accessors[index]
    if accessor.get("type") != "SCALAR" or accessor.get("componentType") not in INDEX_TYPES:
        return None
    fmt, width = INDEX_TYPES[accessor["componentType"]]
    layout = _layout(doc, accessor, width)
    if layout is None or accessor.get("sparse") or layout[1] != 0:
        return None
    _, _, start, stride, count = layout
    if stride != width or start + count * width > len(binary):
        return None
    return np.frombuffer(binary, dtype="<" + fmt[1], count=count, offset=start).astype(np.int64)


def _triangle_count(doc: dict) -> int:
    accessors = doc.get("accessors") or []
    total = 0
    for mesh in doc.get("meshes", []):
        for primitive in mesh.get("primitives", []):
            if primitive.get("mode", 4) != 4:
                continue
            ref = primitive.get("indices")
            if ref is None:
                ref = (primitive.get("attributes") or {}).get("POSITION")
            if isinstance(ref, int) and 0 <= ref < len(accessors):
                total += int(accessors[ref].get("count", 0)) // 3
    return total


def mesh_topology(doc: dict, binary: bytes) -> list[dict] | None:
    """Per mesh, the closed and open surfaces after welding vertices that share a position (glTF splits
    a vertex at every UV seam): for a closed component, Euler characteristic V - E + F and genus
    (2 - euler) / 2. None when numpy is not installed."""
    try:
        import numpy as np
    except ImportError:
        return None
    out = []
    total = _triangle_count(doc)
    if total > GENUS_TRIANGLE_LIMIT:
        return [{"mesh": "all meshes", "skipped": f"{total} triangles, over the {GENUS_TRIANGLE_LIMIT} limit"}]
    for mi, mesh in enumerate(doc.get("meshes", [])):
        positions, faces, offset = [], [], 0
        for primitive in mesh.get("primitives", []):
            if primitive.get("mode", 4) != 4:
                continue
            pos = _float_rows(doc, binary, (primitive.get("attributes") or {}).get("POSITION"))
            if pos is None:
                continue
            if primitive.get("indices") is not None:
                idx = _index_rows(doc, binary, primitive["indices"])
                if idx is None or len(idx) % 3 or (len(idx) and int(idx.max()) >= len(pos)):
                    continue
                tris = idx.reshape(-1, 3)
            else:
                tris = np.arange(len(pos) - len(pos) % 3, dtype=np.int64).reshape(-1, 3)
            positions.append(pos)
            faces.append(tris + offset)
            offset += len(pos)
        if not faces:
            continue
        co = np.concatenate(positions)
        tris = np.concatenate(faces)
        span = float(np.max(co.max(axis=0) - co.min(axis=0))) or 1.0
        keys = np.round(co / (span * 1e-6)).astype(np.int64)
        _, weld = np.unique(keys, axis=0, return_inverse=True)
        weld = weld.ravel()
        tris = weld[tris]
        tris = tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])]
        nv = int(weld.max()) + 1 if len(weld) else 0
        e = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
        edges, use = np.unique(e, axis=0, return_counts=True)
        labels = np.arange(nv, dtype=np.int64)
        e0, e1 = edges[:, 0], edges[:, 1]
        while True:
            a, b = labels[e0], labels[e1]
            low = np.minimum(a, b)
            new = labels.copy()
            np.minimum.at(new, a, low)
            np.minimum.at(new, b, low)
            while True:
                jumped = new[new]
                if np.array_equal(jumped, new):
                    break
                new = jumped
            if np.array_equal(new, labels):
                break
            labels = new
        used = np.zeros(nv, bool)
        used[tris.ravel()] = True
        size = nv
        v_i = np.bincount(labels[used], minlength=size)
        e_i = np.bincount(labels[e0], minlength=size)
        f_i = np.bincount(labels[tris[:, 0]], minlength=size)
        open_i = np.bincount(labels[e0], weights=(use == 1).astype(np.float64), minlength=size)
        bad_i = np.bincount(labels[e0], weights=(use > 2).astype(np.float64), minlength=size)
        comps = []
        for root in np.unique(labels[used]):
            v, ecount, f = int(v_i[root]), int(e_i[root]), int(f_i[root])
            open_edges, nonmanifold = int(open_i[root]), int(bad_i[root])
            euler = v - ecount + f
            item = {"vertices": v, "faces": f, "euler": euler}
            if open_edges or nonmanifold:
                item.update(closed=False, boundary_edges=open_edges, nonmanifold_edges=nonmanifold)
            else:
                item.update(closed=True, genus=(2 - euler) // 2)
            comps.append(item)
        out.append({"mesh": _mesh_label(mesh, mi), "components": comps})
    return out


def _genus_checks(doc: dict, binary: bytes, expect_genus: int | None) -> list[dict]:
    """GLB-019: handles through each closed surface. A closed mesh with no boundary and no non-manifold
    edge can still carry an unintended tunnel (a ridge arching over a hollow renders as a see-through
    hole); only its genus shows it. With expect_genus, a closed component of another genus FAILs."""
    topo = mesh_topology(doc, binary)
    if topo is None:
        return [_check("GLB-019", "NOT_TESTED", "needs numpy (pip install numpy, or Install.ps1 -WithImages)")]
    if not topo:
        return [_check("GLB-019", "NOT_TESTED", "no triangle meshes")]
    skipped = [item for item in topo if "skipped" in item]
    if skipped:
        return [_check("GLB-019", "NOT_TESTED", f"{skipped[0]['mesh']}: {skipped[0]['skipped']}")]
    parts, wrong, closed_count, open_count = [], [], 0, 0
    for item in topo:
        closed = [c for c in item["components"] if c["closed"]]
        opened = [c for c in item["components"] if not c["closed"]]
        closed_count += len(closed)
        open_count += len(opened)
        genera = sorted((c["genus"] for c in closed), reverse=True)
        text = item["mesh"] + ": "
        text += (f"{len(closed)} closed (genus {', '.join(str(g) for g in genera[:6])}"
                 f"{' ...' if len(genera) > 6 else ''})") if closed else "no closed surface"
        if opened:
            text += f", {len(opened)} open"
        parts.append(text)
        if expect_genus is not None:
            wrong += [f"{item['mesh']} genus {g}" for g in genera if g != expect_genus]
    detail = "; ".join(parts[:6]) + (f" (+{len(parts) - 6} more)" if len(parts) > 6 else "")
    if expect_genus is not None:
        if wrong:
            return [_check("GLB-019", "FAIL", f"expected genus {expect_genus}; found {', '.join(wrong[:6])}: "
                                              "extra handles are tunnels through the surface (see-through holes) "
                                              f"or missing ones a closed opening. {detail}")]
        if not closed_count:
            return [_check("GLB-019", "WARNING", f"expected genus {expect_genus} but no surface is closed: {detail}")]
        return [_check("GLB-019", "PASS", f"every closed surface has genus {expect_genus}; {detail}")]
    return [_check("GLB-019", "PASS", detail + "; genus reported, not judged (validate --expect-genus N to gate it)")]


def _summarize(items: list[str]) -> str:
    unique = list(dict.fromkeys(items))
    return "; ".join(unique[:4]) + (f" (+{len(unique) - 4} more)" if len(unique) > 4 else "")


def _rig_checks(doc: dict, binary: bytes) -> list[dict]:
    """Structural skin and animation checks. They prove the data is consistent,
    not that the deformation looks right: that needs an engine or a viewer."""
    skins = doc.get("skins", [])
    animations = doc.get("animations", [])
    nodes = doc.get("nodes", [])
    meshes = doc.get("meshes", [])
    accessors = doc.get("accessors", [])
    if not skins and not animations:
        return [_check("GLB-013", "NOT_TESTED", "no skins or animations in this asset")]
    fails: list[str] = []
    warns: list[str] = []

    for index, skin in enumerate(skins):
        joints = skin.get("joints") or []
        if not joints:
            fails.append(f"skin {index} has no joints")
            continue
        if any(not (isinstance(j, int) and 0 <= j < len(nodes)) for j in joints):
            fails.append(f"skin {index} names a joint node that does not exist")
        if len(set(joints)) != len(joints):
            fails.append(f"skin {index} lists a joint twice")
        ibm = skin.get("inverseBindMatrices")
        if ibm is None:
            warns.append(f"skin {index} has no inverse bind matrices (identity assumed)")
        elif not (isinstance(ibm, int) and 0 <= ibm < len(accessors)):
            fails.append(f"skin {index} names a missing inverse bind accessor")
        else:
            accessor = accessors[ibm]
            if accessor.get("type") != "MAT4" or accessor.get("componentType") != FLOAT:
                fails.append(f"skin {index} inverse bind matrices are not float MAT4")
            elif int(accessor.get("count", 0)) < len(joints):
                fails.append(f"skin {index} has {len(joints)} joints but {accessor.get('count', 0)} inverse bind matrices")

    skinned = 0
    for node_index, node in enumerate(nodes):
        mesh_ref = node.get("mesh")
        if not (isinstance(mesh_ref, int) and 0 <= mesh_ref < len(meshes)):
            continue
        skin_ref = node.get("skin")
        has_skin = isinstance(skin_ref, int) and 0 <= skin_ref < len(skins)
        if skin_ref is not None and not has_skin:
            fails.append(f"node {node_index} names missing skin {skin_ref}")
            continue
        joint_count = len(skins[skin_ref].get("joints") or []) if has_skin else 0
        for primitive in meshes[mesh_ref].get("primitives", []):
            attributes = primitive.get("attributes") or {}
            has_j, has_w = "JOINTS_0" in attributes, "WEIGHTS_0" in attributes
            if has_skin and not (has_j and has_w):
                fails.append(f"node {node_index} is skinned but a primitive lacks JOINTS_0/WEIGHTS_0")
                continue
            if not has_skin:
                if has_j or has_w:
                    warns.append(f"node {node_index} carries skin weights but no skin")
                continue
            skinned += 1
            rows = _read_accessor(doc, binary, attributes["JOINTS_0"])
            weights = _read_accessor(doc, binary, attributes["WEIGHTS_0"])
            if rows is None or weights is None:
                warns.append(f"node {node_index} skin attributes could not be decoded")
                continue
            weight_accessor = accessors[attributes["WEIGHTS_0"]]
            out_of_range = unnormalized = 0
            for joint_row, weight_row in zip(rows, weights):
                values = [_normalized(weight_accessor, v) for v in weight_row]
                if any(w > 0 and j >= joint_count for j, w in zip(joint_row, values)):
                    out_of_range += 1
                if abs(sum(values) - 1.0) > 0.01:
                    unnormalized += 1
            if out_of_range:
                fails.append(f"node {node_index}: {out_of_range} vertex/vertices weighted to a joint index past the skin's {joint_count} joints")
            if unnormalized:
                warns.append(f"node {node_index}: {unnormalized} of {len(rows)} sampled vertices have weights that do not sum to 1")

    for index, animation in enumerate(animations):
        samplers = animation.get("samplers") or []
        channels = animation.get("channels") or []
        if not channels:
            warns.append(f"animation {index} has no channels")
        for channel in channels:
            target = channel.get("target") or {}
            sampler_ref = channel.get("sampler")
            if not (isinstance(sampler_ref, int) and 0 <= sampler_ref < len(samplers)):
                fails.append(f"animation {index} channel names a missing sampler")
                continue
            node_ref = target.get("node")
            if node_ref is not None and not (isinstance(node_ref, int) and 0 <= node_ref < len(nodes)):
                fails.append(f"animation {index} targets missing node {node_ref}")
            if target.get("path") not in ANIMATION_PATHS:
                fails.append(f"animation {index} uses unknown path {target.get('path')!r}")
            sampler = samplers[sampler_ref]
            refs = (sampler.get("input"), sampler.get("output"))
            if any(not (isinstance(r, int) and 0 <= r < len(accessors)) for r in refs):
                fails.append(f"animation {index} sampler names a missing accessor")
                continue
            times, values = accessors[refs[0]], accessors[refs[1]]
            keys = int(times.get("count", 0))
            if keys == 0:
                fails.append(f"animation {index} has a sampler with no keyframes")
                continue
            if target.get("path") != "weights":
                per_key = 3 if sampler.get("interpolation") == "CUBICSPLINE" else 1
                if int(values.get("count", 0)) != keys * per_key:
                    fails.append(f"animation {index}: {keys} key time(s) but {values.get('count', 0)} value(s) for {target.get('path')}")

    stats = rig_stats(doc)
    summary = (f"{len(skins)} skin(s), up to {stats['max_joints']} joints, {skinned} skinned primitive(s), "
               f"{len(animations)} animation(s), {stats['animation_channels']} channel(s)")
    if fails:
        return [_check("GLB-013", "FAIL", _summarize(fails))]
    if skins and not animations:
        summary += "; rigged, but the file has no clip, so nothing here shows it in a pose"
    if warns:
        return [_check("GLB-013", "WARNING", summary + "; " + _summarize(warns))]
    return [_check("GLB-013", "PASS", summary + "; data is consistent, deformation not rendered")]


# What a reader raises when a value has the wrong type or points nowhere.
MALFORMED = (TypeError, ValueError, AttributeError, KeyError, IndexError, OverflowError, RecursionError, struct.error)


def inspect_glb(path: Path) -> dict:
    try:
        return _inspect(path)
    except MALFORMED as exc:
        raise GlbError(f"glTF JSON is malformed: {type(exc).__name__}: {exc}") from exc


def _inspect(path: Path, parsed=None) -> dict:
    doc, binary, container = parsed if parsed is not None else _parse(path)
    primitives = 0
    triangles = 0
    vertices = 0
    missing_normals = 0
    modes = set()
    uv_sets = 0
    vertex_colors = False
    morph_targets = 0
    details = _image_details(doc, binary, Path(path).parent)
    heaviest = 0
    for mesh in doc.get("meshes", []):
        before = triangles
        for primitive in mesh.get("primitives", []):
            primitives += 1
            names = primitive.get("attributes") or {}
            uv_sets = max(uv_sets, sum(1 for key in names if key.startswith("TEXCOORD_")))
            vertex_colors = vertex_colors or "COLOR_0" in names
            morph_targets = max(morph_targets, len(primitive.get("targets") or []))
            modes.add(primitive.get("mode", 4))
            triangles += _primitive_triangles(doc, primitive)
            position = (primitive.get("attributes") or {}).get("POSITION")
            vertices += _accessor_count(doc, position) if position is not None else 0
            if position is not None and "NORMAL" not in (primitive.get("attributes") or {}):
                missing_normals += 1
        heaviest = max(heaviest, triangles - before)
    return {
        "file": str(path),
        "bytes": container["bytes"],
        "human_bytes": human_bytes(container["bytes"]),
        "asset_version": (doc.get("asset") or {}).get("version"),
        "generator": (doc.get("asset") or {}).get("generator"),
        "scene_count": len(doc.get("scenes", [])),
        "nodes": len(doc.get("nodes", [])),
        "meshes": len(doc.get("meshes", [])),
        "primitives": primitives,
        "triangles": triangles,
        "max_mesh_triangles": heaviest,
        "vertices": vertices,
        "indices_present": all(
            primitive.get("indices") is not None
            for mesh in doc.get("meshes", [])
            for primitive in mesh.get("primitives", [])
        )
        if primitives
        else False,
        "materials": len(doc.get("materials", [])),
        "textures": len(doc.get("textures", [])),
        "images": len(doc.get("images", [])),
        "animations": len(doc.get("animations", [])),
        "skins": len(doc.get("skins", [])),
        "extensions_used": doc.get("extensionsUsed", []),
        "extensions_required": doc.get("extensionsRequired", []),
        "modes": sorted(modes),
        "missing_normals": missing_normals,
        "bbox": _bbox(doc),
        "scene_bbox": _scene_bbox(doc),
        "bin_bytes": len(binary),
        "image_details": details,
        "max_texture_size": max((max(item["width"] or 0, item["height"] or 0) for item in details), default=0),
        "uv_sets": uv_sets,
        "vertex_colors": vertex_colors,
        "morph_targets": morph_targets,
        "rig": rig_stats(doc),
    }


def _check(check_id: str, status: str, detail: str) -> dict:
    return {"id": check_id, "status": status, "detail": detail}


def _bounds_checks(doc: dict, binary: bytes) -> list[dict]:
    checks = []
    buffers = doc.get("buffers", [])
    if not buffers:
        return [_check("GLB-005", "FAIL", "document declares no buffers")]
    for index, buffer in enumerate(buffers):
        length = _uint(buffer.get("byteLength"))
        if length is None:
            checks.append(_check("GLB-005", "FAIL", f"buffer {index} byteLength is not a non-negative integer"))
            break
        if index == 0 and not buffer.get("uri") and length > len(binary):
            checks.append(_check("GLB-005", "FAIL", f"buffer {index} declares {length} bytes but BIN has {len(binary)}"))
    for index, view in enumerate(doc.get("bufferViews", [])):
        length = _uint(view.get("byteLength"))
        offset = _uint(view.get("byteOffset"))
        buffer_index = _uint(view.get("buffer"))
        if buffer_index is None or buffer_index >= len(buffers):
            checks.append(_check("GLB-005", "FAIL", f"bufferView {index} names missing buffer {view.get('buffer')}"))
            break
        buffer_length = _uint(buffers[buffer_index].get("byteLength")) or 0
        if offset is None or not length or offset + length > buffer_length:
            checks.append(_check("GLB-005", "FAIL", f"bufferView {index} is outside buffer {buffer_index}"))
            break
        if "byteStride" in view and _stride(view, 4) is None:
            checks.append(_check("GLB-005", "FAIL", f"bufferView {index} byteStride {view.get('byteStride')!r} is not a multiple of 4 from 4 to 252"))
            break
    for index, accessor in enumerate(doc.get("accessors", [])):
        view_index = accessor.get("bufferView")
        if view_index is None:
            continue
        if _uint(view_index, None) is None or view_index >= len(doc.get("bufferViews", [])):
            checks.append(_check("GLB-005", "FAIL", f"accessor {index} names missing bufferView {view_index}"))
            break
        component = COMPONENT_SIZE.get(accessor.get("componentType"))
        count = TYPE_COUNT.get(accessor.get("type"))
        if component is None or count is None:
            checks.append(_check("GLB-005", "WARNING", f"accessor {index} has an unusual component/type"))
            continue
        element = component * count
        layout = _layout(doc, accessor, element)
        if layout is None:
            checks.append(_check("GLB-005", "FAIL", f"accessor {index} has a negative, fractional or invalid offset, count or stride"))
            break
        view = layout[0]
        needed = (_uint(accessor.get("byteOffset")) or 0) + layout[3] * max(layout[4] - 1, 0) + element
        if needed > (_uint(view.get("byteLength")) or 0):
            checks.append(_check("GLB-005", "FAIL", f"accessor {index} reads past its bufferView"))
            break
    if not checks:
        checks.append(_check("GLB-005", "PASS", "buffers, bufferViews and accessors are in bounds"))
    return checks


def _unreadable(path: Path, detail: str) -> dict:
    return {
        "schema": 1,
        "file": str(path),
        "stats": None,
        "checks": [_check("GLB-001", "FAIL", detail)],
        "summary": {"PASS": 0, "WARNING": 0, "FAIL": 1, "NOT_TESTED": 0},
        "status": "FAIL",
    }


# A model whose thinnest side is under this share of its longest is a card. `eyeproof model` draws the line at the same place.
FLAT_SHARE = 0.02


def flat_axis(stats: dict) -> tuple[str, float] | None:
    """(axis, share of the longest side) when the model as placed in its scene has next to no depth."""
    size = (stats.get("scene_bbox") or stats.get("bbox") or {}).get("size") or []
    if len(size) < 3 or not max(size) > 0:
        return None
    share, axis = min((value / max(size), "XYZ"[index]) for index, value in enumerate(size[:3]))
    return (axis, share) if share < FLAT_SHARE else None


def validate_glb(path: Path, expect_genus: int | None = None, flat: bool = False) -> dict:
    """Structural report for one file. A file that cannot be read as glTF is
    a FAIL report, never an exception: the caller is validating untrusted input.
    `expect_genus` gates GLB-019 (handles per closed surface); None reports only.
    `flat` says the model is meant to be a card, a decal or another thing without depth."""
    path = Path(path)
    try:
        return _validate(path, expect_genus, flat)
    except MALFORMED as exc:
        return _unreadable(path, f"glTF JSON is malformed: {type(exc).__name__}: {exc}")


def _validate(path: Path, expect_genus: int | None = None, flat: bool = False) -> dict:
    checks: list[dict] = []
    try:
        parsed = _parse(path)
    except (GlbError, OSError) as exc:
        return _unreadable(path, str(exc))
    doc, binary, container = parsed
    # One parse serves both; a malformed value raises MALFORMED, which
    # validate_glb turns into the same "glTF JSON is malformed" report.
    stats = _inspect(path, parsed)

    checks.append(_check("GLB-001", "PASS", "GLB header and version 2"))
    checks.append(
        _check(
            "GLB-002",
            "PASS" if not container["problems"] else "FAIL",
            "; ".join(container["problems"]) or "declared length and chunk sizes match the file",
        )
    )
    checks.append(_check("GLB-003", "PASS", "JSON chunk parses"))
    asset_version = str(stats.get("asset_version") or "")
    checks.append(
        _check(
            "GLB-004",
            "PASS" if asset_version.startswith("2.") else "FAIL",
            f"asset.version={asset_version or 'missing'}",
        )
    )
    checks.extend(_bounds_checks(doc, binary))

    if not stats["primitives"]:
        checks.append(_check("GLB-006", "FAIL", "document contains no mesh primitives"))
    elif any(item.get("attributes", {}).get("POSITION") is None for mesh in doc.get("meshes", []) for item in mesh.get("primitives", [])):
        checks.append(_check("GLB-006", "FAIL", "at least one primitive has no POSITION attribute"))
    else:
        checks.append(_check("GLB-006", "PASS", f"{stats['primitives']} primitive(s) with POSITION"))

    bad, total, capped = _degenerate_triangles(doc, binary)
    if total == 0:
        status = "NOT_TESTED"
        detail = "no indexed triangle primitives to inspect"
    elif bad == 0:
        status = "PASS"
        detail = f"0 degenerate triangles in {total} indexed triangles"
    else:
        status = "FAIL" if bad > max(100, total * 0.01) else "WARNING"
        detail = f"{bad} degenerate triangles in {total}"
    if capped:
        detail += " (inspection capped; not full coverage)"
    checks.append(_check("GLB-008", status, detail))

    if stats["primitives"] == 0:
        checks.append(_check("GLB-009", "NOT_TESTED", "no primitives"))
    elif stats["missing_normals"]:
        checks.append(_check("GLB-009", "WARNING", f"{stats['missing_normals']} primitive(s) without NORMAL"))
    else:
        checks.append(_check("GLB-009", "PASS", "every primitive has NORMAL"))

    box = stats["bbox"]
    if not box:
        checks.append(_check("GLB-010", "NOT_TESTED", "POSITION accessors carry no min/max bounds"))
    else:
        size = box["size"]
        largest = max(size) if size else 0
        smallest = min((value for value in size if value > 0), default=0)
        thin = None if flat else flat_axis(stats)
        if largest > 1000:
            checks.append(_check("GLB-010", "WARNING", f"largest dimension is {largest:g}; check the export unit"))
        elif smallest and smallest < 0.001:
            checks.append(_check("GLB-010", "WARNING", f"smallest dimension is {smallest:g}; check the export unit"))
        elif thin:
            depth = f"only {thin[1]:.1%} of its longest side as depth" if thin[1] else "no depth at all"
            checks.append(_check("GLB-010", "WARNING", f"the model has {depth} on its {thin[0]} axis: a card, not a solid. "
                                                       "Meant to be flat? `assetforge validate --flat` records that"))
        else:
            checks.append(_check("GLB-010", "PASS", f"bounding box {size[0]:g} x {size[1]:g} x {size[2]:g}"
                                                    + ("; declared flat" if flat else "")))

    unknown = [item for item in stats["extensions_required"] if item not in KNOWN_EXTENSIONS]
    checks.append(
        _check(
            "GLB-011",
            "WARNING" if unknown else "PASS",
            "unknown required extension(s): " + ", ".join(unknown) if unknown else "no unknown required extensions",
        )
    )

    missing_images = 0
    outside = 0
    for image in doc.get("images", []):
        if image.get("bufferView") is None and not image.get("uri"):
            missing_images += 1
        elif image.get("uri") and not str(image["uri"]).startswith("data:"):
            # A URI is percent-encoded: "my%20tex.png" names the file "my tex.png".
            target = external_image_path(path.parent, image["uri"])
            if target is None:
                outside += 1  # never opened: a scheme, an absolute/UNC path or a way out
            elif not target.is_file():
                missing_images += 1
    problems = []
    if missing_images:
        problems.append(f"{missing_images} image reference(s) cannot be resolved")
    pictures, damaged = picture_faults(doc, binary, path.parent)
    if damaged:
        problems.append("; ".join(damaged[:4]) + (f" (+{len(damaged) - 4} more)" if len(damaged) > 4 else ""))
    if outside:
        problems.append(f"{outside} image reference(s) point outside the GLB's folder (absolute, UNC, a scheme or ..) and were not opened")
    checks.append(
        _check(
            "GLB-012",
            "FAIL" if problems else "PASS",
            "; ".join(problems) if problems else "image references resolve" + (f", {pictures} picture(s) read" if pictures else ""),
        )
    )

    checks.extend(_rig_checks(doc, binary))
    checks.extend(_material_checks(doc))
    checks.extend(_transform_checks(doc))
    checks.extend(_morph_checks(doc, binary))
    checks.extend(_static_animation_checks(doc, binary))
    checks.extend(_genus_checks(doc, binary, expect_genus))

    checks.append(_check("GLB-014", "NOT_TESTED", "official glTF validator not run (optional provider)"))

    summary = {status: 0 for status in ("PASS", "WARNING", "FAIL", "NOT_TESTED")}
    for item in checks:
        summary[item["status"]] += 1
    overall = "FAIL" if summary["FAIL"] else ("WARNING" if summary["WARNING"] else "PASS")
    return {"schema": 1, "file": str(path), "stats": stats, "checks": checks, "summary": summary, "status": overall}


def _unit_across(normal) -> tuple[float, float, float]:
    """A unit vector at right angles to `normal` (any one, when it is zero)."""
    nx, ny, nz = normal
    size = math.sqrt(nx * nx + ny * ny + nz * nz)
    if size < 1e-6:
        return 1.0, 0.0, 0.0
    nx, ny, nz = nx / size, ny / size, nz / size
    ax, ay, az = (1.0, 0.0, 0.0) if abs(nx) < 0.9 else (0.0, 1.0, 0.0)
    dot = ax * nx + ay * ny + az * nz
    tx, ty, tz = ax - nx * dot, ay - ny * dot, az - nz * dot
    size = math.sqrt(tx * tx + ty * ty + tz * tz)
    return tx / size, ty / size, tz / size


def repair_unit_vectors(path: Path) -> dict:
    """Rewrite NORMAL and TANGENT vectors that are not unit length, in place.

    glTF requires both to be unit vectors. Blender writes a zero tangent for a
    triangle whose UVs cover no area, which a collapse decimate leaves behind,
    and the official validator rejects the file for it. A stretched vector is
    scaled back; a zero normal becomes straight up; a zero tangent becomes a
    vector across its vertex normal with its handedness kept. Only float data
    in the GLB's own buffer is touched, the file keeps its size, and a file
    with nothing to fix is not written. Returns how many of each were fixed."""
    path = Path(path)
    data = bytearray(path.read_bytes())
    doc, _, _ = _parse(path)
    offset, base = 12, None
    while offset + 8 <= len(data):
        chunk_length, kind = struct.unpack_from("<II", data, offset)
        if kind == CHUNK_BIN:
            base = offset + 8
            break
        offset += 8 + chunk_length
    fixed = {"normals": 0, "tangents": 0}
    if base is None:
        return fixed

    def layout(index, width):
        """(first byte, step, count) of a float accessor in the GLB buffer."""
        position = _uint(index, None)
        accessors = doc.get("accessors") or []
        if position is None or position >= len(accessors):
            return None
        accessor = accessors[position]
        if accessor.get("componentType") != 5126 or accessor.get("sparse"):
            return None
        if accessor.get("type") != ("VEC3" if width == 3 else "VEC4"):
            return None
        found = _layout(doc, accessor, 4 * width)
        if found is None or found[1] != 0:
            return None
        _, _, offset, step, count = found
        start = base + offset
        if count < 1 or start + (count - 1) * step + 4 * width > len(data):
            return None
        return start, step, count

    done: set = set()
    for mesh in doc.get("meshes") or []:
        for primitive in mesh.get("primitives") or []:
            attributes = primitive.get("attributes") or {}
            normal_at = layout(attributes.get("NORMAL"), 3) if "NORMAL" in attributes else None
            if normal_at and attributes["NORMAL"] not in done:
                done.add(attributes["NORMAL"])
                start, step, count = normal_at
                for index in range(count):
                    x, y, z = struct.unpack_from("<3f", data, start + index * step)
                    size = math.sqrt(x * x + y * y + z * z)
                    if abs(size - 1.0) <= 1e-3:
                        continue
                    vector = (0.0, 1.0, 0.0) if size < 1e-6 or not math.isfinite(size) else (x / size, y / size, z / size)
                    struct.pack_into("<3f", data, start + index * step, *vector)
                    fixed["normals"] += 1
            tangent_at = layout(attributes.get("TANGENT"), 4) if "TANGENT" in attributes else None
            if tangent_at and attributes["TANGENT"] not in done:
                done.add(attributes["TANGENT"])
                start, step, count = tangent_at
                for index in range(count):
                    x, y, z, w = struct.unpack_from("<4f", data, start + index * step)
                    size = math.sqrt(x * x + y * y + z * z)
                    if abs(size - 1.0) <= 1e-3 and w in (1.0, -1.0):
                        continue
                    if size < 1e-6 or not math.isfinite(size):
                        normal = (struct.unpack_from("<3f", data, normal_at[0] + index * normal_at[1])
                                  if normal_at and index < normal_at[2] else (0.0, 0.0, 0.0))
                        vector = _unit_across(normal)
                    else:
                        vector = (x / size, y / size, z / size)
                    struct.pack_into("<4f", data, start + index * step, *vector, -1.0 if w < 0 else 1.0)
                    fixed["tangents"] += 1
    if fixed["normals"] or fixed["tangents"]:
        temp = path.with_name(path.name + ".part")
        try:
            temp.write_bytes(data)
            # A viewer or virus scan holding the GLB open must not fail the repair.
            _replace(str(temp), path)
        finally:
            if temp.exists():
                temp.unlink()
    return fixed


def rewrite_json(source: Path, target: Path, doc: dict) -> Path:
    """Write `source` with `doc` as its JSON chunk; every other chunk is copied byte for byte."""
    data = Path(source).read_bytes()
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    chunks, offset = b"", 12
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from("<II", data, offset)
        payload = text if kind == CHUNK_JSON else data[offset + 8:offset + 8 + length]
        chunks += struct.pack("<II", len(payload), kind) + payload
        offset += 8 + length
    target = Path(target)
    target.write_bytes(struct.pack("<III", GLB_MAGIC, 2, 12 + len(chunks)) + chunks)
    return target


# Node names that mark a mesh as collision only: Godot's import hints (it ignores what a modelling program
# appends to a duplicate, as in "Crate-convcolonly.001") and the prefixes Unreal reads.
COLLISION_NAMES = {
    "godot": re.compile(r"^(?P<of>.*?)[-_$](?P<kind>(?:conv)?colonly)[\s\d._]*$", re.I),
    "unreal": re.compile(r"^(?P<kind>UCX|UBX|USP|UCP|MCDCX)_(?P<of>.+)$", re.I),
}


def collision_nodes(doc: dict) -> list[dict]:
    """Every mesh node whose name marks it as collision only: which engine's naming it uses, the mesh it is
    `of`, and whether it is meant to be `exact` (a triangle mesh) rather than convex."""
    rows = []
    for index, node in enumerate(doc.get("nodes", [])):
        name = str(node.get("name") or "")
        for engine, pattern in COLLISION_NAMES.items():
            match = pattern.match(name) if node.get("mesh") is not None else None
            if match:
                rows.append({"node": index, "name": name, "engine": engine, "of": match["of"], "exact": match["kind"].lower() == "colonly"})
                break
    return rows


def _remove_mesh_node(doc: dict, index: int) -> None:
    """Take a node's mesh out of the scene, and out of the file when nothing else uses it."""
    nodes = doc["nodes"]
    mesh = nodes[index].pop("mesh")
    if not nodes[index].get("children") and index not in _moved(doc):
        for holder, key in [(node, "children") for node in nodes] + [(scene, "nodes") for scene in doc.get("scenes", [])]:
            if index in holder.get(key, []):
                holder[key] = [item for item in holder[key] if item != index]
                if not holder[key]:
                    del holder[key]
    if any(node.get("mesh") == mesh for node in nodes):
        return
    del doc["meshes"][mesh]
    for node in nodes:
        if isinstance(node.get("mesh"), int) and node["mesh"] > mesh:
            node["mesh"] -= 1


def _moved(doc: dict) -> set[int]:
    """The nodes an animation moves, turns or scales."""
    targets = [channel.get("target") or {} for animation in doc.get("animations", []) for channel in animation.get("channels", [])]
    return {target["node"] for target in targets if target.get("path") in ("translation", "rotation", "scale") and target.get("node") is not None}


# How Unreal Engine 5.9 reads node names. Each of these characters becomes "_" (SanitizeName), names are compared without
# case, LOD0_Crate and LOD1_Crate are one mesh Crate, and what a program adds to a duplicate may follow the name of a mesh.
UNREAL_INVALID = re.compile("[\"' ,/.:|&!~\n\r\t@#(){}\\[\\]=;^%$`]")
UNREAL_LOD = re.compile(r"^lod\d+_(?=.)")
UNREAL_DUPLICATE = re.compile(r"(?:ncl|[\d_+-])*")


def _unreal_label(name) -> str:
    return UNREAL_INVALID.sub("_", str(name or "")).lower()


def _unreal_match(of: str, labels: dict[int, str]) -> list[int]:
    """The nodes among `labels` that Unreal takes for the mesh of a hull `UCX_<of>`, in its order: the same name, the name
    without its last _part, then each of these with a duplicate number on the mesh (House_01 for UCX_House)."""
    names = [name for name in (of, of.rpartition("_")[0]) if name]
    for exact in (True, False):
        for name in names:
            found = [index for index, label in labels.items() if label == name or not exact and label.startswith(name)
                     and UNREAL_DUPLICATE.fullmatch(label[len(name):])]
            if found:
                return found
    return []


def _unreal_meshes(doc: dict, hulls: set[int]) -> dict[int, dict]:
    """The mesh nodes as Unreal imports them: the `name` in the file, the `label` Unreal gives it, and whether it becomes
    a `static` mesh, the only kind that takes hulls. A skinned mesh and one an animation moves become skeletal. Of two
    nodes with one name the second gets a suffix, written here as "#", that no hull can name."""
    nodes = doc.get("nodes", [])
    joints = {joint for node in nodes if node.get("mesh") is not None and node.get("skin") is not None for joint in doc["skins"][node["skin"]]["joints"]}
    moved, stack = set(), list(_moved(doc))
    while stack:  # down from each animated node; a bone moves the skinned mesh and not what hangs on it
        index = stack.pop()
        if index not in moved and index not in joints:
            moved.add(index)
            stack += nodes[index].get("children", [])
    moving = {nodes[index].get("mesh") for index in moved if nodes[index].get("skin") is None}
    parents = {child: index for index, node in enumerate(nodes) for child in node.get("children", [])}
    found: dict = {}
    taken: set = set()
    levels: dict = {}
    for index, node in enumerate(nodes):
        label = _unreal_label(node.get("name"))
        if not label or label in taken:
            label += f"_#{index}"
        taken.add(label)
        if node.get("mesh") is not None:
            found[index] = {"name": str(node.get("name") or ""), "label": label, "static": node.get("skin") is None and node["mesh"] not in moving}
            if index not in hulls and UNREAL_LOD.match(label):
                levels.setdefault((parents.get(index), UNREAL_LOD.sub("", label)), []).append(index)
    for (_, label), group in levels.items():
        if len(group) > 1:  # one mesh with levels of detail, listed at its first node
            first = found[group[0]]
            first.update(name=first["name"][-len(label):], label=label, static=all(found[index]["static"] for index in group))
            for index in group[1:]:
                del found[index]
    return found


def name_collision(doc: dict, engine: str) -> dict:
    """Give the collision nodes of `doc` the names `engine` ("godot" or "unreal") reads, in place.

    Godot reads any `<name>-convcolonly`. Unreal gives `UCX_<name>` to the static mesh of that name and shows a hull
    without one as a visible mesh. So a hull Unreal places itself stays as it is, the others are named for the mesh they
    are `of` or for the only mesh there is, and a hull no single static mesh can take leaves the file.
    Returns {"renamed": [{"node", "from", "to"}], "removed": [the rows of collision_nodes, with "why"], "shared": [names
    of hulls that stay although several meshes have their name], "left": [names in a file of hulls alone]}."""
    rows, nodes = collision_nodes(doc), doc.get("nodes", [])
    result: dict = {"renamed": [], "removed": [], "shared": [], "left": []}

    def rename(index: int, name: str) -> None:
        result["renamed"].append({"node": index, "from": str(nodes[index].get("name") or ""), "to": name})
        nodes[index]["name"] = name

    if engine == "godot":
        for row in rows:
            if row["engine"] != "godot":
                rename(row["node"], f"{row['of']}-convcolonly")
        return result
    hulls = {row["node"] for row in rows}
    meshes = _unreal_meshes(doc, hulls)
    shown = {index: mesh for index, mesh in meshes.items() if index not in hulls}
    if not shown:
        result["left"] = [row["name"] for row in rows]
        return result
    names = {index: _unreal_label(mesh["name"]) for index, mesh in shown.items()}
    static = {index: mesh["label"] for index, mesh in shown.items() if mesh["static"]}
    homes: dict = {}
    for row in rows:
        of, hull = _unreal_label(row["of"]), meshes[row["node"]]
        meant = _unreal_match(of, names) or _unreal_match(UNREAL_LOD.sub("", of), names) or (list(shown) if len(shown) == 1 else [])
        placed = _unreal_match(hull["label"].partition("_")[2], static)[:1] if row["engine"] == "unreal" else []
        if not hull["static"] or meant and not static.keys() & meant:
            result["removed"].append({**row, "why": "skeletal"})
        elif placed and placed[0] in meant:
            result["shared"] += [row["name"]] if len(meant) > 1 else []
        elif len(meant) == 1:
            homes.setdefault(meant[0], []).append(row)
        else:
            result["removed"].append({**row, "why": "shared" if meant else "unnamed"})
    taken = {_unreal_label(node.get("name")) for node in nodes}
    for owner, group in homes.items():
        base = shown[owner]["name"] or "Mesh"
        if "#" in static[owner]:
            base = next(name for name in itertools.chain([base], (f"{base}_{number}" for number in itertools.count(2))) if _unreal_label(name) not in taken)
            rename(owner, base)
            static[owner] = _unreal_label(base)
            taken.add(static[owner])
        numbered = (f"{base}_{number:02d}" for number in itertools.count(1))
        options = itertools.chain([base] if len(group) == 1 else [], numbered)
        for row in group:
            name = next(name for name in options if _unreal_label(f"UCX_{name}") not in taken and _unreal_match(_unreal_label(name), static) == [owner])
            rename(row["node"], f"UCX_{name}")
            taken.add(_unreal_label(f"UCX_{name}"))
    for row in result["removed"]:
        _remove_mesh_node(doc, row["node"])
    return result


def compare_glb(before: Path, after: Path) -> dict:
    first = inspect_glb(before)
    second = inspect_glb(after)
    return {
        "before": first,
        "after": second,
        "delta": {
            "bytes": second["bytes"] - first["bytes"],
            "triangles": second["triangles"] - first["triangles"],
            "vertices": second["vertices"] - first["vertices"],
            "materials": second["materials"] - first["materials"],
            "textures": second["textures"] - first["textures"],
            "max_texture_size": second["max_texture_size"] - first["max_texture_size"],
            "skins": second["skins"] - first["skins"],
            "animations": second["animations"] - first["animations"],
        },
    }
