extends SceneTree
## AssetForge terrain-generate (target godot): load the written terrain scene in a fresh
## process and read heights and control ids back at the probe points.
##
## User args: scene res:// path, probes JSON file ({"origin": [x, z], "vertex_spacing": s,
## "probes": [[col, row], ...]}). Prints one AF_RESULT line.

func _initialize() -> void:
	_run.call_deferred()


func _done(result: Dictionary) -> void:
	print("AF_RESULT " + JSON.stringify(result))
	quit(0 if result.get("ok", false) else 1)


func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 2:
		_done({"ok": false, "error": "terrain3d_load.gd needs the scene path and the probes file"})
		return
	var packed = load(args[0])
	if not packed is PackedScene:
		_done({"ok": false, "error": "cannot load " + args[0]})
		return
	var cfg: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(args[1]))
	var terrain = packed.instantiate()
	root.add_child(terrain)
	await process_frame
	await process_frame
	if terrain.get_class() != "Terrain3D" or terrain.data == null:
		_done({"ok": false, "error": "the scene root is not a loaded Terrain3D (" + terrain.get_class() + ")"})
		return
	var origin: Array = cfg.get("origin", [0.0, 0.0])
	var spacing := float(cfg.get("vertex_spacing", 1.0))
	var probes := []
	for probe in cfg.get("probes", []):
		var pos := Vector3(float(origin[0]) + float(probe[0]) * spacing, 0.0, float(origin[1]) + float(probe[1]) * spacing)
		var value: int = terrain.data.get_control(pos)
		probes.append({"height": terrain.data.get_height(pos), "base": Terrain3DUtil.get_base(value)})
	_done({"ok": true, "regions": terrain.data.get_region_count(), "region_size": int(terrain.region_size),
		"vertex_spacing": float(terrain.vertex_spacing), "probes": probes})
