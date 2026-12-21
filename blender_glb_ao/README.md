# BAR GLB AO Baker

Standalone Blender **5.2+** add-on for vertex ambient occlusion in **`COLOR_0` alpha**, black RGBA ground AO plates, vehicle-track textures, bot footprints and Armada or Cortex wreck bundles. No xNormal, S3O Kit, or Skeletor installation is required. Tested with Blender 5.2.1 LTS.

## Install

Install `bar_glb_ao_v0.4.9.zip` using **Edit → Preferences → Add-ons → menu → Install from Disk**, then enable **BAR GLB AO Baker**. Open the 3D View sidebar (`N`) and select **GLB AO**.

When updating an existing installation, restart Blender after installing the ZIP so all add-on modules reload. Rebake ground AO plates to apply the corrected PNG orientation.

To build the ZIP from the workspace root:

```powershell
python OBJ2S3O/package_glb_ao.py
```

From the OBJ2S3O repository root, use `python package_glb_ao.py`. The ZIP is
written to `dist/bar_glb_ao_v0.4.9.zip` within that repository. Building the distribution
requires the sibling `BAR-Dev-MCP` checkout; using the installed ZIP does not.

## Bot footprint assets

Version **0.4.2** adds **Bot Footprint** / `glb_ao.bake_footprint`. Load a new GLB,
enter the exact imported left foot/tarsus/terminal-leg piece, and choose its verified
source albedo and normal atlas. Toe/heel descendants remain part of that contact.
The operator projects only this subtree, with the same UV/normal transfer as tracks.
It preserves the source and writes a matching square RGBA pair plus JSON. The
**Resolution** setting offers 64×64, 128×128, 256×256 and 512×512, with 512×512
as the default. Resolution changes pixel detail while preserving the physical bounds.

- `f_<unit>_<left_piece>_a.png`: dark grayscale pseudo-AO RGB, feathered decal-mask alpha.
- `f_<unit>_<left_piece>_n.png`: mixed baked/imprint normal RGB, **zero alpha** for no self-illumination.
- `f_<unit>_<left_piece>_a.json`: source hashes, selected meshes, ground/cutoff,
  image/normal axes, physical sizing and Blender imported piece-local anchors.

The longest sole-contact span occupies **50% of the image side**, preserving aspect.
The full padded square side is twice that physical span, recorded as proposed
widget `width` / `height` in world units. Automatic ground uses this contact's
minimum evaluated height without moving it; explicit ground is also supported.

Assume left-right symmetry and generate every left leg, including all three left
supports on six-legged TBOTs. The private game's `tools/bake_bot_footprints.py`
classifies direct UnitDef `movementclass` values containing `BOT`, reads new GLB
structures via `s3o_info_struct.py`, resolves declared PBR suites and exports
PNG/JSON bundles plus CSV/Lua metadata. Use `--dry-run` with ordinary Python;
generation runs in Blender. Full instructions live in the sibling
`BAR-Dev-MCP/guides/ground-decals-footprints.md`.

For batch generation, pass `--resolution 256` after Blender's `--` separator
to select a size. The same four choices and 512 default apply.

Existing runtime sizes and offsets live in `gfx_decals_gl4.lua::UnitScriptDecalsNames`.
The export is artist data, with no automatic loader. Final normal alpha matches
the footprint shader's heat channel and is always zero. Normal RGB remains stored
even with zero alpha, so inspect it directly instead of compositing that PNG.
Runtime local-coordinate mapping still needs calibration.
Artists handle BOS emission. No game/engine launch, script edit or atlas rebuild
is needed for asset generation.

### Configurable soil styling (0.4.3)

**Soil Imprint Postprocess** runs after projection, without changing physical
bounds, anchors or image size. The original contact has 50% occupancy; feathering
can extend beyond it into the existing gutters. Albedo becomes dark grayscale,
with blurred cavity/rim shading, source luminance detail and deterministic soil
grain. Its alpha is a blurred mask with separate opacity and gamma controls.

