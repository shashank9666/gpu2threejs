# Image-to-3D Reconstruction Pipeline

This document defines the image inputs, AI-derived evidence, geometry workflow, and preview/export path for gpu2threejs. It turns the multi-map proposal into an implementable plan while keeping one-image reconstruction usable.

## Input rule

**One RGB reference image is enough to start.** Extra views and generated maps improve evidence when available, but none is a user prerequisite. The AI analyzes the reference, records what it can and cannot infer, and continues into model construction. Missing maps lower confidence for the affected details; they do not stop the build.

The workflow has three kinds of image data:

1. **User inputs:** one reference image, optionally more views or user-supplied textures.
2. **AI evidence:** masks, landmarks, depth/normal estimates, material regions, and confidence maps derived from the user inputs.
3. **Model outputs:** UV textures and render passes such as normals, ambient occlusion, and shadows generated from the fitted model and scene.

Do not ask users to create a complete PBR map set before they can begin.

## Which images help

| Evidence image | Priority | What it contributes | Source and limits |
| --- | --- | --- | --- |
| Reference RGB | Required | Color, visible shape, components, identity cues | User supplies one image. A clean, unobstructed view with the subject filling much of the frame helps. |
| Additional views | Strongly recommended when available | Constrains hidden depth and back/side proportions | User can supply views or a turnaround sheet. Align scale and orientation; inconsistent poses should be treated as separate observations. |
| Silhouette / foreground mask | High | Outer contour and background separation | AI-derived from the RGB or supplied by the user. Preserve holes and meaningful gaps; confidence should be recorded. |
| Part / material-ID mask | High | Separates semantic parts and material regions | AI-derived labels or user input. Labels identify regions; they do not by themselves define mesh topology. |
| Landmarks and edge evidence | High | Proportions, joints, boundaries, seams, and sharp features | AI-derived with confidence. Edge maps are noisy guides, not surface geometry. |
| Relative depth | High for single-view blockout | Near/far ordering and approximate visible shape | AI estimate from RGB. It has unknown scale and ambiguous hidden surfaces; use as a soft constraint, not ground truth. |
| Surface normals | Useful for visible form and fine shading | Local surface orientation | AI estimate convention must be declared (camera/world/tangent space). Do not let a noisy normal prediction override silhouette or known structure. |
| Albedo / base color | Useful for texturing | Approximate color without lighting | Estimate by de-lighting or region analysis. Painted highlights, shadows, and illustration shading make this uncertain. |
| Roughness / metallic | Optional material evidence | Approximate surface response | Infer from visual/material class with confidence. A single RGB image generally cannot uniquely identify these values. |
| Height / displacement | Selective detail | Small, local surface relief | Use only where a UV surface or displacement domain is defined. A general image-to-height conversion does not recover full-object depth. |
| Confidence | High for decision-making | Shows where evidence is unreliable | Produce per-map or per-pixel confidence when possible. Use it to limit how strongly evidence affects geometry/materials. |
| Position map | Derived evidence, not a required prediction | 3D coordinate for each visible pixel | Derive from depth plus camera/projection metadata. It is not independent evidence if computed from the same depth map. |
| Curvature | Derived after geometry exists | Convexity, concavity, and edge/detail regions | Calculate from the fitted mesh or SDF. It is not a ground-truth input image for a new object. |
| Ambient occlusion | Usually an output | Contact and cavity shading | Bake or render from the fitted geometry. RGB estimates may contain painted AO and should not be treated as truth. |
| Shadow map | Optional evidence; usually a render output | Shadows cast by a specified light | A user-supplied shadow image can be inventoried, but painted shadows are not geometric depth. Generate the model's cast shadows from geometry and scene lighting. |
| Opacity / emissive / transmission / clearcoat / anisotropy | Conditional | Special material behavior | Add only when the reference visibly supports that property. |

The phrase “map” does not imply each channel needs a separate AI model. Prefer one shared image-analysis pass with multiple evidence outputs, or request expensive outputs only when the object and build need them. A user-supplied AO or shadow image can be inventoried as evidence, but painted lighting/shadows are not geometric ground truth; fitted-geometry AO and scene shadows remain model outputs.

