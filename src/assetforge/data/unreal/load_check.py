"""Run inside a second UnrealEditor-Cmd (-run=pythonscript): load what import_check.py
saved from disk and print AF_RESULT {json} with what each asset holds.

Sizes are in centimetres along Unreal's own axes; AssetForge compares them with the GLB.
"""
import json
import re

import unreal

FOLDER = "/Game/AFCheck"


def tag(asset, name):
    # Computed from the loaded object, not read back from the saved file.
    value = unreal.AssetRegistryHelpers.create_asset_data(asset).get_tag_value(name)
    return int(value) if value not in (None, "") else None


def slots(materials):
    return [{"slot": str(item.material_slot_name),
             "material": str(item.material_interface.get_name()) if item.material_interface else None} for item in materials]


def clip_number(asset):
    # Interchange notes which node of the file an asset was made from; for a clip that note ends with its number.
    source = asset.get_editor_property("asset_import_data")
    if not isinstance(source, unreal.InterchangeAssetImportData):
        return None
    number = re.search(r"_(\d+)$", str(source.get_editor_property("node_unique_id")))
    return int(number[1]) if number else None


def describe(asset):
    kind = str(asset.get_class().get_name())
    row = {"name": str(asset.get_name()), "class": kind}
    if kind == "StaticMesh":
        # The imported geometry; the render mesh of a Nanite asset is a reduced stand-in.
        source = asset.get_static_mesh_description(0)
        box = asset.get_bounding_box()
        row["triangles"] = int(source.get_triangle_count()) if source else int(asset.get_num_triangles(0))
        row["render_triangles"] = int(asset.get_num_triangles(0))
        row["nanite_triangles"] = tag(asset, "NaniteTriangles")
        row["box_cm"] = [[box.min.x, box.min.y, box.min.z], [box.max.x, box.max.y, box.max.z]]
        row["materials"] = slots(asset.get_editor_property("static_materials"))
    elif kind == "SkeletalMesh":
        bounds = asset.get_imported_bounds()
        origin, extent = bounds.origin, bounds.box_extent
        row["triangles"] = row["render_triangles"] = tag(asset, "Triangles")
        row["bones"] = tag(asset, "Bones")
        row["box_cm"] = [[origin.x - extent.x, origin.y - extent.y, origin.z - extent.z],
                         [origin.x + extent.x, origin.y + extent.y, origin.z + extent.z]]
        row["materials"] = slots(asset.get_editor_property("materials"))
    elif kind == "AnimSequence":
        row["seconds"] = round(float(asset.get_play_length()), 4)
        row["clip"] = clip_number(asset)
    return row


result = {"ok": False}
try:
    registry = unreal.AssetRegistryHelpers.get_asset_registry()
    registry.scan_paths_synchronous([FOLDER], True)
    rows, broken = [], []
    for data in registry.get_assets_by_path(FOLDER, recursive=True) or []:
        asset = data.get_asset()
        if asset is None:
            broken.append(str(data.package_name))
        else:
            rows.append(describe(asset))
    result.update({"ok": bool(rows) and not broken, "assets": rows})
    if broken:
        result["error"] = "saved assets that do not load: " + ", ".join(broken[:5])
    elif not rows:
        result["error"] = "no saved asset was found on disk"
except Exception as exc:  # noqa: BLE001 - reported to AssetForge as the failure
    result["error"] = f"{type(exc).__name__}: {exc}"
print("AF_RESULT " + json.dumps(result))
