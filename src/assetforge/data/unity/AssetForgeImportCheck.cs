// Run by `assetforge engine-check --engine unity` in a second editor process: load the
// GLB that the first process imported, instantiate it and count what it holds. One
// AF_RESULT line carries the answer; the exit code says whether Unity could load it.
using System;
using System.Collections.Generic;
using System.Linq;
using UnityEditor;
using UnityEngine;

public static class AssetForgeImportCheck
{
    const string AssetPath = "Assets/asset.glb";

    [Serializable]
    class Count
    {
        public string name;
        public int count;
    }

    [Serializable]
    class Result
    {
        public bool ok;
        public string error = "";
        public string importer = "";
        public List<Count> nodes = new List<Count>();
        public int meshes;
        public int skeletons;
        public List<string> animations = new List<string>();
        public int triangles;
        public int material_slots;
        public int empty_material_slots;
        public List<string> shaders = new List<string>();
        public bool measured;
        public float[] size_m = new float[3];
        public List<string> import_log = new List<string>();
    }

    public static void Run()
    {
        var result = new Result();
        try
        {
            Check(result);
        }
        catch (Exception exception)
        {
            result.ok = false;
            result.error = exception.GetType().Name + ": " + exception.Message;
        }
        Debug.LogFormat(LogType.Log, LogOption.NoStacktrace, null, "{0}", "AF_RESULT " + JsonUtility.ToJson(result));
        EditorApplication.Exit(result.ok ? 0 : 1);
    }

    static void Check(Result result)
    {
        var importer = AssetImporter.GetAtPath(AssetPath);
        result.importer = importer == null ? "" : importer.GetType().FullName;
        ReadImportLog(importer, result);
        var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(AssetPath);
        if (prefab == null)
        {
            result.error = "the import produced no scene object";
            return;
        }
        var root = UnityEngine.Object.Instantiate(prefab);
        if (root == null)
        {
            result.error = "the imported scene could not be instantiated";
            return;
        }

        var kinds = root.GetComponentsInChildren<Component>(true).Where(item => item != null).GroupBy(item => item.GetType().Name);
        foreach (var kind in kinds.OrderBy(item => item.Key, StringComparer.Ordinal))
            result.nodes.Add(new Count { name = kind.Key, count = kind.Count() });

        var low = Vector3.positiveInfinity;
        var high = Vector3.negativeInfinity;
        var skeletons = new List<Transform[]>();
        var points = new List<Vector3>();
        var unreadable = false;
        foreach (var renderer in root.GetComponentsInChildren<Renderer>(true))
        {
            var skinned = renderer as SkinnedMeshRenderer;
            var filter = renderer.GetComponent<MeshFilter>();
            var mesh = skinned != null ? skinned.sharedMesh : filter != null ? filter.sharedMesh : null;
            if (mesh == null)
                continue;
            result.meshes++;
            for (var index = 0; index < mesh.subMeshCount; index++)
                if (mesh.GetTopology(index) == MeshTopology.Triangles)
                    result.triangles += (int)(mesh.GetIndexCount(index) / 3);
            foreach (var material in renderer.sharedMaterials)
            {
                result.material_slots++;
                if (material == null)
                    result.empty_material_slots++;
                else if (!result.shaders.Contains(material.shader.name))
                    result.shaders.Add(material.shader.name);
            }
            if (skinned != null && skinned.bones.Length > 0)
            {
                if (!skeletons.Any(bones => bones.SequenceEqual(skinned.bones)))
                    skeletons.Add(skinned.bones);
                // Measured without its blend shapes, as an unskinned mesh is.
                for (var shape = 0; shape < mesh.blendShapeCount; shape++)
                    skinned.SetBlendShapeWeight(shape, 0);
                // The stored vertices are not in the pose the bones put the mesh in.
                mesh = new Mesh();
                skinned.BakeMesh(mesh, true);
            }
            unreadable |= !mesh.isReadable;
            if (!mesh.isReadable)
                continue;
            // Meshes may share one list of vertices, so only those this mesh draws count.
            var used = new HashSet<int>();
            for (var index = 0; index < mesh.subMeshCount; index++)
                used.UnionWith(mesh.GetIndices(index));
            mesh.GetVertices(points);
            foreach (var index in used)
            {
                var placed = renderer.transform.TransformPoint(points[index]);
                low = Vector3.Min(low, placed);
                high = Vector3.Max(high, placed);
                result.measured = true;
            }
        }
        result.skeletons = skeletons.Count;
        result.measured &= !unreadable;
        if (result.measured)
            result.size_m = new[] { high.x - low.x, high.y - low.y, high.z - low.z };

        foreach (var clip in AssetDatabase.LoadAllAssetsAtPath(AssetPath).OfType<AnimationClip>())
            result.animations.Add(clip.name);
        UnityEngine.Object.DestroyImmediate(root);
        result.ok = true;
    }

    // Why the first process could not import the file: glTFast keeps its messages with the asset.
    static void ReadImportLog(AssetImporter importer, Result result)
    {
        var items = importer == null ? null : new SerializedObject(importer).FindProperty("reportItems");
        if (items == null || !items.isArray)
            return;
        for (var index = 0; index < items.arraySize; index++)
        {
            var item = items.GetArrayElementAtIndex(index);
            var type = item.FindPropertyRelative("type");
            var code = item.FindPropertyRelative("code");
            var messages = item.FindPropertyRelative("messages");
            if (type == null || (type.intValue != (int)LogType.Error && type.intValue != (int)LogType.Exception))
                continue;
            var words = new List<string>();
            if (code != null && code.enumValueIndex > 0)
                words.Add(code.enumNames[code.enumValueIndex]);
            for (var part = 0; messages != null && part < messages.arraySize; part++)
                words.Add(messages.GetArrayElementAtIndex(part).stringValue);
            result.import_log.Add(string.Join(" ", words));
        }
    }
}