## Multi-view guidance

More views reduce ambiguity, especially for hidden surfaces. For a character, useful views are front, side, and back; left/right and top/bottom are additional evidence when they exist. For a rigid object, use views around the object plus top/bottom as needed.

Three consistent orthogonal views are a practical improvement over one view; six views are a useful target for full coverage, not a minimum requirement. A turnaround sheet can provide multiple views in one image. Analyze and crop those views as an optional intake step, then align their subject scale and landmarks before using them together.

Even many silhouettes do not reveal internal structure or every concavity. Record unseen geometry as uncertain and use a suitable shape prior or AI-authored design decision.

## Build pipeline

```text
One RGB image (required) + optional views / maps
                    │
                    ▼
       Validate image and identify subject
                    │
                    ▼
 AI analysis: parts, silhouette, landmarks, depth,
 normals, material evidence, confidence (as available)
                    │
                    ▼
       Evidence manifest + sculpt specification
                    │
                    ▼
 Geometry blockout → structural forms → detail
   (soft evidence constraints + shape priors)
                    │
                    ▼
       Materials, UVs, rig, and optimization
                    │
                    ▼
 AI render/compare/refine loop with confidence tracking
                    │
                    ▼
 Three.js factory → preview → GLB / FBX export
```

### 1. Intake and evidence manifest

- Accept a single RGB image without requiring a turnaround, depth map, or PBR maps.
- Check image dimensions, format, crop, and subject visibility.
- Before assessment or modeling, create `reference-evidence.json` with `forge/stage1_intake/inventory_reference_evidence.py`. It records the required RGB reference, every supplied optional view/map, and explicit `not-provided` status for absent channels.
- Example: `python forge/stage1_intake/inventory_reference_evidence.py reference.png --asset view-front=front.png --asset view-side=side.png --asset roughness=roughness.png --out work/reference-evidence.json`. Repeat `--asset`; optionally use `CHANNEL=SOURCE=PATH` to label AI-derived or other evidence.
- Review each available file visually and enrich its record with view, projection, color space, value convention, and confidence when known. The inventory checks file metadata and provenance only; it cannot determine whether an image is truly a roughness map or whether maps align.
- Separate user-supplied inputs, AI estimates from the reference, and outputs generated from fitted geometry. Missing optional maps are marked unknown/not provided, not silently treated as zero-valued evidence and never used to block image-only modeling.
- Keep the source image and generated evidence as separate artifacts. Never silently replace the source with an inferred map.

### 2. AI analysis

From the same source image, estimate the evidence that is useful for that subject: foreground mask, semantic part regions, landmarks, boundaries, relative depth, visible-surface normals, and broad material/color regions. Skip irrelevant outputs. Attach uncertainty to predictions rather than inventing certainty.

For one view, distinguish **visible evidence** from **assumptions about hidden sides**. A body template, symmetry, repeated structure, or known object class can guide the unseen parts, but these are priors and should be identified as such.

### 3. Sculpt specification and geometry

- Convert landmarks and silhouette proportions into a coarse component hierarchy and dimensions.
- Build large forms and silhouette first. Use analytic primitives or SDFs for blockout; use triangles/polygons, subdivision, and smoothing where the form needs them.
- For welded forms, author ordered SDF brush dabs: clay/draw/inflate for added volume, carve/crease for grooves, grab/flatten/pinch for shape changes, smooth for local relaxation, and masks to protect identity features. Use component symmetry only when the reference supports it.
- Select `minFeatureSize` from the smallest important form and let the generator report the sampling resolution after triangle-budget caps. Split fine accessories or features into separate components when they need more resolution than the body.
- Treat depth as a relative, confidence-weighted constraint. Do not turn one monocular estimate into exact world scale or complete hidden geometry.
- Use multiple calibrated views for silhouette/visual-hull or depth fusion where supported. Do not claim that a silhouette hull recovers concavities it cannot observe.
- Refine only after the overall shape and component placement match the evidence.