Normals mix the UV-projected bake with the normal of a shallow **negative**
blurred silhouette. Physical texel spacing sets slopes. Adjust **Imprint Normal
Blend** (0 = adjusted bake, 1 = imprint), **Baked Normal Strength**, **Baked Normal
Blur**, **Imprint Blur**, and **Imprint Depth / Sole Width**. All vectors are
normalized after mixing. Normal alpha is zero in every mode, even when styling
is disabled; vehicle tracks retain their independent depth alpha.

The panel also exposes **Grayscale Brightness**, **Cavity / Rim Darkness**,
**Source Luminance Detail**, **Mask Opacity**, **Mask Feather**, **Mask Gamma**,
**Grain Strength**, **Grain Scale**, and **Grain Seed**. Blur values are Gaussian
sigma in output pixels. Soil shading is pseudo-AO, not another ray-traced AO bake.

Batch generation accepts matching flags or `--postprocess-config settings.json`;
flags override the JSON. Example preset:

```json
{
  "brightness": 0.22,
  "opacity": 0.75,
  "feather_px": 2.0,
  "normal_blend": 0.65,
  "imprint_depth_ratio": 0.08,
  "baked_normal_strength": 0.4,
  "grain_strength": 0.25,
  "seed": 0
}
```

Use `--no-postprocess` for raw projected RGB/coverage with emission alpha still
cleared. Version-4 recipes retain every effective setting, raw projected RGBA
hashes, original/final mask spans and physical imprint depth for reproducibility.

## Vehicle track textures

Version 0.4.1 provides paired PNGs in **Vehicle Track** inside the GLB AO panel. Load a GLB or choose
the active hierarchy as Model Root. Set Ground Height (normally 0) and Contact
Height (normally 1). The operator projects **all** visible evaluated geometry
strictly below ground + contact height, retaining the lowest upward hit. It does
not require separate tread pieces. Exactly one unit above ground is excluded.

Each PNG contains the **full contact projection once**, with travel along
image X and the across-track direction along image Y. The default artist gutter
is **10% of the contact span on each Y side**. Height is fixed at **256 pixels**;
width follows physical aspect, rounded to a whole pixel. The gutters initially
have zero opacity. Source UVs are interpolated at the lowest contact hit. The
projection is preserved without a synthetic seam collar, soil tint or noise.

**Generate Vehicle Track PNGs** requires these exact lowercase names:

- `<unit>_tracks_generated.png`: projected source albedo RGB, contact-coverage alpha.
- `<unit>_tracks_generated_normal.png`: projected source normal RGB, depth alpha.

For example: `armacv_tracks_generated.png` and `armacv_tracks_generated_normal.png`.
Normal alpha is `clamp(1 - (height - ground), 0, 1)`: opaque at/below ground,
50% at 0.5 units, transparent at/above 1. This fixed one-unit fade is averaged
per supersample, with empty rays contributing zero. It is independent of the
albedo alpha and remains fixed when Contact Height changes.
A version-2 JSON recipe records inputs, image/UV/tangent hashes, conventions and
proposed UnitDef values at `tracks.unitdef`. Source geometry, UVs, vertex AO,
materials, existing images and source GLB are preserved.

Choose **Source Albedo** and the required **Source Normal Map** after verifying
the unit's effective material. A blank albedo field resolves a unique GLB `tex1`
in the game's `unittextures/` tree; explicitly choose the active PBR albedo if
it overrides tex1. Both selected images are sampled and hashed. Albedo sampling
uses sRGB/linear filtering and ignores source alpha (which can hold team color).
**Flip Albedo Y** corrects a source atlas authored in the opposite vertical
direction by sampling albedo at `(U, 1-V)` before projection. It defaults off;
enable it for the verified Armada T1 and T2/T3 PBR atlases used by Stout and
armacv. Check other atlases with an asymmetric feature. The control affects
albedo RGB only: source UVs, contact alpha and normal/depth output are preserved.
The recipe records `flip_albedo_y` and the effective albedo UV mapping. Batch
generation has the equivalent `--flip-albedo-y` flag in its input fingerprint.
Normal input is Non-Color, with OpenGL/DirectX green and RGB/RG packing controls.
RG/BC5 reconstructs positive Z. Evaluated UVs and per-corner tangent frames convert
normal detail into the image basis `(+forward, -right, +up)`; underside Z is
reflected upward for an impression. Empty normals are `(128,128,255,0)`.
See the GLB reader used in `tests/blender_ao_integration.py`; `s3o_info.py` inspects
legacy S3O, not GLB. A missing embedded image does not mean there is no referenced
texture. Stout's effective rework PBR suite uses
`unittextures/novelpbr/Armada_T1_Units_Albedo.dds` and `_Normal.dds` (OpenGL, RG).

