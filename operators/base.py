"""Shared behaviour for every GaRAGE importer."""

from __future__ import annotations

import traceback

from bpy_extras.io_utils import ImportHelper


class GaRAGEImporter(ImportHelper):
    """Mixin: any Operator that inherits it is listed in the submenu."""

    menu_label = ""   # text shown in the submenu (falls back to bl_label)
    menu_group = 0    # a separator is drawn between different groups
    menu_order = 100  # position inside the group

    bl_options = {"REGISTER", "UNDO"}

    def import_file(self, context) -> str:
        """Import self.filepath and return the success message."""
        raise NotImplementedError

    def execute(self, context):
        try:
            message = self.import_file(context)
        except Exception as exc:
            traceback.print_exc()  # full traceback in the system console
            self.report({"ERROR"}, f"{self.bl_label} import failed: {exc}")
            return {"CANCELLED"}

        self.report({"INFO"}, message)
        return {"FINISHED"}
