# GaRAGE Development

## Current milestone: WDR mesh and skin weights

The WDR reader validates and decompresses the RSC5 container, reads drawable geometry, and decodes skeleton parent indices and bone tags when the tables are structurally valid. Stride-60 vertices expose four byte weights and four local palette indices; the importer remaps active influences through each geometry's bone palette into Blender vertex groups. Groups currently use numeric `Bone_###` names. Armature creation is deferred until the skeleton transform arrays and name mapping are understood.

## Inspect model samples

Run with Blender's bundled Python or another Python 3 interpreter:

```powershell
blender --background --python .\GaRAGE\tools\inspect_models.py -- "C:\Users\junior\Desktop\IV\models" --json .\reports\model_inventory.json
```

The command is read-only with respect to model files. The JSON report contains file sizes, SHA-256 hashes, raw header bytes, outer-container status, and decompressed payload sizes.

## Run unit tests

```powershell
blender --background --python-expr "import sys, unittest; sys.path.insert(0, r'.\GaRAGE'); suite = unittest.defaultTestLoader.discover(r'.\GaRAGE\tests'); unittest.TextTestRunner(verbosity=2).run(suite)"
```

These tests use synthetic byte sequences. Real game models are used separately by the inspector and later integration tests.