The canonical workflow, source-material checks and UnitDef wiring are documented
in `BAR-Dev-MCP/guides/ground-decals-tracks.md` and `ground-decals-inputs.md` in the
meta-workspace. Copy both PNGs into the game's `bitmaps/tracks/` and
apply the proposed values to the exact runtime UnitDef when integration is wanted.
`trackstretch=repeat_length/full_padded_width`; `trackstrength` controls lifetime.
Off-center contacts need image recentering for integration because UnitDefs have
no lateral track offset. PNG preserves RGB/alpha; only legacy BMPs use R/G
brightness/opacity conversion. Normal depth alpha is stored data; the current
engine shader uses normal alpha for glow and tracks initialize glow to zero.
Rendered BAR normal lighting/orientation remains pending.

From the meta-workspace, test math/encoding with `python -B -m unittest discover -s
OBJ2S3O/tests -v` (NumPy required outside Blender), and run the real Stout trial:

```powershell
& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background --factory-startup --disable-autoexec --python-exit-code 1 --python OBJ2S3O/tests/blender_track_integration.py -- --flip-albedo-y --output OBJ2S3O/dist/track_png_flip_trial/armstump
& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' --background --factory-startup --disable-autoexec --python-exit-code 1 --python OBJ2S3O/tests/blender_track_integration.py -- --unit armacv --flip-albedo-y --output OBJ2S3O/dist/track_png_flip_trial/armacv
```

The trials preserve the supplied private GLBs and save 185 × 256 PNGs for Stout,
274 × 256 for armacv. With `--flip-albedo-y`, they also compare an unflipped
counterpart: albedo RGB changes, while contact alpha and the complete normal/depth
PNG remain identical. No game texture or UnitDef is changed.

## Blender MCP workflow

Agent instructions are maintained in BAR-Dev-MCP's
[Blender GLB AO guide](../../BAR-Dev-MCP/guides/blender-glb-ao.md) and its
[skill entry point](../../BAR-Dev-MCP/skills/blender-glb-ao/SKILL.md).
Fetch the guide with `bar_guides_get` using `name: blender-glb-ao`.
The AO workflow skill is not stored in this repository or included in the
add-on ZIP.

## New Armada and Cortex wreck generation

In **Wreck Generation**, set **Game Repository** to the game checkout itself (the
folder containing `units`, `scripts`, `objects3d` and `unittextures`) and enter a unit
ID. Inspect the matching UnitsV2 BOS, load the intact runtime GLB in a separate scene,
generate damage, then bake/export a wreck bundle. The installed ZIP includes the
canonical `BAR-Dev-MCP` wreck helpers and OBJ2S3O GLB/S3O readers. It does not read
an Armada authoring checkout, RecoilEngine checkout or compiler checkout. When
running directly from this source tree, helpers come from the sibling BAR-Dev-MCP.
Delete unwanted pieces in the intact source scene before generating: the wreck
omits them and records their names in its manifest.
Armada and Cortex T1 and T2/T3 texture suites are supported. Heap selection continues
to use the Armada heap catalog for both factions.

Displacement defaults to **0.10** of the intact model's largest dimension and is
limited to **0.30**. The game path, preflight interpreter, inspection-manifest path
and output folder are remembered in add-on preferences for new scenes and sessions;
existing scene values remain saved in the `.blend`. Blender's automatic preference
saving persists these paths; use **Save Preferences** if automatic saving is disabled.

