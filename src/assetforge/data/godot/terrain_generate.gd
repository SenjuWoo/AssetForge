extends SceneTree
## AssetForge terrain-generate: sample Godot's FastNoiseLite layers over a size x size grid
## in world metres and write each layer as little-endian float32 (row = +Z, column = +X).
##
## User args: settings_json_path. The settings file holds
##   {"size": int, "cell_m": float, "layers": [{"name", "out", "seed", "noise_type",
##    "frequency" (1/m), "fractal_type", "octaves", "lacunarity", "gain",
##    "weighted_strength", "warp" (m), "warp_frequency" (1/m)}]}
## Prints one AF_RESULT line.

func _initialize() -> void:
	_run.call_deferred()


func _done(result: Dictionary) -> void:
	print("AF_RESULT " + JSON.stringify(result))
	quit(0 if result.get("ok", false) else 1)


func _noise(cfg: Dictionary) -> FastNoiseLite:
	var n := FastNoiseLite.new()
	n.seed = int(cfg.get("seed", 1))
	n.noise_type = int(cfg.get("noise_type", FastNoiseLite.TYPE_SIMPLEX_SMOOTH))
	n.frequency = float(cfg.get("frequency", 0.001))
	n.fractal_type = int(cfg.get("fractal_type", FastNoiseLite.FRACTAL_FBM))
	n.fractal_octaves = int(cfg.get("octaves", 5))
	n.fractal_lacunarity = float(cfg.get("lacunarity", 2.0))
	n.fractal_gain = float(cfg.get("gain", 0.5))
	n.fractal_weighted_strength = float(cfg.get("weighted_strength", 0.0))
	var warp := float(cfg.get("warp", 0.0))
	if warp > 0.0:
		n.domain_warp_enabled = true
		n.domain_warp_type = FastNoiseLite.DOMAIN_WARP_SIMPLEX
		n.domain_warp_amplitude = warp
		n.domain_warp_frequency = float(cfg.get("warp_frequency", n.frequency))
		n.domain_warp_fractal_type = FastNoiseLite.DOMAIN_WARP_FRACTAL_PROGRESSIVE
		n.domain_warp_fractal_octaves = 3
	return n


func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.is_empty():
		_done({"ok": false, "error": "terrain_generate.gd needs the settings file path"})
		return
	var text := FileAccess.get_file_as_string(args[0])
	var parsed = JSON.parse_string(text)
	if not parsed is Dictionary:
		_done({"ok": false, "error": "the settings file is not a JSON object"})
		return
	var cfg: Dictionary = parsed
	var size := int(cfg.get("size", 0))
	var cell := float(cfg.get("cell_m", 1.0))
	if size < 2 or size > 8192:
		_done({"ok": false, "error": "size must be 2-8192"})
		return
	var started := Time.get_ticks_msec()
	var written := []
	for layer in cfg.get("layers", []):
		var noise := _noise(layer)
		var values := PackedFloat32Array()
		values.resize(size * size)
		var i := 0
		for row in size:
			var z := row * cell
			for col in size:
				values[i] = noise.get_noise_2d(col * cell, z)
				i += 1
		var file := FileAccess.open(str(layer.get("out", "")), FileAccess.WRITE)
		if file == null:
			_done({"ok": false, "error": "cannot write " + str(layer.get("out", ""))})
			return
		file.store_buffer(values.to_byte_array())
		file.close()
		written.append(str(layer.get("name", "")))
	_done({"ok": true, "godot": Engine.get_version_info().string, "layers": written,
		"sample_ms": Time.get_ticks_msec() - started})
