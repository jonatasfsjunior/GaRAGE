"""Scene Properties controls for switching imported WFT LODs."""

from __future__ import annotations

import bpy
from bpy.props import EnumProperty, PointerProperty


def _is_wft_collection(_self, collection):
    return bool(collection and collection.get("GTAIV_WFTAsset"))


def _lod_items(scene, _context):
    collection = getattr(scene, "GaRAGE_lod_target", None)
    if collection is None or not collection.get("GTAIV_WFTAsset"):
        return [("NONE", "No WFT selected", "Import a WFT resource first")]

    lods = collection.get("GTAIV_AvailableLODs", [])
    if not lods:
        return [("NONE", "No LODs", "This WFT has no supported LOD meshes")]

    return [
        (str(lod), f"LOD {lod}", f"Display LOD {lod}")
        for lod in lods
    ]


def _switch_collection_lod(collection, lod_index):
    available_lods = collection.get("GTAIV_AvailableLODs", [])
    if lod_index not in available_lods:
        raise ValueError(
            f"LOD {lod_index} is not available in {collection.name}"
        )

    asset_id = collection.get("GTAIV_WFTAssetId")
    if not asset_id:
        raise ValueError(f"{collection.name} has no WFT asset ID")

    asset_objects = [
        obj
        for obj in bpy.data.objects
        if obj.get("GTAIV_WFTAssetId") == asset_id
    ]

    matching_objects = [
        obj for obj in asset_objects
        if obj.get("GTAIV_LODIndex") == lod_index
    ]
    if not matching_objects:
        raise ValueError(
            f"No cached objects found for LOD {lod_index} in {collection.name}"
        )

    for obj in asset_objects:
        is_selected_lod = obj.get("GTAIV_LODIndex") == lod_index
        is_linked_here = collection.objects.get(obj.name) is obj

        if is_selected_lod:
            if not is_linked_here:
                collection.objects.link(obj)
            obj.use_fake_user = False
        else:
            if is_linked_here:
                collection.objects.unlink(obj)
            obj.use_fake_user = True

    collection["GTAIV_ActiveLOD"] = lod_index


def _on_target_changed(scene, _context):
    collection = scene.GaRAGE_lod_target
    if collection is None:
        return

    lod_index = collection.get("GTAIV_ActiveLOD", 0)
    scene.GaRAGE_lod_level = str(lod_index)


def _on_lod_changed(scene, _context):
    collection = scene.GaRAGE_lod_target
    if collection is None:
        return

    lod_value = scene.GaRAGE_lod_level
    if lod_value == "NONE":
        return

    _switch_collection_lod(collection, int(lod_value))


class GaRAGE_PT_lod_preview(bpy.types.Panel):
    """Select which imported WFT LOD is linked into the scene."""

    bl_label = "GaRAGE LOD Preview"
    bl_space_type = "PROPERTIES"
    bl_region_type = "WINDOW"
    bl_context = "scene"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        layout.prop(scene, "GaRAGE_lod_target", text="Fragment")

        collection = scene.GaRAGE_lod_target
        if collection is None:
            layout.label(text="Import a WFT to preview its LODs")
            return

        layout.prop(scene, "GaRAGE_lod_level", text="Displayed LOD")
        layout.label(
            text=f"{len(collection.objects)} mesh objects in Outliner"
        )


def register():
    bpy.types.Scene.GaRAGE_lod_target = PointerProperty(
        name="WFT Fragment",
        type=bpy.types.Collection,
        poll=_is_wft_collection,
        update=_on_target_changed,
    )
    bpy.types.Scene.GaRAGE_lod_level = EnumProperty(
        name="Displayed LOD",
        description="Choose the WFT level of detail shown in the scene",
        items=_lod_items,
        update=_on_lod_changed,
    )
    bpy.utils.register_class(GaRAGE_PT_lod_preview)


def unregister():
    bpy.utils.unregister_class(GaRAGE_PT_lod_preview)
    del bpy.types.Scene.GaRAGE_lod_level
    del bpy.types.Scene.GaRAGE_lod_target