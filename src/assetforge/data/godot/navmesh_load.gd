extends SceneTree
## AssetForge navmesh-check: prove a saved NavigationMesh resource loads.
## User arg: path to the .tres. Prints one AF_RESULT line.

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	var nav = load(args[0]) if args.size() > 0 else null
	var ok: bool = nav is NavigationMesh
	print("AF_RESULT " + JSON.stringify({
		"ok": ok,
		"polygons": nav.get_polygon_count() if ok else 0,
		"error": "" if ok else "the saved file is not a NavigationMesh",
	}))
	quit(0 if ok else 1)
