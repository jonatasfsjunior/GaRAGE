"""Blender operator for importing the main LOD 0 drawable from GTA IV WFT."""

from __future__ import annotations

from pathlib import Path

import bpy
from bpy.props import StringProperty

from ..blender.mesh_builder import build_wft_collection
from ..formats.wft import parse_wft
from .base import GaRAGEImporter


class IMPORT_SCENE_OT_gta_iv_wft(GaRAGEImporter, bpy.types.Operator):
    """Import main drawable LOD 0 meshes from a GTA IV fragment resource."""

    bl_idname = "import_scene.gta_iv_wft"
    bl_label = "Fragment (.wft)"
    menu_order = 20

    filename_ext = ".wft"
    filter_glob: StringProperty(default="*.wft", options={"HIDDEN"})

    def import_file(self, context) -> str:
        asset = parse_wft(Path(self.filepath))
        collection, imported_count = build_wft_collection(
            asset,
            source_name=Path(self.filepath).stem,
            parent=context.scene.collection,
        )

        context.scene.GaRAGE_lod_target = collection
        context.scene.GaRAGE_lod_level = str(
            collection["GTAIV_ActiveLOD"]
        )

        return (
            f"Imported {imported_count} meshes from "
            f"{collection.name}; LOD {collection['GTAIV_ActiveLOD']} is active"
        )