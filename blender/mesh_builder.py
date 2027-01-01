"""Build Blender mesh objects from parsed GaRAGEs geometry data."""

from __future__ import annotations

import bpy
from mathutils import Matrix, Quaternion, Vector

from ..formats.wdr import WDRAsset, WDRGeometry
from ..formats.wft import WFTData

ARMATURE_DISPLAY_BONE_LENGTH = 0.10

def _create_armature(
    collection: bpy.types.Collection,
    bones: tuple,
    name: str,
) -> tuple[bpy.types.Object, dict[int, str]]:
    """Build a Blender armature from GTA IV local bone transforms."""
    bones_by_index = {bone.index: bone for bone in bones}
    world_matrices: dict[int, Matrix] = {}
    resolving: set[int] = set()

    def resolve_matrix(index: int) -> Matrix:
        if index in world_matrices:
            return world_matrices[index]
        if index in resolving:
            raise ValueError(f"Cycle found in skeleton at bone {index}")

        bone = bones_by_index[index]
        resolving.add(index)

        x, y, z, w = bone.local_rotation
        local_matrix = (
            Matrix.Translation(Vector(bone.local_position))
            @ Quaternion((w, x, y, z)).to_matrix().to_4x4()
        )

        if index == 0:
            world_matrix = local_matrix
        else:
            world_matrix = resolve_matrix(bone.parent_index) @ local_matrix

        resolving.remove(index)

        if (world_matrix.translation - Vector(bone.global_position)).length > 1e-3:
            raise ValueError(
                f"Bone {index} reconstructed position disagrees with the file"
            )

        world_matrices[index] = world_matrix
        return world_matrix

    for bone in bones:
        resolve_matrix(bone.index)

    armature_data = bpy.data.armatures.new(f"{name}_Armature")
    armature_object = bpy.data.objects.new(
        f"{name}_Armature",
        armature_data,
    )
    collection.objects.link(armature_object)
    armature_object.show_in_front = True

    active_object = bpy.context.view_layer.objects.active
    if active_object is not None and active_object.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    bpy.ops.object.select_all(action="DESELECT")
    armature_object.select_set(True)
    bpy.context.view_layer.objects.active = armature_object
    bpy.ops.object.mode_set(mode="EDIT")

    edit_bones: dict[int, bpy.types.EditBone] = {}
    blender_names: dict[int, str] = {}

    for bone in bones:
        edit_bone = armature_data.edit_bones.new(bone.name)
        edit_bone.use_deform = True
        edit_bones[bone.index] = edit_bone
        blender_names[bone.index] = edit_bone.name

    children_by_index: dict[int, list[int]] = {
        bone.index: [] for bone in bones
    }
    for bone in bones:
        if bone.index != 0:
            edit_bones[bone.index].parent = edit_bones[bone.parent_index]
            edit_bones[bone.index].use_connect = False

    for bone in bones:
        edit_bone = edit_bones[bone.index]
        edit_bone.matrix = world_matrices[bone.index]
        edit_bone.length = ARMATURE_DISPLAY_BONE_LENGTH

    bpy.ops.object.mode_set(mode="OBJECT")
    return armature_object, blender_names