Inspection uses external Python 3.11+ with `pcpp`, or a supplied inspection JSON;
Blender does not need compiler packages installed. Outputs are a separate editable
blend, dead GLB, ground AO plate PNG and decal-size JSON, manifest and unapplied
integration proposal. The plate uses the current Ground AO Plate settings, even
when vertex AO baking is disabled. Plate settings are carried from the original
scene through the intact source into the generated wreck scene and can be adjusted
there before export. This version does not
patch game definitions or shaders. The existing Armada PBR dead treatment is retained;
continuous wreck-red material verification is a separate integration step, and alpha
AO rendering remains deferred. Full procedures and current limits are in the skill.
Units without an existing DEAD corpse chain, including many aircraft, need a reviewed
corpse definition before their generated wreck can appear in game; the proposal flags this.
You can move, rotate, scale or edit the generated wreck before export. The AO ground
plane stays level in scene coordinates, and the exported bounds and collision proposal
are recalculated for the final pose.

For unattended batch generation from this source checkout, run
`python OBJ2S3O/batch_wrecks.py` from the meta-repository root. It processes each
`UnitsV2/*.glb` in a fresh background Blender process with the add-on defaults,
including vertex AO and a ground plate. Bundles, per-unit logs and an incremental
JSONL report are written to `UnitsV2/wrecks`. Failed units are reported and do not
stop the remaining batch. Existing `<unit>_dead*` files are skipped on reruns.
Run `python OBJ2S3O/batch_wrecks.py --help` for path overrides and unit filters;
the invoking Python needs `pcpp`, and Blender 5.2+ must be available.

Generated wreck GLBs contain one indexed triangle primitive. Recoil currently misreads
indices when a mesh contains multiple primitives, which material slots can create even
after joining objects. Export uses a temporary material-free mesh; the editable blend
keeps its materials, UVs and vertex colors. The game supplies its PBR material. For older
bundles, inspect the intact source again and regenerate the bundle to refresh input and
output hashes before validation.

Vertex `COLOR_0.r` is the generator's teamcolor weight: **0 = no tint, 1 = full tint**.
Damage multiplies existing red by an attenuation in [0.02, 1], moving covered areas
toward zero without increasing red or changing G/B/alpha. Zero red stays zero.
The current private Armada shader instead decodes red around 0.33/0.66/1 as routing
selectors; red 0 still uses texture-mask routing. Continuous weight behavior in game
therefore requires a separate wreck-material integration change.

## Existing GLB workflow

1. Set **File Axes** to **Recoil / Blender Z Up** for models exported with `+Y Up` disabled. Use **Standard glTF Y Up** for ordinary glTF files.
2. Click **Load GLB for AO**. The add-on imports a temporary instrumented copy with stable vertex IDs and creates an AO Root. The original file is unchanged.
3. Choose **Building**, **Mobile**, **Flying**, or **Wreck**, and set ray distance, samples, minimum brightness, gain and bias.
4. Optionally enable **Average Walk Cycle** and select the cycle range.
5. Click **Bake Vertex AO**. The result opens in **AO Only**; **Shaded AO** is optional. **Restore Materials** returns the original materials.
6. Click **Update Source GLB** to write the baked alpha values back into the original file.

The update rewrites compatible color data in place, or replaces a dedicated RGB color stream while removing its old bytes; shared/interleaved/sparse streams are appended only when in-place replacement would be unsafe. Original geometry, UVs, normals, tangents, RGB, hierarchy, skins, animation clips, extras and unknown GLB chunks are retained. Integer color precision is preserved. Missing colors become white RGB with baked AO alpha; RGB-only colors become RGBA. Unused vertices and unbaked primitives retain their previous values. UV seams and split vertices are mapped by source IDs, not by nearest position.

The first update creates `<model>.glb.ao-backup`, which is never overwritten. The destination is replaced atomically after successful validation. A source-file hash rejects external changes since import. Source mesh edits invalidate in-place mapping: reload the original, or use **Export New GLB** for an edited model. Saving the `.blend` retains source IDs, bake settings, and backup/source references.

## Blender authoring workflow

For a model already in Blender, select its top object and click **Use Active Hierarchy**, or choose **Model Root** directly. Only visible, render-enabled mesh descendants are baked; hidden geometry and unrelated scene objects do not occlude them. The root can itself be a mesh.

**Color Attribute** chooses the RGBA data to export as `COLOR_0`. Existing RGB is preserved. If this attribute is missing, the active color attribute is copied, or white RGB is initialized if none exists.

