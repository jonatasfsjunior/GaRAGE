bl_info = {
    "name": "GaRAGE IV",
    "author": "John7tas",
    "version": (0, 1, 0),
    "blender": (5, 3, 0),
    "location": "File > Import",
    "description": "Import native GTA IV resources",
    "category": "Import-Export",
}

from . import operators
from .blender import lod_controls


def register():
    lod_controls.register()
    operators.register()


def unregister():
    operators.unregister()
    lod_controls.unregister()