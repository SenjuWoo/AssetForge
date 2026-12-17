extends SceneTree

# Loaded by AssetForge's godot.physics step: drop the imported asset onto a floor
# with the project's physics engine (Jolt Physics, set in project.godot) and watch
# it come to rest. Collision comes from the asset's own collision nodes (Godot's
# -colonly/-convcolonly import hints) when it has them, else from one convex hull
# per mesh (Mesh.create_convex_shape). One AF_RESULT line carries the answer.
#
# User arguments (after `--`): drop height in metres, seconds to simulate, tilt in degrees.

var body: RigidBody3D
var points: Array = []          # collision points in the body's local space
var frame := 0
var max_frames := 600
var still := 0
var settled_frame := -1
var max_speed := 0.0
var lowest_seen := INF
var nan_seen := false
var source := "convex hull per mesh"
var shapes_used := 0
var extent := 1.0
var drop := 1.0

func _local_transform(node: Node3D, top: Node) -> Transform3D:
	var t := Transform3D.IDENTITY
	var cur: Node = node
	while cur != null and cur != top:
		if cur is Node3D:
			t = (cur as Node3D).transform * t
		cur = cur.get_parent()
	return t

func _shape_points(shape: Shape3D) -> Array:
	if shape is ConvexPolygonShape3D:
		return Array((shape as ConvexPolygonShape3D).points)
	if shape is ConcavePolygonShape3D:
		return Array((shape as ConcavePolygonShape3D).get_faces())
	if shape is BoxShape3D:
		var h: Vector3 = (shape as BoxShape3D).size * 0.5
		var out := []
		for x in [-1, 1]:
			for y in [-1, 1]:
				for z in [-1, 1]:
					out.append(Vector3(h.x * x, h.y * y, h.z * z))
		return out
	if shape is SphereShape3D:
		var r: float = (shape as SphereShape3D).radius
		return [Vector3(0, -r, 0), Vector3(0, r, 0), Vector3(r, 0, 0), Vector3(-r, 0, 0), Vector3(0, 0, r), Vector3(0, 0, -r)]
	return []

func _fail(message: String) -> void:
	print("AF_RESULT " + JSON.stringify({"ok": false, "error": message}))
	quit(1)

func _initialize() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() > 0:
		drop = float(args[0])
	if args.size() > 1:
		max_frames = int(float(args[1]) * Engine.physics_ticks_per_second)
	var tilt := 7.0
	if args.size() > 2:
		tilt = float(args[2])
	var packed = load("res://asset.glb")
	if packed == null:
		_fail("Godot could not load the imported scene")
		return
	var scene: Node = packed.instantiate()
	if scene == null:
		_fail("the imported scene could not be instantiated")
		return
	body = RigidBody3D.new()
	body.name = "AFDropBody"
	body.continuous_cd = true
	# The asset's own collision shapes (import hints), moved onto the falling body.
	for node in scene.find_children("*", "CollisionShape3D", true, false):
		var cs := node as CollisionShape3D
		if cs.shape == null:
			continue
		var copy := CollisionShape3D.new()
		copy.shape = cs.shape
		copy.transform = _local_transform(cs, scene)
		body.add_child(copy)
		shapes_used += 1
		for p in _shape_points(cs.shape):
			points.append(copy.transform * p)
	if shapes_used > 0:
		source = "the asset's collision nodes"
	else:
		for node in scene.find_children("*", "MeshInstance3D", true, false):
			var mi := node as MeshInstance3D
			if mi.mesh == null:
				continue
			var shape: ConvexPolygonShape3D = mi.mesh.create_convex_shape(true, true)
			if shape == null or shape.points.size() < 4:
				continue
			var copy := CollisionShape3D.new()
			copy.shape = shape
			copy.transform = _local_transform(mi, scene)
			body.add_child(copy)
			shapes_used += 1
			for p in shape.points:
				points.append(copy.transform * p)
	if shapes_used == 0 or points.is_empty():
		_fail("the asset has no collision node and no mesh to make a hull from")
		return
	var box := AABB(points[0], Vector3.ZERO)
	for p in points:
		box = box.expand(p)
	extent = max(box.size.x, max(box.size.y, box.size.z))
	body.rotation_degrees = Vector3(tilt, 0.0, tilt * 0.6)
	var low := INF
	for p in points:
		low = min(low, (body.basis * p).y)
	body.position = Vector3(0.0, drop - low, 0.0)
	var ground := StaticBody3D.new()
	ground.name = "AFFloor"
	var floor_shape := CollisionShape3D.new()
	var slab := BoxShape3D.new()
	var span: float = max(50.0, extent * 20.0)
	slab.size = Vector3(span, 1.0, span)
	floor_shape.shape = slab
	floor_shape.position = Vector3(0.0, -0.5, 0.0)
	ground.add_child(floor_shape)
	root.add_child(ground)
	root.add_child(body)
	scene.free()

func _lowest() -> float:
	var low := INF
	var t := body.global_transform
	for p in points:
		low = min(low, (t * p).y)
	return low

func _physics_process(_delta: float) -> bool:
	if body == null:
		return true
	frame += 1
	var v := body.linear_velocity
	var w := body.angular_velocity
	if is_nan(v.x) or is_nan(v.y) or is_nan(v.z) or is_nan(body.global_position.y):
		nan_seen = true
	max_speed = max(max_speed, v.length())
	var low := _lowest()
	lowest_seen = min(lowest_seen, low)
	if v.length() < 0.02 and w.length() < 0.05:
		still += 1
		if still >= 30 and settled_frame < 0:
			settled_frame = frame - 30
	else:
		still = 0
	if frame >= max_frames or nan_seen:
		var engine: Variant = ProjectSettings.get_setting("physics/3d/physics_engine", "DEFAULT")
		var result := {
			"ok": true,
			"physics_engine_setting": String(engine),
			# JoltPhysicsServer3D is registered only when Jolt is the running 3D engine
			# (checked: true with the setting, false without; get_class() says PhysicsServer3D either way).
			"jolt_registered": ClassDB.class_exists("JoltPhysicsServer3D"),
			"physics_server": "JoltPhysicsServer3D" if ClassDB.class_exists("JoltPhysicsServer3D") else PhysicsServer3D.get_class(),
			"ticks_per_second": Engine.physics_ticks_per_second,
			"frames": frame,
			"drop_height": drop,
			"collision_source": source,
			"shapes": shapes_used,
			"points": points.size(),
			"extent": extent,
			"settled_frame": settled_frame,
			"settled_seconds": (float(settled_frame) / Engine.physics_ticks_per_second) if settled_frame >= 0 else -1.0,
			"final_lowest": low,
			"lowest_seen": lowest_seen,
			"max_speed": max_speed,
			"final_speed": v.length(),
			"final_spin": w.length(),
			"final_position": [body.global_position.x, body.global_position.y, body.global_position.z],
			"sleeping": body.sleeping,
			"nan": nan_seen,
		}
		print("AF_RESULT " + JSON.stringify(result))
		quit(0)
		return true
	return false