After baking, use **Export New GLB**. This is Blender's normal authoring export with `+Y Up` disabled, explicit color export, custom properties, and tangents. It regenerates the model file and is distinct from the preserving source-update operation. Imported Recoil `tex1`, `tex2`, `s3ocompat` and size metadata are supplied when absent from the Blender Scene. Internal AO mapping and preview properties are excluded. Add-on exports do not include hidden mesh objects.

Set Scene custom property `s3ocompat=true` for S3O-derived Blender models; retain the existing value when loading an existing GLB. The preserving update does not change axis conventions.

## Vertex AO settings

Vertex alpha represents **visibility/brightness**: `0` is occluded and `1` is unoccluded. Bake output is linear data. Adjustment is applied once after temporal averaging:

```text
alpha = clamp(mean(raw_visibility) * gain + bias, minimum_brightness, 1)
```

No automatic per-mesh contrast normalization is applied. Face-corner color data is retained for native models. Shared mesh instances also share/average the resulting AO.

### Position identity and seam continuity

Corner samples are averaged per vertex, then vertices within **0.001 mesh-local Blender units** of one another receive shared AO, including duplicate indices at UV seams, hard normals and material boundaries. Identity uses Euclidean distance on source/rest coordinates, independent of normals and UVs. Neighboring spatial cells are checked, so near-identical positions on opposite sides of a cell boundary still match.

Groups are transitive: A close to B and B close to C share one value even if A and C are farther apart. For example, vertices at X = 0, 0.00075 and 0.0015 belong to one group when Y/Z match. A diagonal offset of (0.0008, 0.0008, 0) exceeds the 0.001 distance tolerance and does not directly match.

The shared value is copied to every corresponding corner, so triangle interpolation is continuous across those seams. Position averaging happens after walk/instance averaging and before gain, bias and clamping. Vertex positions, UVs, normals, topology and RGB are preserved. Loose vertices do not contribute AO samples to the average. Distinct meshes/pieces remain independent because their local origins and animation may differ. The tolerance is measured before object transforms, so object scaling does not change which local positions match.

### Ray budget

**Ray Distance** and model dimensions use world coordinate units. **Ray Samples** sets the minimum number of hemisphere rays per vertex corner or plate texel, per pose. The default and minimum are **1024**. The same setting appears in the Vertex AO and Ground AO Plate sections and applies to both operations. Blender caps an AO shader evaluation at 128 rays, so the baker accumulates at least eight Cycles samples, each with 128 AO rays. Higher requests round up to the next multiple of 128 (for example, 1025 requests 1152 rays). Adaptive sampling and time limits are disabled to retain the full budget, including for settings saved by older add-on versions. Baking uses a separate CPU Cycles scene, independent of the current render engine, lights, world and source materials.

### Walk averaging

**Every Frame** samples every integer frame from **First Frame** up to, but excluding, **Closing Frame**. The closing frame should repeat the first pose. Exclude stance/transition frames from this range. This is a time average, including the poses between keys.

**Keyframes Only** equally weights the union of Action key times inside that range. Use **Every Frame** for NLA strips or procedural/constraint animation. Native Blender 5 slotted Actions, armature deformation and imported GLB animations use Blender's evaluated poses. Deforming modifiers are supported; topology-changing modifiers must be applied before baking.

Leave **Action Override** empty to use the current timeline, active Actions and NLA. To temporarily use another Action, choose its owning **Animation Object** (armature or animated object), then the Action. For an Action with multiple compatible slots, the current matching slot is preferred; otherwise the first compatible slot is used. Other objects retain their timeline animation. Original Action, slot, NLA state and frame are restored after the operation.

### Ground blockers and exploding pieces

- **Building:** a blocker at **Ground Height**, twice the model's horizontal dimensions, expanded as necessary to cover an offset model.
- **Mobile:** a model-size blocker lowered below **Ground Height** by half the maximum horizontal dimension.
- **Flying:** no blocker.
- **Wreck:** a building-sized blocker at **Ground Height**. Every evaluated vertex
  strictly below that root-relative plane receives alpha **0**, even with positive
  bias or minimum brightness. Wrecks bake the current frozen pose, ignoring walk
  averaging, Action Override and explode marks. Generated wreck scenes select this mode.

