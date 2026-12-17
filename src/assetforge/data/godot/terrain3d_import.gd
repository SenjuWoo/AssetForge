extends SceneTree
## AssetForge terrain-generate (target godot): import heights and a control map into
## Terrain3D region files.
##
## User args: settings_json_path. The settings file holds
##   {"size": int, "region_size": int, "vertex_spacing": float, "origin": [x, z],
##    "heights": path to little-endian float32 metres (row = +Z),
##    "control": path to little-endian uint32 Terrain3D control values,
##    "data_dir": absolute folder for the region files,
##    "probes": [[col, row], ...]}
## Terrain3D must be in the project (res://addons/terrain_3d) and imported once.
## Prints one AF_RESULT line: regions written, probe heights and control ids as Terrain3D
## reads them back, and the encoder's own bits for ids 0-3 (to check AssetForge's encoding).

func _initialize() -> void:
	_run.call_deferred()


func _done(result: Dictionary) -> void:
	print("AF_RESULT " + JSON.stringify(result))
	quit(0 if result.get("ok", false) else 1)


func _image(path: String, size: int) -> Image:
	var bytes := FileAccess.get_file_as_bytes(path)
	if bytes.size() != size * size * 4:
		return null
	return Image.create_from_data(size, size, false, Image.FORMAT_RF, bytes)


func _run() -> void:
	if not ClassDB.class_exists("Terrain3D"):
		_done({"ok": false, "error": "the Terrain3D extension is not loaded (res://addons/terrain_3d)"})
		return
	var args := OS.get_cmdline_user_args()
	var parsed = JSON.parse_string(FileAccess.get_file_as_string(args[0] if args.size() > 0 else ""))
	if not parsed is Dictionary:
		_done({"ok": false, "error": "the settings file is not a JSON object"})
		return
	var cfg: Dictionary = parsed
	var size := int(cfg["size"])
	var spacing := float(cfg.get("vertex_spacing", 1.0))
	var heights := _image(str(cfg["heights"]), size)
	var control := _image(str(cfg["control"]), size)
	if heights == null or control == null:
		_done({"ok": false, "error": "heights or control file is not size x size x 4 bytes"})
		return
	var started := Time.get_ticks_msec()
	var terrain = ClassDB.instantiate("Terrain3D")
	terrain.name = "Terrain3D"
	terrain.region_size = int(cfg["region_size"])
	terrain.vertex_spacing = spacing
	terrain.collision_mode = 0
	var data_dir := str(cfg["data_dir"])
	DirAccess.make_dir_recursive_absolute(data_dir)
	root.add_child(terrain)
	await process_frame
	if terrain.data == null:
		_done({"ok": false, "error": "Terrain3D.data is null after a frame"})
		return
	terrain.material.auto_shader_enabled = false
	var origin: Array = cfg.get("origin", [0.0, 0.0])
	var at := Vector3(float(origin[0]), 0.0, float(origin[1]))
	var images: Array[Image] = [heights, control, null]
	terrain.data.import_images(images, at, 0.0, 1.0)
	terrain.data.save_directory(data_dir)
	var probes := []
	for probe in cfg.get("probes", []):
		var pos := at + Vector3(float(probe[0]) * spacing, 0.0, float(probe[1]) * spacing)
		var value: int = terrain.data.get_control(pos)
		probes.append({"height": terrain.data.get_height(pos), "base": Terrain3DUtil.get_base(value),
			"overlay": Terrain3DUtil.get_overlay(value), "blend": Terrain3DUtil.get_blend(value)})
	var encoded := []
	for id in 4:
		encoded.append([Terrain3DUtil.enc_base(id), Terrain3DUtil.enc_overlay(id), Terrain3DUtil.enc_blend(id * 60)])
	_done({"ok": true, "regions": terrain.data.get_region_count(), "probes": probes, "encoded": encoded,
		"godot": Engine.get_version_info().string, "terrain3d": str(terrain.get_version()) if terrain.has_method("get_version") else "",
		"import_ms": Time.get_ticks_msec() - started})
