extends Node
# AssetForge: Material Maker command-line export waits for the local RenderingDevice
# (upstream issue RodZill4/material-maker#1506: parse_args.gd compiles its first
# compute shader before mm_renderer's rendering thread has created the device).

const TIMEOUT_MS : int = 30000

func _ready() -> void:
	var renderer : Node = get_node_or_null("/root/mm_renderer")
	if renderer == null:
		print("mm_wait_device: no /root/mm_renderer, not waiting")
		return
	var t0 : int = Time.get_ticks_msec()
	var device = null
	while Time.get_ticks_msec() - t0 < TIMEOUT_MS:
		var mutex : Mutex = renderer.get("rendering_mutex")
		if mutex != null and mutex.try_lock():
			var still_running : bool = renderer.get("rendering_thread_running")
			device = renderer.get("rendering_device")
			mutex.unlock()
			if device != null and not still_running:
				break
			device = null
		OS.delay_msec(5)
	print("mm_wait_device: device %s after %d ms" % [str(device), Time.get_ticks_msec() - t0])
