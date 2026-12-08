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
| Shadow map | Render output, not an input requirement | Shadows cast by a specified light | Generate from the reconstructed model and scene lighting. Do not use painted reference shadows as geometric depth. |
| Opacity / emissive / transmission / clearcoat / anisotropy | Conditional | Special material behavior | Add only when the reference visibly supports that property. |

The phrase “map” does not imply each channel needs a separate AI model. Prefer one shared image-analysis pass with multiple evidence outputs, or request expensive outputs only when the object and build need them.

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
- When available, record supplementary views and maps with their source, dimensions, color space, projection, and confidence.
- Keep the source image and generated evidence as separate artifacts. Never silently replace the source with an inferred map.

### 2. AI analysis

From the same source image, estimate the evidence that is useful for that subject: foreground mask, semantic part regions, landmarks, boundaries, relative depth, visible-surface normals, and broad material/color regions. Skip irrelevant outputs. Attach uncertainty to predictions rather than inventing certainty.

For one view, distinguish **visible evidence** from **assumptions about hidden sides**. A body template, symmetry, repeated structure, or known object class can guide the unseen parts, but these are priors and should be identified as such.

### 3. Sculpt specification and geometry

- Convert landmarks and silhouette proportions into a coarse component hierarchy and dimensions.
- Build large forms and silhouette first. Use analytic primitives or SDFs for blockout; use triangles/polygons, subdivision, and smoothing where the form needs them.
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
- [`stage1_intake/prepare_character_sheet.py`](../forge/stage1_intake/prepare_character_sheet.py) — optional crop/mask/landmark packaging for multi-view sheets.
- [`stage1_intake/extract_pbr_evidence.py`](../forge/stage1_intake/extract_pbr_evidence.py) — heuristic reference-derived material evidence with confidence checks.
- [`stage3_build/visual_hull.py`](../forge/stage3_build/visual_hull.py) — silhouette-based voxel carving for supported multi-view input.
- [`stage3_build/uv_unwrap.py`](../forge/stage3_build/uv_unwrap.py) — UV charting and packing for mesh data.
- [`stage3_build/generate_threejs_factory.py`](../forge/stage3_build/generate_threejs_factory.py) — quality-gated TypeScript model factory generation.
- [`tools/rust-preview/build-model.mjs`](../tools/rust-preview/build-model.mjs) — bundle a generated factory into the preview/export UI.

Automatic shared-encoder map inference and general calibrated multi-view depth fusion remain future work. Keep the image-only path working while those capabilities are added incrementally.