def build_geometry_object(
    collection: bpy.types.Collection,
    geometry: WDRGeometry,
    name: str,
    import_normals: bool = True,
    import_skin_weights: bool = True,
    skeleton=None,
    armature_object: bpy.types.Object | None = None,
    blender_bone_names: dict[int, str] | None = None,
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

    if import_skin_weights and skeleton is not None:
        _add_skin_vertex_groups(
            obj,
            geometry,
            blender_bone_names or {},
        )

    if armature_object is not None and len(obj.vertex_groups):
        modifier = obj.modifiers.new(
            name="GTAIV Armature",
            type="ARMATURE",
        )
        modifier.object = armature_object
        obj.parent = armature_object

    return obj


def _add_skin_vertex_groups(
    obj: bpy.types.Object,
    geometry: WDRGeometry,
    blender_bone_names: dict[int, str],
) -> None:
    """Create vertex groups using the decoded skeleton bone names."""
    vertices_by_bone_and_weight: dict[int, dict[float, list[int]]] = {}

    for vertex_index, vertex in enumerate(geometry.vertices):
        for bone_index, weight in vertex.skin_influences:
            if bone_index not in blender_bone_names:
                raise ValueError(
                    f"Vertex refers to missing skeleton bone {bone_index}"
                )
            weight_groups = vertices_by_bone_and_weight.setdefault(
                bone_index, {}
            )
            weight_groups.setdefault(weight, []).append(vertex_index)

    for bone_index, weight_groups in sorted(vertices_by_bone_and_weight.items()):
        vertex_group = obj.vertex_groups.new(
            name=blender_bone_names[bone_index]
        )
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
    import_armature: bool = True,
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

    armature_object = None
    blender_bone_names: dict[int, str] = {}
    if asset.skeleton is not None and import_armature:
        armature_object, blender_bone_names = _create_armature(
            collection,
            asset.skeleton.bones,
            PathName(asset.source_name),
        )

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
            skeleton=asset.skeleton,
            armature_object=armature_object,
            blender_bone_names=blender_bone_names,
        )

    return collection


def build_wft_collection(
    asset: WFTData,
    source_name: str,
    parent: bpy.types.Collection | None = None,
) -> tuple[bpy.types.Collection, int]:
    """Build WFT LOD meshes, its armature, and rigid child-fragment links."""
    from uuid import uuid4

    collection = bpy.data.collections.new(f"{source_name} WFT")
    target_parent = parent or bpy.context.scene.collection
    target_parent.children.link(collection)

    available_lods = sorted(
        {mesh_data.lod_index for mesh_data in asset.meshes}
    )
    if not available_lods:
        bpy.data.collections.remove(collection)
        raise ValueError("WFT contains no main drawable meshes")

    active_lod = 0 if 0 in available_lods else available_lods[0]
    asset_id = uuid4().hex

    armature_object = None
    blender_bone_names: dict[int, str] = {}
    if asset.bones:
        armature_object, blender_bone_names = _create_armature(
            collection,
            asset.bones,
            source_name,
        )

    collection["GTAIV_WFTAsset"] = True
    collection["GTAIV_WFTAssetId"] = asset_id
    collection["GTAIV_ResourceVersion"] = asset.resource_version
    collection["GTAIV_ChildCount"] = asset.child_count
    collection["GTAIV_AvailableLODs"] = available_lods
    collection["GTAIV_ActiveLOD"] = active_lod

    if asset.skeleton_offset is not None:
        collection["GTAIV_SkeletonOffset"] = asset.skeleton_offset
    if asset.bones:
        collection["GTAIV_BoneCount"] = len(asset.bones)
        collection["GTAIV_BoneParents"] = [
            bone.parent_index for bone in asset.bones
        ]
        collection["GTAIV_BoneTags"] = [bone.tag_id for bone in asset.bones]

    active_mesh_count = 0
    for mesh_data in asset.meshes:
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
        if mesh_data.child_index is not None:
            obj["GTAIV_ChildIndex"] = mesh_data.child_index

        if mesh_data.attachment_bone_index is not None:
            bone_index = mesh_data.attachment_bone_index
            if armature_object is None or bone_index not in blender_bone_names:
                raise ValueError(
                    f"{mesh_data.name}: fragment refers to missing bone "
                    f"{bone_index}"
                )
            obj["GTAIV_BoneIndex"] = bone_index
            obj.parent = armature_object
            obj.parent_type = "BONE"
            obj.parent_bone = blender_bone_names[bone_index]
            bpy.context.view_layer.update()
            obj.matrix_world = (
                armature_object.matrix_world
                @ armature_object.data.bones[
                    blender_bone_names[bone_index]
                ].matrix_local
            )

        if mesh_data.lod_index == active_lod:
            collection.objects.link(obj)
            active_mesh_count += 1
        else:
            # Keep the object in the .blend without linking it to the scene.
            obj.use_fake_user = True

    return collection, active_mesh_count

def PathName(source_name: str) -> str:
    """Return a filesystem-independent asset name."""
    return source_name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1].rsplit(".", 1)[0]
