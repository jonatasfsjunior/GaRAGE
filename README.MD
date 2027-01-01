# GaRAGE

![GaRAGE](/GaRAGE.png)

**GTA IV editing and creation toolkit for Blender.**

![Blender 5.3+](https://img.shields.io/badge/Blender-5.3%2B-orange?logo=blender&logoColor=white)
![Status](https://img.shields.io/badge/status-early%20development-yellow)
![License](https://img.shields.io/badge/license-GPL--3.0-blue)

GaRAGE IV is a Blender add-on for working directly with Grand Theft Auto IV resources. It reads native game files without requiring intermediate model conversions.

## ✨ Features
![GaRAGE Features](/GaRAGE.gif)
### Available

- **WDR import** — supported mesh attributes, including normals, UVs, vertex colors and tangents where present in the vertex layout.
- **Character skeletons** — named bone hierarchies, vertex groups, skin weights and an optional Blender Armature.
- **WFT import** — fragment geometry, skeleton hierarchy and rigid child-fragment attachments.
- **LOD preview** — switch WFT detail levels from Scene Properties.
- **Inspection tools** — inspect model resources and verify WDR geometry data.

### Planned

- WDD drawable dictionary support and complete character assembly.
- More WFT vertex channels and skinning data.
- GTA IV animation import.
- GTA IV materials, shaders and texture dictionary support.
- Map and placement workflows.
- Native WDR and WFT export.
- Optional OpenFormats interoperability.

## 📦 Supported files

| Format | Current support |
| --- | --- |
| `.wdr` | Mesh import, supported vertex attributes, skeletons and skin weights |
| `.wft` | Fragment meshes, skeleton hierarchy, rigid child attachments and LOD preview |
| `.wdd` | Planned |
| `.wtd` | Planned |
| Animation and map resources | Planned |

Current format support targets GTA IV PC RSC5 resources. Console variants and unverified layouts are not yet covered.

## 🛠️ Installation

Install the `GaRAGE` folder as a Blender add-on and enable **GaRAGE IV** in Blender Preferences.

## ▶️ Importing

Use **File → Import → GaRAGE** and choose:

- **Drawable (.wdr)** for drawable resources.
- **Fragment (.wft)** for fragment and vehicle resources.

The WDR importer provides options for importing normals, skin weights and an Armature. WFT LODs can be changed from the GaRAGE panel in Scene Properties.

## 🚧 Current limitations

WFT vertex import currently focuses on positions and indices. Full WFT vertex-channel decoding and per-vertex deformation are still in progress. Blender bone display lengths are visualization settings and do not represent lengths stored in the GTA IV files.

## 📄 License

GaRAGE IV is licensed under the GNU General Public License v3.0. See [`LICENSE`](LICENSE).