### 4. Materials and texture maps

- Preserve source/base color as visual evidence and remove baked illumination only when the estimate is credible.
- Apply available roughness, metallic, normal, and height evidence only to mapped surfaces with known conventions.
- Generate normals from final geometry when there is no trustworthy normal texture. Use height displacement selectively; do not displace the entire character from a monocular depth image.
- Generate AO and cast shadows from the model and chosen lights. Keep these separate from base color where possible.
- For exported textures, use sRGB for color/albedo and linear data interpretation for roughness, metallic, AO, normals, and displacement. Record normal-map convention and UV orientation.

### 5. Validation and refinement

The AI pipeline compares rendered views with the reference and available evidence. Start with aligned silhouette and landmark comparison, then evaluate components, material regions, and surface detail. Use confidence to decide which mismatch should change geometry and which should be recorded as unresolved. A missing map is not a reason to halt; low-confidence evidence should not outweigh the source image.

The user-facing UI remains focused on model preview and GLB/FBX export. Sculpt authoring, AI analysis, evidence generation, and comparison belong to the pipeline.

## Practical map contract

Each evidence map should have a small manifest entry rather than relying on its filename alone:

```json
{
  "channel": "depth",
  "path": "maps/depth.png",
  "source": "ai-estimate-from-reference",
  "width": 1024,
  "height": 1024,
  "projection": "perspective-relative",
  "valueRange": "near-to-far",
  "confidence": 0.62
}
```

The first implementation can use PNG for masks and visual checks, while retaining normalized values and conventions in the manifest. Avoid quantizing depth or normals more than necessary; use higher-precision formats when the toolchain supports them. Maps for a view must share that view's crop and coordinate system.

## Implementation order

| Phase | Build | Acceptance focus |
| --- | --- | --- |
| 0 — Image-only path | One image enters analysis, assessment, spec, geometry, preview, and export without missing-map prompts | Missing optional maps never block factory generation |
| 1 — Useful visual evidence | Silhouette/parts, landmarks, confidence, and relative depth where available | Evidence is aligned to source and carries provenance/confidence |
| 2 — Geometry fit | Parameterized blockout, shape priors, and multi-view constraints when views exist | Silhouette and major proportions improve before small detail |
| 3 — Material evidence | Base color and selected PBR estimates; optional asset packaging | Unsupported channels remain unknown/defaulted explicitly |
| 4 — Derived render maps | Geometry-based normals, AO, and light-cast shadows | Outputs are generated from the model, not mislabeled as image prerequisites |
| 5 — Scale and speed | Shared feature extraction, caching, selective inference, adaptive tessellation, and texture compression | Measure latency, VRAM, fidelity, and export size on representative cases |

Do not begin by building fifteen independent map predictors. First prove the one-image build path, then add evidence that measurably improves geometry or materials. A map-generation stage can add time; speed comes from shared analysis, caching, and avoiding unnecessary predictions.

## Current repository pieces

These tools provide useful foundations; they do not yet constitute the full automatic multi-task AI reconstruction architecture above:

- [`stage1_intake/probe_image.py`](../forge/stage1_intake/probe_image.py) — image metadata checks.
- [`stage1_intake/inventory_reference_evidence.py`](../forge/stage1_intake/inventory_reference_evidence.py) — records supplied images/maps and explicitly marks absent optional channels before modeling.
- [`stage1_intake/prepare_character_sheet.py`](../forge/stage1_intake/prepare_character_sheet.py) — optional crop/mask/landmark packaging for multi-view sheets.
- [`stage1_intake/extract_pbr_evidence.py`](../forge/stage1_intake/extract_pbr_evidence.py) — heuristic reference-derived material evidence with confidence checks.
- [`stage3_build/visual_hull.py`](../forge/stage3_build/visual_hull.py) — silhouette-based voxel carving for supported multi-view input.
- [`stage3_build/uv_unwrap.py`](../forge/stage3_build/uv_unwrap.py) — UV charting and packing for mesh data.
- [`stage3_build/generate_threejs_factory.py`](../forge/stage3_build/generate_threejs_factory.py) — quality-gated TypeScript model factory generation.
- [`grimoire/build/implicit_sdf_modeling.md`](../grimoire/build/implicit_sdf_modeling.md) — AI-authored SDF brush semantics, per-component detail budgets, and limits.
- [`tools/rust-preview/build-model.mjs`](../tools/rust-preview/build-model.mjs) — bundle a generated factory into the preview/export UI.