The blocker is bake geometry and is never exported. It is separate from a saved AO plate.

Select pieces and use **Mark Selected** to set Boolean object custom property **`ao_explode`**. **Clear Selected** sets it false on selected objects only; independently marked descendants retain their marks. These buttons do not mark the entire model unless its root is selected. A marked object carries its complete descendant subtree; nested marks do not move descendants twice. Bake copies are separated by at least 100 world units and enough distance to exceed the model extents and AO radius. Original transforms are not changed. The property applies to objects, not individual bones inside a skinned mesh.

## AO plate output

Click **Bake AO Plate PNG** to bake the current pose without exploded pieces or a vertex-bake ground blocker. Walk averaging applies to vertex AO only.

**Footprint X/Z** are gameplay footprint squares of 16 world units. Set either or both axes to **0** to automatically fit that axis to the visible model's evaluated bounds at the current pose, including root scale and offsets from its origin. Nonzero axes retain their explicit values. Estimates cannot recover gameplay footprint rules; enter explicit values when available. The square plate's full width is `2 * max(footprint_x, footprint_z) * 16` after resolving automatic values. Resolution defaults to **Automatic**: 128×128 pixels, or 256×256 when both resolved footprint axes are at least 8 squares. Explicit 64×64, 128×128, and 256×256 options remain available. Existing saved scenes retain their explicit resolution; select Automatic to adopt the new default.

For example, a 3×3 footprint produces a 96×96 world-unit plate. The companion JSON reports `buildinggrounddecalsizex=6` and `buildinggrounddecalsizey=6`, matching the widget's 16-world-unit scale per decal-size value.

Output consists of:

- `<model>_<x>_<z>_aoplane.png`: black RGB, occlusion in alpha, faded to zero on all four edges.
- `<model>_<x>_<z>_aoplane.json`: physical dimensions and corresponding `buildinggrounddecalsizex/y` values.

The default filename uses full plate dimensions divided by 16, X then Z, including automatically estimated footprints. A 3×3 footprint suggests `<model>_6_6_aoplane.png`. Imported GLBs save beside their source; native models default beside the saved blend file. You can choose a different filename, and explicit operator `filepath` arguments are preserved.

Plate alpha represents **darkness**, the inverse of vertex AO alpha. Balancing follows the old OBJ2S3O convention, including a maximum opacity of 223/255 before edge fading. The baker applies the `s3ocompat` conversion and a vertical image flip before saving the PNG for engine `+X, -Z` UVs. Do not additionally flip the source PNG. The plate is centered on the model root and uses **Ground Height**.

BAR's incremental AO widgets can discover size-named PNGs in `unittextures/decals` (units) or `unittextures/decals_features` (features). The model stem must match the model or definition name. Custom filenames require explicit decal parameters. This add-on does not modify game content. Vertex-alpha AO requires a renderer that interprets that channel as AO; ordinary glTF material viewers do not give alpha this meaning.

## Supported input and limits

- Self-contained GLB 2.0 files with one embedded binary buffer and triangle mesh primitives.
- Interleaved and sparse color accessors, RGB/RGBA colors, and normalized 8/16-bit or float color values.
- Maximum 16 million source primitive vertices, to keep temporary float vertex IDs exact in Blender's importer.
- Draco/meshopt geometry must be decompressed first. External image files are not imported by the preserving workflow; embed images in the GLB first.
- Mesh edits and topology-changing modifiers are rejected for preserving updates. Select a separate filename for an authoring export.
- Preview material copies support Principled base-color shading; they are inspection aids, not a reproduction of BAR's lighting model. Restore previews before editing source materials.

## Verification

From the workspace root:

```powershell
python -m unittest discover -s OBJ2S3O/tests -v
& 'C:/Program Files/Blender Foundation/Blender 5.2/blender.exe' -b --factory-startup --python-exit-code 1 --python OBJ2S3O/tests/blender_ao_integration.py
```

If OBJ2S3O is checked out on its own, run `python -m unittest discover -s tests -v` and use `--python tests/blender_ao_integration.py` from its root instead. Adjust the Blender executable path for your installation.

