# Implicit SDF Modeling

This is WS1. It gives the generator a code-side implicit surface path for shapes
that need one welded organic body instead of a stack of separate primitives.

Use it when the reference calls for smooth unions, blended limbs, soft transitions,
or another form that breaks down if you keep stacking boxes and capsules.

## What the spec carries

The spec uses `component.topologyClass: "implicit"` together with
`geometryDescriptor.sdf`.

The descriptor is limited to these primitive types:

```json
{
  "primitives": [
    { "id": "torso", "type": "capsule", "radius": 0.28, "height": 1.1 },
    { "id": "head", "type": "sphere", "radius": 0.34 }
  ],
  "operations": [
    { "type": "smooth-union", "left": "torso", "right": "head", "radius": 0.12, "id": "body" }
  ],
  "resolution": 64,
  "bounds": { "min": [-1.2, -1.6, -1.2], "max": [1.2, 1.6, 1.2] }
}
```

Supported primitives are `sphere`, `capsule`, `box`, `cone`, and `ellipsoid`.
Supported operations are `smooth-union`, `subtract`, and `intersect`.

## Sculpt strokes

An optional ordered `strokes` array adds localized, reproducible brush edits to the composed field:

```json
"strokes": [
  { "type": "draw", "position": [0.0, 0.42, 0.0], "radius": 0.22, "strength": 0.08 },
  { "type": "carve", "position": [0.1, 0.2, 0.0], "radius": 0.1, "strength": 0.05 }
]
```

`draw` pushes the surface outward and `carve` pushes it inward with a smooth Gaussian falloff.
Strokes are evaluated in component-local coordinates before polygonization. Radius
and strength use the same units as the SDF; strength is capped at twice the brush radius. Up to 256
strokes are accepted. Use `draw` for Blender-style draw/inflate edits and `carve` for crease-like
cuts; these are geometric edits, not texture detail.

## Limits

- `primitives` must be non-empty and stay at or below 64 entries.
- `operations` is optional, but when present it stays at or below 128 entries.
- `strokes` is optional, but when present it stays at or below 256 entries.
- `resolution` must stay between 4 and 128. Higher values preserve smaller silhouette features,
  at a cubic sampling cost; use the smallest grid that resolves the target detail.
- Optional bounds, when present, must have ordered `min` and `max` vectors.

## Generator behavior

The generator samples the SDF, polygonizes it, and derives normals from the field gradient.
The output is still procedural code, not an imported mesh. `performanceBudget.targetTriangles`
can lower the sampling grid to its tier ceiling (24 / 40 / 64), so high-resolution fields remain
opt-in for hero meshes without a restrictive triangle budget.

The emitted geometry keeps the default pipeline unchanged when no SDF block is
present. Subdivision is not available on the emitted `implicit sdf` path.

## Validation rules

- `geometryDescriptor.sdf` must be structurally valid before codegen.
- `sdf` and `visualHull` cannot live on the same component.
- `sdf` and `subdivide` cannot be combined for the implicit path.
- Primitive and operation ids must stay unique.

## Acceptance criteria

- A torso plus limb fixture emits one welded geometry with continuous normals.
- Default object-only specs stay byte-identical.
- Forge unit tests pass and the showcase TypeScript smoke stays clean.
