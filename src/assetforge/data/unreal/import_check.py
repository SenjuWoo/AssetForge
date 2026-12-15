"""Run inside UnrealEditor-Cmd (-run=pythonscript): import one GLB through
Interchange and print AF_RESULT {json} for AssetForge.

AF_GLB is the copied input file (never the user's original). Saved assets land
under Content/AFCheck/<name>/ inside the throwaway project; AssetForge reads
the classes from this line and deletes the project afterwards.
"""
import json
import os

import unreal

src = os.environ.get("AF_GLB", "")
result = {"ok": False, "source": src}
try:
    task = unreal.AssetImportTask()
    task.filename = src
    task.destination_path = "/Game/AFCheck"
    task.destination_name = "asset"
    task.automated = True
    task.replace_existing = True
    task.save = True
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    paths = [str(item) for item in (task.get_editor_property("imported_object_paths") or [])]
    objects = task.get_objects() or []
    result.update({
        "ok": bool(paths or objects),
        "imported": paths,
        "objects": [str(item.get_name()) for item in objects],
        "classes": [str(item.get_class().get_name()) for item in objects],
    })
except Exception as exc:  # noqa: BLE001 - reported to AssetForge as the failure
    result["error"] = f"{type(exc).__name__}: {exc}"
print("AF_RESULT " + json.dumps(result))