The Blender suite uses temporary copies of `armanac.glb`; it does not update the reference model. It checks real Cycles bakes, the 1024-ray minimum, operator tooltips, 0.001-distance grouping and boundary cases, seam continuity across GLB material primitives, vertex IDs, axes, RGB preservation, source backups, animation averaging, skinning, material restoration, plate orientation and dimensions, authoring export, and failure cleanup.

## Version history

- **0.4.9:** add selectable 64×64 through 512×512 bot footprint images, defaulting to 512×512.
- **0.4.8:** support Cortex unit IDs and Cortex T1 and T2/T3 PBR texture suites in wreck generation.
- **0.4.7:** bake wreck AO against the posed mesh and refresh exported bounds and collision fit after editing or transforming it.
- **0.4.6:** allow pieces deleted in the source scene to be omitted from generated wrecks.
- **0.4.5:** enable air and naval wreck inspection, preserve horizontal ground-contact damage, and include a ground AO plate in wreck bundles.
- **0.4.4:** export and validate generated wrecks as a single indexed primitive for Recoil, preserving the editable scene's material assignments.
- **0.4.3:** add configurable footprint-only grayscale soil styling, feathered mask/opacity, seeded grain and mixed baked/negative-imprint normals; always clear normal self-illumination alpha; export version-4 settings/provenance.
- **0.4.2:** add isolated left-contact bot footprint PNG pairs, 128x128 output with 50% linear occupancy, physical sizing/anchor metadata and a Bot Footprint panel; preserve the vehicle-track channel contract.
- **0.4.1:** add Flip Albedo Y source sampling, recipe provenance and batch fingerprinting; correct the Stout/armacv trial albedo orientation while preserving contact/depth alpha, normals and source UVs.
- **0.4.0:** replace geometry-only track BMPs with strict albedo/contact-alpha and source-normal/depth-alpha PNG pairs, sampled through evaluated UV/tangent frames; retain fixed 256-pixel height and artist gutters, emit version-2 recipes, and preserve source state.
- **0.3.3:** select only the game repository for wrecks; bundle asset readers, remember wreck paths, use 0.10 default/0.30 maximum displacement, default to AO Only after vertex baking, clarify selected explode controls, and add static Wreck AO with fully occluded below-ground vertices.
- **0.3.2:** expand artist-facing tooltips for AO, vehicle tracks and especially the wreck-generation workflow and damage controls.
- **0.3.1:** correct ground AO plate PNG orientation for both compatibility modes. Simplify vehicle-track output to the BMP, raw contact PNG and JSON recipe; remove the track preview scene and separate preview and UnitDef files.
- **0.3.0:** add Vehicle Track contact projection, fixed 256-pixel image height, 10%-each-side artist gutters, deterministic Recoil BMP encoding, external material provenance, preview scenes and proposed UnitDef values. Footprint baking and material-normal transfer are not implemented.
- **0.2.0:** add a Wreck Generation subpanel backed by the `bar-generate-wrecks` skill in BAR-Dev-MCP; generate separate editable scenes and GLB/blend/manifest bundles. Export only the active scene and exclude internal wreck settings. Game-definition application and continuous wreck-red material integration remain separate review steps; vertex-alpha AO rendering remains deferred.
- **0.1.3:** include full X/Z decal sizes in default plate filenames, including automatic footprint estimates; preserve explicitly chosen paths.
- **0.1.2:** use a 0.001 Euclidean position tolerance, including neighboring spatial cells and transitive groups; preserve shared AO across GLB material primitives.
- **0.1.1:** enforce a 1024-ray minimum for vertex and plate baking, add complete button tooltips, and average AO at matching vertex positions across normal/UV seams.
- **0.1.0:** initial standalone Blender 5.2+ add-on with vertex-alpha AO, animation averaging, previews, preserving GLB updates, and RGBA ground plates.

## Credits and license

GPL-2.0-or-later; see `LICENSE`. Cycles bake workflow adapted from **ChrisFloofyKitsune's S3O Kit** (`s3o-blender-tools/ambient_occlusion.py`). Plate color balancing and conventions originate in **Beherith's OBJ2S3O**. Skeletor's Blender Action compatibility informed animation handling. The preserving GLB writer and vertex-ID bridge are new implementations.
