"""glb-web: pack a GLB for browsers with gltfpack (meshopt geometry, quantization, KTX2 or WebP textures).

gltfpack writes; glTF-Transform's `inspect` proves the result decodes (it reads meshopt
buffers and KTX2/WebP images) and counts what it draws. Verdicts are pure and unit-tested.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from .. import glb
from ..util import run
from .base import Context, ProviderMissing, RunFailed, _base, _num_param, _provider, _worst

TEXTURE_MODES = {"ktx2": ["-tc"], "webp": ["-tw"], "keep": []}
TEXTURE_MIME = {"ktx2": "image/ktx2", "webp": "image/webp"}

# What a browser loader needs for each extension gltfpack can require.
LOADERS = {
    "EXT_meshopt_compression": "three.js: GLTFLoader.setMeshoptDecoder(MeshoptDecoder); Babylon.js: built in (decoder fetched from its CDN)",
    "KHR_mesh_quantization": "three.js r122+ and Babylon.js: built in",
    "KHR_texture_basisu": "three.js: GLTFLoader.setKTX2Loader(new KTX2Loader().setTranscoderPath(...).detectSupport(renderer)); "
                          "Babylon.js: built in (KTX2 transcoder fetched from its CDN)",
    "EXT_texture_webp": "three.js and Babylon.js: built in (every current browser decodes WebP)",
    "KHR_texture_transform": "three.js and Babylon.js: built in",
    "KHR_materials_emissive_strength": "three.js and Babylon.js: built in",
}


def json_chunk(path: Path) -> dict:
    """The GLB's JSON document (names, extensions, images); buffers are not decoded."""
    doc, _, _ = glb._parse(path)
    return doc


def parse_inspect(text: str) -> dict[str, list[dict]]:
    """Sections of `gltf-transform inspect --format csv` as lists of row dicts."""
    sections: dict[str, list[dict]] = {}
    name, block = None, []

    def flush():
        lines = [line for line in block if line.strip()]
        if name and lines:
            sections[name] = list(csv.DictReader(io.StringIO("\n".join(lines))))

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("─"):
            continue
        if "," not in line and line.upper() == line and line.replace(" ", "").isalpha():
            flush()
            name, block = line.lower(), []
            continue
        block.append(line)
    flush()
    return sections


def drawn_triangles(sections: dict[str, list[dict]]) -> int | None:
    """Triangles drawn by the default scene, from the MESHES section (glPrimitives x instances)."""
    rows = sections.get("meshes")
    if rows is None:
        return None
    total = 0
    for row in rows:
        try:
            if (row.get("mode") or "TRIANGLES").startswith("TRIANGLE"):
                total += int(row.get("glPrimitives") or 0) * max(int(row.get("instances") or 1), 1)
        except ValueError:
            return None
    return total


def names(doc: dict, key: str) -> list[str]:
    return [item.get("name") for item in doc.get(key) or [] if isinstance(item, dict) and item.get("name")]


