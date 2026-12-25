// Turns the collision meshes of an imported model into Mesh Colliders. Put this file in an Editor folder, once per
// project, select the model in the Project window and run Tools > AssetForge > Make Colliders. It writes
// "<model> colliders.prefab" beside the model: a prefab variant, so a new import of the model reaches it. Run it again
// after such an import: in an existing prefab it changes only the collision meshes that are still shown.
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEditor;
using UnityEngine;

public static class AssetForgeColliders
{
    static readonly Regex Convex = new Regex(@"[-_$]convcolonly[\s\d._]*$|^(UCX|UBX|USP|UCP|MCDCX)_", RegexOptions.IgnoreCase);
    static readonly Regex Exact = new Regex(@"[-_$]colonly[\s\d._]*$", RegexOptions.IgnoreCase);

    [MenuItem("Tools/AssetForge/Make Colliders", true)]
    static bool Selected()
    {
        return Selection.activeObject is GameObject && AssetDatabase.Contains(Selection.activeObject);
    }

    [MenuItem("Tools/AssetForge/Make Colliders")]
    static void MakeSelected()
    {
        Debug.Log(Make(AssetDatabase.GetAssetPath(Selection.activeObject)));
    }

    public static string Make(string modelPath)
    {
        var model = AssetDatabase.LoadAssetAtPath<GameObject>(modelPath);
        if (model == null)
            return "No model at " + modelPath;
        var target = Path.ChangeExtension(modelPath, null) + " colliders.prefab";
        var exists = AssetDatabase.LoadAssetAtPath<GameObject>(target) != null;
        var copy = exists ? PrefabUtility.LoadPrefabContents(target) : (GameObject)PrefabUtility.InstantiatePrefab(model);
        try
        {
            var hulls = copy.GetComponentsInChildren<MeshFilter>(true)
                .Where(filter => Convex.IsMatch(filter.name) || Exact.IsMatch(filter.name)).ToArray();
            foreach (var filter in hulls)
            {
                var collider = filter.gameObject.AddComponent<MeshCollider>();
                collider.convex = Convex.IsMatch(filter.name);
                collider.sharedMesh = filter.sharedMesh;
                Object.DestroyImmediate(filter.GetComponent<MeshRenderer>());
                Object.DestroyImmediate(filter);
            }
            if (hulls.Length == 0)
                return (exists ? "No new collision meshes in " : "No collision meshes in ") + modelPath;
            PrefabUtility.SaveAsPrefabAsset(copy, target);
            return hulls.Length + " collider(s) in " + target;
        }
        finally
        {
            if (exists)
                PrefabUtility.UnloadPrefabContents(copy);
            else
                Object.DestroyImmediate(copy);
        }
    }
}
