extends SceneTree
## AssetForge navmesh-check: bake a navigation mesh over res://asset.glb with Godot's
## NavigationServer3D (Recast) and write the baked polygons and the parsed source
## triangles to a JSON file. Python does the area, island and spawn maths.
##
## User args: out_json agent_radius agent_height max_slope max_climb cell_size cell_height save_path
## (save_path "-" = do not save). Prints one AF_RESULT line.

func _initialize() -> void:
	_run.call_deferred()


func _done(result: Dictionary) -> void:
	print("AF_RESULT " + JSON.stringify(result))
	quit(0 if result.get("ok", false) else 1)


func _vec_list(points: PackedVector3Array) -> Array:
	var flat := []
	flat.resize(points.size() * 3)
	for i in points.size():
		var p := points[i]
		flat[i * 3] = snappedf(p.x, 0.0001)
		flat[i * 3 + 1] = snappedf(p.y, 0.0001)
		flat[i * 3 + 2] = snappedf(p.z, 0.0001)
	return flat


func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() < 8:
		_done({"ok": false, "error": "navmesh_check.gd needs 8 arguments"})
		return
	var out_json := args[0]
	var scene: PackedScene = load("res://asset.glb")
	if scene == null:
		_done({"ok": false, "error": "Godot could not load the imported scene"})
		return
	var level := scene.instantiate()
	root.add_child(level)
	await process_frame

	var nav := NavigationMesh.new()
	nav.agent_radius = float(args[1])
	nav.agent_height = float(args[2])
	nav.agent_max_slope = float(args[3])
	nav.agent_max_climb = float(args[4])
	nav.cell_size = float(args[5])
	nav.cell_height = float(args[6])
	nav.geometry_parsed_geometry_type = NavigationMesh.PARSED_GEOMETRY_BOTH
	nav.geometry_source_geometry_mode = NavigationMesh.SOURCE_GEOMETRY_ROOT_NODE_CHILDREN

	var source := NavigationMeshSourceGeometryData3D.new()
	var started := Time.get_ticks_msec()
	NavigationServer3D.parse_source_geometry_data(nav, source, level)
	NavigationServer3D.bake_from_source_geometry_data(nav, source)
	var bake_ms := Time.get_ticks_msec() - started

	var polygons := []
	for i in nav.get_polygon_count():
		polygons.append(Array(nav.get_polygon(i)))
	var data := {
		"nav_vertices": _vec_list(nav.get_vertices()),
		"polygons": polygons,
		"source_vertices": [],
		"source_indices": Array(source.get_indices()),
	}
	var raw: PackedFloat32Array = source.get_vertices()
	var src := []
	src.resize(raw.size())
	for i in raw.size():
		src[i] = snappedf(raw[i], 0.0001)
	data["source_vertices"] = src

	var file := FileAccess.open(out_json, FileAccess.WRITE)
	if file == null:
		_done({"ok": false, "error": "cannot write " + out_json})
		return
	file.store_string(JSON.stringify(data))
	file.close()

	var saved := ""
	if args[7] != "-" and nav.get_polygon_count() > 0:
		var err := ResourceSaver.save(nav, args[7])
		saved = args[7] if err == OK else ""
		if err != OK:
			_done({"ok": false, "error": "could not save the navmesh: " + error_string(err)})
			return

	_done({
		"ok": true,
		"godot": Engine.get_version_info().string,
		"polygons": nav.get_polygon_count(),
		"vertices": nav.get_vertices().size(),
		"source_triangles": source.get_indices().size() / 3,
		"bake_ms": bake_ms,
		"saved": saved,
	})