def web_verdict(*, textures: str, simplify: float, source_bytes: int, out_bytes: int, source_doc: dict, out_doc: dict,
                decode: dict | None) -> list[dict]:
    """Checks for one gltfpack result. `decode` is None when glTF-Transform is not installed,
    else {"ok", "error", "source_triangles", "out_triangles"}."""
    checks = []
    smaller = out_bytes < source_bytes
    checks.append({"id": "WEB-PACK", "status": "PASS" if smaller else "WARNING",
                   "detail": f"{source_bytes:,} -> {out_bytes:,} bytes ({100.0 * out_bytes / max(source_bytes, 1):.0f}%)"
                             + ("" if smaller else "; the packed file is not smaller")})

    if decode is None:
        checks.append({"id": "WEB-DECODE", "status": "NOT_TESTED",
                       "detail": "glTF-Transform is not installed, so nothing decoded the packed file "
                                 "(install.ps1 -WithNodeTools adds it)"})
    elif not decode.get("ok"):
        checks.append({"id": "WEB-DECODE", "status": "FAIL",
                       "detail": f"glTF-Transform could not read the packed file: {decode.get('error', '')[:300]}"})
    else:
        problems = []
        src_tris, out_tris = decode.get("source_triangles"), decode.get("out_triangles")
        if simplify >= 1.0 and src_tris is not None and out_tris is not None and src_tris != out_tris:
            problems.append(f"{out_tris} triangles drawn, the source draws {src_tris}")
        lost_nodes = sorted(set(names(source_doc, "nodes")) - set(names(out_doc, "nodes")))
        lost_mats = sorted(set(names(source_doc, "materials")) - set(names(out_doc, "materials")))
        if lost_nodes:
            problems.append(f"node names lost: {', '.join(lost_nodes[:6])}")
        if lost_mats:
            problems.append(f"material names lost: {', '.join(lost_mats[:6])}")
        tri_text = (f"{out_tris:,} triangles drawn" + (f" of {src_tris:,}" if simplify < 1.0 and src_tris else
                                                       (" as in the source" if src_tris == out_tris else "")))
        checks.append({"id": "WEB-DECODE", "status": "FAIL" if problems else "PASS",
                       "detail": "glTF-Transform decodes it: " + tri_text
                                 + f"; {len(names(out_doc, 'nodes'))} named node(s) and {len(names(out_doc, 'materials'))} "
                                   "material name(s) kept (gltfpack drops mesh names; engines and three.js use node names)"
                                 + (f"; {'; '.join(problems)}" if problems else "")})

    required = list(out_doc.get("extensionsRequired") or [])
    unknown = [ext for ext in required if ext not in LOADERS]
    lines = [f"{ext} ({LOADERS.get(ext, 'no known browser loader')})" for ext in required]
    checks.append({"id": "WEB-EXT", "status": "WARNING" if unknown else "PASS",
                   "detail": ("required: " + "; ".join(lines) if lines else "no required extensions")
                             + ". This file is for the web: Godot and Unreal refuse meshopt geometry and Unity needs extra "
                               "packages, so engines take the glb-optimize output"})

    images = [image for image in out_doc.get("images") or [] if isinstance(image, dict)]
    if not images:
        checks.append({"id": "WEB-TEXTURES", "status": "PASS", "detail": "no images in the asset"})
    elif textures == "keep":
        kinds = sorted({image.get("mimeType") or Path(str(image.get("uri", ""))).suffix or "?" for image in images})
        checks.append({"id": "WEB-TEXTURES", "status": "PASS",
                       "detail": f"{len(images)} image(s) kept as they were ({', '.join(kinds)})"})
    else:
        want = TEXTURE_MIME[textures]
        wrong = [str(image.get("name") or index) for index, image in enumerate(images) if image.get("mimeType") != want]
        checks.append({"id": "WEB-TEXTURES", "status": "FAIL" if wrong else "PASS",
                       "detail": f"{len(images) - len(wrong)} of {len(images)} image(s) are {want}"
                                 + (f"; not converted: {', '.join(wrong[:6])}" if wrong else "")})
    checks.append({"id": "GLB-014", "status": "NOT_TESTED",
                   "detail": "official and structural glTF validation are not run on the packed file: they do not decode "
                             "meshopt buffers and read quantized ranges as metres, which gives false findings; "
                             "WEB-DECODE is the read-back check"})
    checks.append({"id": "WEB-RENDER", "status": "NOT_TESTED",
                   "detail": "not rendered in a browser; open it in a three.js or Babylon.js viewer with the loaders in LOADER.md"})
    return checks


def loader_note(name: str, required: list[str]) -> str:
    rows = "\n".join(f"- `{ext}`: {LOADERS.get(ext, 'no known browser loader')}" for ext in required) or "- none"
    return f"""# Loading {name} on the web

Required glTF extensions:

{rows}

## three.js

```js
import {{ GLTFLoader }} from 'three/addons/loaders/GLTFLoader.js';
import {{ KTX2Loader }} from 'three/addons/loaders/KTX2Loader.js';
import {{ MeshoptDecoder }} from 'three/addons/libs/meshopt_decoder.module.js';

const ktx2 = new KTX2Loader().setTranscoderPath('three/addons/libs/basis/').detectSupport(renderer);
const loader = new GLTFLoader().setKTX2Loader(ktx2).setMeshoptDecoder(MeshoptDecoder);
loader.load('{name}', (gltf) => scene.add(gltf.scene));
```

Copy `three/examples/jsm/libs/basis/` (basis_transcoder.js and .wasm) next to your page and point
`setTranscoderPath` at it.

## Babylon.js

`BABYLON.SceneLoader.Append('', '{name}', scene)` with `@babylonjs/loaders` loaded. Meshopt and KTX2 decoders are
fetched from the Babylon CDN by default; self-host them through `BABYLON.MeshoptCompression.Configuration` and
`BABYLON.KhronosTextureContainer2.URLConfig` for offline pages.

## Game engines

Godot and Unreal refuse meshopt geometry, Unreal also KTX2 and WebP textures, and Unity needs extra packages and reads
no WebP. Ship the `glb-optimize` output to engines.
"""


