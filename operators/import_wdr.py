"""Blender operator for importing native GTA IV WDR files."""

from __future__ import annotations

import bpy
from bpy.props import BoolProperty, StringProperty

from ..blender.mesh_builder import build_wdr_collection
from ..formats.wdr import WDRParser
from .base import GaRAGEImporter


class IMPORT_SCENE_OT_gta_iv_wdr(GaRAGEImporter, bpy.types.Operator):
    """Import a GTA IV drawable resource."""

    bl_idname = "import_scene.gta_iv_wdr"
    bl_label = "Drawable (.wdr)"
    menu_order = 10

    filename_ext = ".wdr"
    filter_glob: StringProperty(default="*.wdr", options={"HIDDEN"})

    import_normals: BoolProperty(
        name="Import Normals",
        description=(
            "Use the vertex normals stored in the WDR; "
            "disable to use Blender-generated normals"
        ),
        default=True,
    )

    import_skin_weights: BoolProperty(
        name="Import Skin Weights",
        description=(
            "Create vertex groups from the GTA IV bone weights and geometry palettes"
        ),
        default=True,
    )

    import_armature: BoolProperty(
        name="Import Armature",
        description="Create a Blender armature from the WDR skeleton",
        default=True,
    )

    def draw(self, context):
        self.layout.prop(self, "import_normals")
        self.layout.prop(self, "import_skin_weights")
        self.layout.prop(self, "import_armature")

    def import_file(self, context) -> str:
        asset = WDRParser.from_file(self.filepath).parse()
        collection = build_wdr_collection(
            asset,
            parent=context.scene.collection,
            import_normals=self.import_normals,
            import_skin_weights=self.import_skin_weights,
            import_armature=self.import_armature,
        )
        return f"Imported {len(asset.geometries)} geometries into {collection.name}"
