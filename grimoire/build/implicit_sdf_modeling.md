# Implicit SDF Modeling

This is the AI-directed sculpt path for a welded organic surface instead of a stack of separate
primitives. Use it for blended limbs, soft transitions, and localized edits. The user UI remains
preview/export only; the AI authors deterministic operations in the sculpt spec.

## Spec and feature scale

The spec uses `component.topologyClass: "implicit"` together with `geometryDescriptor.sdf`:

```json
{
  "primitives": [
    { "id": "torso", "type": "capsule", "radius": 0.28, "height": 1.1 },
    { "id": "head", "type": "sphere", "radius": 0.34 }
  ],
  "operations": [
    { "type": "smooth-union", "left": "torso", "right": "head", "radius": 0.12, "id": "body" }
  ],
  "strokes": [
    { "type": "clay", "position": [0, 0.2, 0], "radius": 0.3, "strength": 0.08, "symmetry": "x" },
    { "type": "smooth", "position": [0, 0.2, 0], "radius": 0.18, "strength": 0.25 },
    { "type": "flatten", "position": [0, -0.2, 0], "normal": [0, 1, 0], "radius": 0.2, "strength": 0.35 },
    { "type": "mask", "position": [0, 0.6, 0], "radius": 0.2, "strength": 0.9 }
  ],
  "resolution": 64,
  "minFeatureSize": 0.035,
  "bounds": { "min": [-1.2, -1.6, -1.2], "max": [1.2, 1.6, 1.2] }
}
```

Supported primitives are `sphere`, `capsule`, `box`, `cone`, and `ellipsoid`. Supported field
operations are `smooth-union`, `subtract`, and `intersect`.

`minFeatureSize` is optional. With explicit bounds, it asks for roughly two sampling cells across
the smallest feature. The generator chooses a per-component resolution, then clamps it to the
absolute limit and `performanceBudget` tessellation tier. Generated geometry records requested
and actual resolution plus whether a budget limited detail. This is per-component adaptive
resolution, not a locally adaptive octree mesh. Put a small high-detail form in its own SDF
component when it needs a finer grid than the body.

## AI-authored brush set

The AI places an ordered list of brush dabs in component-local coordinates. Several adjacent dabs
describe a longer stroke. Field brushes change the implicit surface before polygonization; mesh
brushes operate on connected surface vertices afterward.

| Brush | Effect | Strength units |
| --- | --- | --- |
| `draw` | Build up the surface | SDF distance |
| `inflate` | Tighter local build-up | SDF distance |
| `clay` | Broad clay-like build-up | SDF distance |
| `carve` | Smooth inward cut | SDF distance |
| `crease` | Narrow groove | SDF distance |
| `smooth` | Relax local vertices toward their neighbors | 0–1 blend |
| `flatten` | Move the local surface toward a plane through `position` | 0–1 blend; requires `normal` |
| `pinch` | Pull nearby vertices toward the dab center | 0–1 blend |
| `grab` | Translate nearby vertices by `offset` | 0–1 blend; requires `offset` |
| `mask` | Protect a region from later dabs in the same list | 0–1 protection |

All dabs accept `falloff: "smooth" | "linear"` and optional `symmetry: "x" | "y" | "z"`.
Symmetry mirrors across that component-local axis through the origin. Field-brush radius and
strength use model units; mesh-brush strength is normalized to 0–1. Flatten normals and grab offsets
must be nonzero vectors. A mask affects only later operations and does not alter the rendered
surface by itself.

## AI sculpting sequence

1. Fit the blockout to the reference silhouette, landmarks, and any additional views. Keep
   uncertain or hidden regions identified as inferred.
2. Add large forms with SDF primitives and smooth unions. Use symmetry only where the reference
   supports it.
3. Use `draw`/`clay`/`inflate` for volume; `carve`/`crease` for grooves; `grab` for silhouette
   movement; `flatten` for planes; `pinch` for narrow transitions; and `smooth` to remove local
   surface noise.
4. Place `mask` dabs before operations that must preserve facial features, garment seams, or other
   identity-defining regions.
5. Set `minFeatureSize` from the smallest important visible form and review the reported actual
   resolution. If the tier cap limits it, raise the component budget or split fine geometry into a
   separate component rather than silently claiming the feature was resolved.
6. Remesh organic blends through the SDF surface-net polygonizer. Use subdivision for supported
   polygonal components and decimation only after the silhouette and sharp boundaries are reviewed.
7. Compare front/side/back renders against available image evidence, then run the existing joint
   deformation and material checks for characters and textured surfaces.

## Limits and interactions

- `primitives`: 1–64; `operations`: up to 128; `strokes`: up to 256.
- `resolution`: 4–128. Sampling cost grows cubically; prefer the smallest grid that keeps important
  forms visible under the active triangle budget.
- `minFeatureSize`, when used, must be positive and requires explicit ordered bounds.
- `smooth` defaults to one masked Laplacian pass per dab. Strong smoothing can shrink a form; use a mask or
  several gentle dabs and check the silhouette.
- `sdf` and `visualHull` cannot be on the same component. `sdf` and the separate Catmull-Clark
  subdivision descriptor cannot be combined on one component.

The emitted geometry remains procedural Three.js code. It does not import an external sculpt mesh.

### Smoothing near silhouette landmarks

Use a local smooth dab with `"smoothMode": "tangent"` and `"iterations": 2` to even out
vertex spacing near a cheek, sleeve, or other rounded form. This projects each smoothing move
onto the current tangent plane to reduce inward drift. Start at low strength and mask protected
features. Check the same orthographic views before and after the edit. The filter does not
guarantee constant volume or preserve a sharp crease by itself. Ordinary smooth dabs retain the
one-pass Laplacian default. Both modes accept one to six iterations.

### Removing volume, joining forms, and quick smoothing

Use `deflate` to remove volume with the same radius and falloff as `inflate`. Both strengths
are positive. Use `auto-smooth` for local tangent smoothing with two passes by default. It
respects masks. Use a low strength around silhouette and feature boundaries.

Use an SDF `union` operation between two overlapping fields in the same component to combine
them while keeping a sharper intersection. Use `smooth-union` and a blend radius for a rounded
transition. Disjoint fields remain separate islands. Keep independent parts separate when they
have distinct materials, movement, or visible seams.

### Proportional transforms and edge control

Use `scale` with three positive axis factors or `rotate` with three local Euler angles in
radians. Both use the dab position as pivot and respect radius, falloff, masks, and symmetry.
For example, `{"type":"scale","position":[0,0,0],"radius":0.3,"strength":0.6,"scale":[1.1,1,1]}`
widens the local form. Set `connectedOnly: true` to limit the stroke to vertices reachable
from the nearest affected vertex through affected edges. Use the existing crease brush for localized grooves. For bevels, set `bevelRadius`
on individual SDF box primitives to round their edges. Per-edge bevel weights are outside this
box-based implementation.

Set `standProud.mode: "fit"` alongside `againstComponentId`, `clearance`, and `maxPush` to
adjust a layer inward or outward toward a supported analytic ring-stack surface. The existing
push mode remains the default. Inspect the reported unresolved count and check the fit from
multiple angles.

Set `geometryDescriptor.solidify: {"thickness": 0.02}` on a `plane-card` to create a closed
panel centered on the original plane. Thickness is in model units. This implementation is for
flat panels, with lattice deformation available afterward to curve the panel.
