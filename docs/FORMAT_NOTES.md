# GTA IV Format Notes

## Verified against the current sample set

The 20 files in `C:\Users\junior\Desktop\IV\models` share the following outer container layout:

| Offset | Size | Observed value | Current handling |
| --- | ---: | --- | --- |
| `0x00` | 3 bytes | ASCII `RSC` | Validate as resource signature |
| `0x03` | 1 byte | `0x05` | Validate as resource version 5 |
| `0x04` | 4 bytes | Varies | Preserve as raw bytes; meaning not yet confirmed |
| `0x08` | 4 bytes | Varies | Preserve as raw bytes; meaning not yet confirmed |
| `0x0C` | Remaining file | Begins with zlib data (`78 DA` in these samples) | Inflate with an output-size limit |

All 20 sample resources passed signature validation and zlib decompression. This confirms only the outer container. The decompressed CPU/GPU resource layout and each model format's internal structures still need to be mapped before claiming geometry support.

## Format scope

- `.wdr`: drawable resource
- `.wdd`: drawable dictionary
- `.wft`: fragment resource

The parser must keep unknown values intact and report unsupported structures clearly. These notes describe observations from the current sample set, not a complete specification of every GTA IV or Episodes from Liberty City build.

## WDR skeleton and skin data

The following layout was checked against the character component WDR samples in the local model set. It is implemented for WDRs whose skeleton tables pass the structural checks below.

### Skeleton block

| Offset | Field | Handling |
| --- | --- | --- |
| `+0x04` | CPU pointer to parent indices | Read `bone_count` little-endian `uint32` values. Each value must be less than `bone_count`. |
| `+0x14` | Bone count (`uint16`) | Used to size the parent and tag tables. |
| `+0x20` | CPU pointer to bone tag/index pairs | Read `bone_count` pairs of `uint16 tag_id, uint16 bone_index`; indices must cover the skeleton exactly once. |

The other skeleton pointers, including the three transform arrays, are not interpreted yet. Bone names are temporary `Bone_###` labels; the numeric tag IDs are retained as collection metadata.

### Geometry palettes and vertex influences

For stride-60 vertices, the checked layout is:

| Vertex offset | Field | Handling |
| --- | --- | --- |
| `+0x0C` | Four unsigned-byte weights | Convert each active weight to `weight / 255.0`. |
| `+0x10` | Four unsigned-byte local palette indices | Ignore zero-weight slots; remap each active slot through the geometry palette. |
| Geometry `+0x38` | CPU pointer to geometry bone palette | Read `palette_count` little-endian `uint16` skeleton indices. |
| Geometry `+0x3E` | Palette count (`uint16`) | Bounds the palette and the vertex-local indices. |

The palette entries must reference existing skeleton bones. Every active vertex palette index must be in range. These checks were observed to hold across the examined character components, and each examined vertex's four weight bytes sum to 255.

The Blender importer currently stores skeleton parent/tag metadata on the imported collection and creates vertex groups named `Bone_###`. It does not yet create an armature: transform-array semantics and human-readable bone-name mapping remain unresolved.

## WFT geometry import

The first WFT importer supports the observed GTA IV PC RSC resource version `0x70`. It reads the main drawable and creates meshes from its LOD 0 model geometry. The parser also records the fragment child count, skeleton pointer, and per-geometry matrix palette, but does not yet decode vertex attributes beyond positions or apply child-fragment transforms.

The importer was validated in Blender 5.3.1 against the local `blista.wft`, `bobber.wft`, `cabby.wft`, `chavos.wft`, and `feroci2.wft` samples. All five produced main drawable LOD 0 meshes. The local `player.wft` also parses, but its main LOD 0 currently produces only one triangle; it is not a useful visual validation sample for the character skeleton.
