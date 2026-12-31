"""Build Blender mesh objects from parsed GaRAGEs geometry data."""

from __future__ import annotations

import bpy

from ..formats.wdr import WDRAsset, WDRGeometry
from ..formats.wft import WFTData


def build_geometry_object(
    collection: bpy.types.Collection,
    geometry: WDRGeometry,
    name: str,
    import_normals: bool = True,
    import_skin_weights: bool = True,
) -> bpy.types.Object:
    """Create one Blender mesh object from a parsed WDR geometry."""
    vertices = [vertex.position for vertex in geometry.vertices]
    faces = list(geometry.triangles)

    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()

    if geometry.vertices:
        mesh.polygons.foreach_set(
            "use_smooth",
            [True] * len(mesh.polygons),
        )

        if import_normals and len(mesh.loops):
            mesh.normals_split_custom_set(
                [
                    geometry.vertices[loop.vertex_index].normal
                    for loop in mesh.loops
                ]
            )

        color_attribute = mesh.color_attributes.new(
            name="GTAIV_Color",
            type="FLOAT_COLOR",
            domain="POINT",
        )
        for vertex_index, vertex in enumerate(geometry.vertices):
            color_attribute.data[vertex_index].color = vertex.color

        if any(vertex.tangent is not None for vertex in geometry.vertices):
            tangent_attribute = mesh.attributes.new(
                name="GTAIV_Tangent",
                type="FLOAT_VECTOR",
                domain="POINT",
            )
            tangent_sign_attribute = mesh.attributes.new(
                name="GTAIV_TangentSign",
                type="FLOAT",
                domain="POINT",
            )

            for vertex_index, vertex in enumerate(geometry.vertices):
                if vertex.tangent is None:
                    continue

                tangent_attribute.data[vertex_index].vector = (
                    vertex.tangent[0],
                    vertex.tangent[1],
                    vertex.tangent[2],
                )
                tangent_sign_attribute.data[vertex_index].value = (
                    vertex.tangent[3]
                )

        uv_layer = mesh.uv_layers.new(name="UVMap")
        for polygon in mesh.polygons:
            for loop_index in polygon.loop_indices:
                vertex_index = mesh.loops[loop_index].vertex_index
                u, v = geometry.vertices[vertex_index].uv
                uv_layer.data[loop_index].uv = (u, 1.0 - v)

    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)

    if import_skin_weights:
        _add_skin_vertex_groups(obj, geometry)

    return obj


def _add_skin_vertex_groups(
    obj: bpy.types.Object,
    geometry: WDRGeometry,
) -> None:
    """Create one vertex group per referenced skeleton bone."""
    vertices_by_bone_and_weight: dict[int, dict[float, list[int]]] = {}
    for vertex_index, vertex in enumerate(geometry.vertices):
        for bone_index, weight in vertex.skin_influences:
            weight_groups = vertices_by_bone_and_weight.setdefault(bone_index, {})
            weight_groups.setdefault(weight, []).append(vertex_index)

    for bone_index, weight_groups in sorted(vertices_by_bone_and_weight.items()):
        vertex_group = obj.vertex_groups.new(name=f"Bone_{bone_index:03d}")
        for weight, vertex_indices in weight_groups.items():
            vertex_group.add(vertex_indices, weight, "REPLACE")

    if vertices_by_bone_and_weight:
        obj["GTAIV_Skinned"] = True
        obj["GTAIV_BonePalette"] = list(geometry.bone_palette)


def build_wdr_collection(
    asset: WDRAsset,
    parent: bpy.types.Collection | None = None,
    import_normals: bool = True,
    import_skin_weights: bool = True,
) -> bpy.types.Collection:
    """Create a collection containing one Blender object per WDR geometry."""
    collection_name = f"{asset.source_name}"
    collection = bpy.data.collections.new(collection_name)

    target_parent = parent or bpy.context.scene.collection
    target_parent.children.link(collection)

    if asset.skeleton is not None:
        collection["GTAIV_BoneCount"] = len(asset.skeleton.bones)
        collection["GTAIV_BoneParents"] = [
            bone.parent_index for bone in asset.skeleton.bones
        ]
        collection["GTAIV_BoneTags"] = [
            bone.tag_id for bone in asset.skeleton.bones
        ]

    for geometry in asset.geometries:
        object_name = (
            f"{PathName(asset.source_name)}_"
            f"model{geometry.model_index}_geometry{geometry.geometry_index}"
        )
        build_geometry_object(
            collection,
            geometry,
            object_name,
            import_normals=import_normals,
            import_skin_weights=import_skin_weights,
        )

    return collection


def build_wft_collection(
    asset: WFTData,
    source_name: str,
    parent: bpy.types.Collection | None = None,
) -> tuple[bpy.types.Collection, int]:
    """Cache all main drawable LOD meshes and link only LOD 0 objects."""
    from uuid import uuid4

    collection = bpy.data.collections.new(f"{source_name} WFT")
    target_parent = parent or bpy.context.scene.collection
    target_parent.children.link(collection)

    main_meshes = [
        mesh_data
        for mesh_data in asset.meshes
        if mesh_data.name.startswith("main.")
    ]
    available_lods = sorted(
        {mesh_data.lod_index for mesh_data in main_meshes}
    )
    if not available_lods:
        bpy.data.collections.remove(collection)
        raise ValueError("WFT contains no main drawable meshes")

    active_lod = 0 if 0 in available_lods else available_lods[0]
    asset_id = uuid4().hex

    collection["GTAIV_WFTAsset"] = True
    collection["GTAIV_WFTAssetId"] = asset_id
    collection["GTAIV_ResourceVersion"] = asset.resource_version
    collection["GTAIV_ChildCount"] = asset.child_count
    collection["GTAIV_AvailableLODs"] = available_lods
    collection["GTAIV_ActiveLOD"] = active_lod

    if asset.skeleton_offset is not None:
        collection["GTAIV_SkeletonOffset"] = asset.skeleton_offset

    for mesh_data in main_meshes:
        if len(mesh_data.indices) % 3 != 0:
            raise ValueError(
                f"{mesh_data.name}: index count is not divisible by three"
            )

        faces = [
            tuple(mesh_data.indices[index:index + 3])
            for index in range(0, len(mesh_data.indices), 3)
        ]

        mesh_name = (
            f"{source_name}_LOD{mesh_data.lod_index}_{mesh_data.name}"
        )
        mesh = bpy.data.meshes.new(mesh_name)
        mesh.from_pydata(mesh_data.positions, [], faces)
        mesh.update()

        obj = bpy.data.objects.new(mesh_name, mesh)
        obj["GTAIV_WFTAssetId"] = asset_id
        obj["GTAIV_LODIndex"] = mesh_data.lod_index
        obj["GTAIV_SourceMeshName"] = mesh_data.name
        obj["GTAIV_VertexStride"] = mesh_data.vertex_stride
        obj["GTAIV_MatrixPalette"] = list(mesh_data.matrix_palette)

        if mesh_data.lod_index == active_lod:
            collection.objects.link(obj)
        else:
            # Keep the object in the .blend without linking it to the scene.
            obj.use_fake_user = True

    return collection, len(collection.objects)

def PathName(source_name: str) -> str:
    """Return a filesystem-independent asset name."""
    return source_name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].rsplit(".", 1)[0]