def _inspect(gltf_transform: dict, path: Path, timeout: float) -> dict:
    command = list(gltf_transform.get("command") or [gltf_transform["path"]]) + ["inspect", str(path), "--format", "csv"]
    result = run(command, timeout=timeout)
    if result.get("timed_out"):
        return {"ok": False, "error": "glTF-Transform inspect timed out"}
    if result["returncode"] != 0:
        return {"ok": False, "error": (result.get("stderr") or result.get("stdout") or "")[-600:]}
    return {"ok": True, "sections": parse_inspect(result.get("stdout") or "")}


def _glb_web(ctx: Context) -> dict:
    provider = _provider(ctx, "gltfpack")
    source = Path(ctx.mesh())
    params = ctx.params
    textures = str(params.get("textures") or "ktx2").lower()
    if textures not in TEXTURE_MODES:
        raise RunFailed("textures must be ktx2, webp or keep")
    quality = int(_num_param(params, "texture_quality", 8, 1, 10))
    limit = int(_num_param(params, "texture_limit", 0, 0, 16384))
    simplify = _num_param(params, "simplify", 1.0, 0.01, 1.0)
    timeout = float(params.get("timeout") or 300)
    base = _base(source)
    target = ctx.asset.path("outputs", f"{base}-web.glb")
    report = ctx.asset.path("outputs", f"{base}-gltfpack.json")
    command = [provider["path"], "-i", str(source), "-o", str(target), "-cc", "-kn", "-km", "-ke",
               "-r", str(report), *TEXTURE_MODES[textures]]
    if textures != "keep":
        command += ["-tq", str(quality)]
        if limit:
            command += ["-tl", str(limit)]
    if simplify < 1.0:
        command += ["-si", f"{simplify:g}"]
    ctx.job.log("gltfpack: " + " ".join(command))
    result = run(command, timeout=timeout, cwd=ctx.project.root)
    output = (result.get("stderr") or "") + (result.get("stdout") or "")
    if result.get("timed_out"):
        raise RunFailed("gltfpack timed out")
    if result["returncode"] != 0 or not target.is_file():
        raise RunFailed(f"gltfpack exited {result['returncode']}: {output[-800:]}")
    if "built without BasisU" in output:
        raise RunFailed("this gltfpack was built without BasisU support; use the pinned build (`assetforge tool-setup gltfpack`)")

    source_doc, out_doc = json_chunk(source), json_chunk(target)
    decode = None
    try:
        gltf_transform = _provider(ctx, "gltf-transform")
    except ProviderMissing:  # optional reader; WEB-DECODE says NOT_TESTED
        gltf_transform = None
    if gltf_transform:
        packed = _inspect(gltf_transform, target, timeout)
        if packed["ok"]:
            original = _inspect(gltf_transform, source, timeout)
            decode = {"ok": True, "out_triangles": drawn_triangles(packed["sections"]),
                      "source_triangles": drawn_triangles(original["sections"]) if original["ok"] else None}
        else:
            decode = packed

    checks = web_verdict(textures=textures, simplify=simplify, source_bytes=source.stat().st_size,
                         out_bytes=target.stat().st_size, source_doc=source_doc, out_doc=out_doc, decode=decode)
    loader = ctx.asset.path("outputs", "LOADER.md")
    loader.write_text(loader_note(target.name, list(out_doc.get("extensionsRequired") or [])), encoding="utf-8")
    ctx.outputs["mesh"] = target
    ctx.outputs["web"] = {"command": command[1:], "textures": textures, "bytes": target.stat().st_size,
                          "decode": {k: v for k, v in (decode or {}).items() if k != "sections"}}
    ctx.artifact(target, "mesh", "web (meshopt)")
    ctx.artifact(loader, "report", "LOADER.md")
    if report.is_file():
        ctx.artifact(report, "report", "gltfpack report")
    ctx.asset.set_primary("mesh", target)
    for check in checks:
        ctx.validation.append({"artifact": target.name, **check})
    status = _worst(check["status"] for check in checks)
    return {"status": status, "detail": checks[0]["detail"] + f", textures {textures}"
                                        + ("" if status != "FAIL" else
                                           "; FAIL: " + ", ".join(c["id"] for c in checks if c["status"] == "FAIL"))}

