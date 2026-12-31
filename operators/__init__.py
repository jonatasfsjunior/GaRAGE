"""Auto-discovers import_*.py modules and builds the GaRAGE submenu."""

from __future__ import annotations

import importlib
import pkgutil
import sys
import traceback

import bpy

from .base import GaRAGEImporter

_importers: list[type] = []


def _discover() -> list[type]:
    found = []
    importlib.invalidate_caches()

    for info in pkgutil.iter_modules(__path__):
        if not info.name.startswith("import_"):
            continue

        try:
            module = importlib.import_module(f"{__name__}.{info.name}")
        except Exception:
            # One broken importer must not take down the whole addon.
            print(f"[GaRAGE] could not load {info.name}")
            traceback.print_exc()
            continue

        found.extend(
            obj
            for obj in vars(module).values()
            if isinstance(obj, type)
            and obj.__module__ == module.__name__
            and issubclass(obj, GaRAGEImporter)
            and issubclass(obj, bpy.types.Operator)
        )

    return sorted(
        found,
        key=lambda c: (c.menu_group, c.menu_order, c.menu_label or c.bl_label),
    )


class TOPBAR_MT_GaRAGE_iv_import(bpy.types.Menu):
    bl_idname = "TOPBAR_MT_GaRAGE_iv_import"
    bl_label = "GaRAGE"

    def draw(self, context):
        group = None
        for cls in _importers:
            if group is not None and cls.menu_group != group:
                self.layout.separator()
            group = cls.menu_group
            self.layout.operator(cls.bl_idname, text=cls.menu_label or cls.bl_label)


def _menu_func_import(self, context):
    self.layout.menu(TOPBAR_MT_GaRAGE_iv_import.bl_idname)


def register():
    _importers[:] = _discover()
    for cls in _importers:
        bpy.utils.register_class(cls)
    bpy.utils.register_class(TOPBAR_MT_GaRAGE_iv_import)
    bpy.types.TOPBAR_MT_file_import.append(_menu_func_import)


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(_menu_func_import)
    bpy.utils.unregister_class(TOPBAR_MT_GaRAGE_iv_import)
    for cls in reversed(_importers):
        bpy.utils.unregister_class(cls)

    # Forget the modules so that re-enabling the addon reloads their code.
    for cls in _importers:
        sys.modules.pop(cls.__module__, None)
    _importers.clear()