Automatic shared-encoder map inference and general calibrated multi-view depth fusion remain future work. Keep the image-only path working while those capabilities are added incrementally.

### Landmark fitting for complex forms

For aligned orthographic references, mark matching visible features and run
`python forge/stage4_review/fit_orthographic_landmarks.py landmarks.json --out-dir work/landmark-fit`
before shaping the anatomy, and again when reviewing edits. Supply one entry per available view.
Coordinates are pixels in each crop. The frame is [center X, floor Y, height in pixels] measured
from corresponding alignment anchors. The side figure must face image-left. Use the same landmark
IDs for matching anatomy and omit occluded points.

```json
{
  "views": [
    {"kind": "front", "image": "front.png", "frame": [250, 990, 970], "points": {
      "chin": {"pixel": [251, 143], "confidence": 0.9}
    }}
  ],
  "modelLandmarks": {"chin": [0, 0.865, 0.12]}
}
```

Image paths resolve relative to the JSON file. Optional model landmarks use +Y up, +X to
image-right in front view, and +Z forward, in units of body height. Use the same floor and
centerline as the reference. The report keeps unobserved axes null and reports pixel residuals
for each view. Green marks observed positions, blue marks fitted positions, and red marks the
model. Check large residuals for pose or registration disagreements before editing geometry.
Use stable fit points to guide the next face, garment, or limb edit, then review the surrounding
shape from all available views. This stage produces point overlays on the reference images.

### Aligned silhouette review

Capture each model view with an orthographic camera matching the reference direction. Export a
binary white-on-black subject mask with the ground, grid, and shadows hidden. Prepare an equivalent
reference mask and inspect it for holes or lost parts. Register both masks using the same landmarks
and units. Keep these frames fixed before and after edits so scale and alignment changes stay visible.

Run `python forge/stage4_review/compare_aligned_silhouettes.py review.json --out-dir work/silhouettes`
with a manifest like this. Paths are relative to the manifest.

```json
{
  "views": [
    {
      "kind": "front",
      "reference": {"mask": "front-mask.png", "frame": [260, 790, 740]},
      "render": {"mask": "front-render-mask.png", "frame": [340, 720, 640]},
      "window": [-0.32, 0.0, 0.32, 1.0],
      "regions": {"head": [-0.3, 0.52, 0.3, 1.0], "jacket": [-0.32, 0.19, 0.32, 0.55]}
    }
  ]
}
```

Each frame lists centerline X, floor Y, and pixels per body height. Window and region bounds are
[min X, min Y, max X, max Y] in body-height units with Y up. Pad the images so both include the
whole comparison window. Use identical regions when comparing revisions. The PNG overlays mark
missing model coverage in red and excess coverage in blue. The JSON reports intersection over union
and pixel counts for each region. Regions locate silhouette errors. Use landmark and surface
reviews for features inside the outline, such as the eyes, glasses, and garment seams.

### Lattice deformation for landmark fitting

Set `geometryDescriptor.lattice` on a component to adjust its existing form before binding and
export. Define the cage in scaled, component-local geometry coordinates. For an attachment-aligned
primitive, use its mesh axes before the attachment rotation. The grid counts control points on
each axis and accepts two through six. Omitted control points have zero offset.

```json
{
  "min": [-0.15, -0.16, -0.12],
  "max": [0.15, 0.16, 0.12],
  "divisions": [3, 3, 3],
  "controls": [
    {"index": [0, 0, 2], "offset": [-0.012, 0, 0.004]},
    {"index": [2, 0, 2], "offset": [0.012, 0, 0.004]}
  ]
}
```

The generator blends nearby offsets with trilinear interpolation. Points outside the cage sample
its nearest boundary, so enclose the mesh for a whole-form adjustment or leave the boundary
controls at zero for a localized one. The edit retains topology and UVs and updates normals and
bounds. Use small moves and compare fixed front and side views again. Independent parts such as
glasses or eyes need corresponding placement edits when the surface beneath them moves.

### Optional depth-map blockout from front and rear

When a turnaround has clean front and rear outlines, run
`python forge/stage3_build/reconstruct_scanline_mesh.py sheet.png layout.json --out-dir work/depth-blockout`.
This experimental route uses Pillow, NumPy, and SciPy. The rest of intake can still use one image.
Supply the following layout after checking the crops. The front and rear frames give center X, floor
Y, and body height in source pixels. The window gives [min X, min Y, max X, max Y] in body heights.
Keep the entire window within both views. The tool mirrors the rear into front coordinates.

```json
{
  "front": [338, 421, 388],
  "rear": [101, 420, 387],
  "window": [-0.26, -0.026, 0.20, 1.025],
  "halfDepth": [[0, 0.038], [0.23, 0.077], [0.53, 0.036], [0.77, 0.162], [1.03, 0.038]]
}
```

Inspect the extracted and merged masks for lost limbs or props before trusting the mesh. The output
includes smoothed 16-bit front and rear depth maps, indexed mesh JSON, and a Three.js factory for the
previewer. The depth profile contains [height, half-depth] pairs in body heights. The current tool
uses one profile for the whole subject and produces a symmetric depth estimate. It can smooth depth
without changing the extracted mask. It cannot recover the original wireframe, facial relief,
isolated layers, or unseen thickness. Record the maps as inferred. If a registered side view exists,
use it to constrain the blockout. Refine the head, garments, limbs, and props as separate forms and
compare fixed-camera renders before accepting the result.

### Fit a component lattice from measured landmarks

First put a valid lattice on the component in the sculpt spec. List only the controls the fitter
may adjust, using zero offsets for newly enabled controls. Record baseline mesh landmarks **before
the lattice is applied**, in scaled component-local geometry units. Register each orthographic
view against the same axes. The component axes must align with the review axes for this fitter.
The view frame is [pixel X of the local origin, pixel Y of the local origin, pixels per model unit].
Pin existing good features by adding their observed landmarks to the fit.

```json
{
  "componentId": "face",
  "modelLandmarks": {"chin": [0, -0.12, 0.09]},
  "views": [
    {"kind": "front", "frame": [300, 320, 700], "points": {
      "chin": {"pixel": [300, 404], "confidence": 1}
    }},
    {"kind": "side", "frame": [290, 320, 700], "points": {
      "chin": {"pixel": [214, 404], "confidence": 0.9}
    }}
  ]
}
```

Run `python forge/stage4_review/fit_component_lattice.py sculpt.json fit-evidence.json --max-move 0.02 --out fitted.json --report fit-report.json`.
The fitter bounds each axis adjustment per control and penalizes large edits. It records projected
error per landmark and view. It writes a candidate spec only if overall error drops and neither
an individual landmark nor a view degrades beyond the pixel tolerance. Rebuild the candidate and
compare fixed-camera silhouettes, surface shape, and part clearance before accepting it. Keep the
previous spec when the render shows a regression. A single view fits only its measured axes.

### Research when the reference leaves a modeling decision open

Use the available local geometry and material references first. If they leave a specific question
unanswered, use web research when available. Search for the construction, anatomy, weathering, or
tool behavior that affects the model. Prefer official manuals, manufacturer diagrams, and primary
references. In the assessment or evidence notes, record the question, source URL, and which
geometry or material choice the source informed. Keep sourced priors distinct from measurements
of the user's image. Continue from the available evidence when research is unavailable or
inconclusive. For complex models, verify the research-driven change in the same comparison views.
