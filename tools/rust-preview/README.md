# gpu2threejs native preview shell

The Rust application hosts generated HTML previews and a bundled local Three.js model viewer.
The standalone viewer loads single-file `.glb` models, supports orbit and
standard camera/surface inspection, and exports the loaded scene to binary GLB or FBX. All viewer
modules and exporters are bundled with the repository; model viewing and export do not fetch
JavaScript from the internet. Windows requires the WebView2 Runtime.

## Build the viewer bundle

```powershell
npm ci
npm run build
cargo run --release -- path\to\model.glb
```

## Preview an AI-generated model

The AI workflow starts from the supplied reference image. Depth, height, roughness, normal, and
shadow maps are useful when the analysis stage can produce them, but none is a prerequisite; with
only one image, continue through sculpt-spec authoring and factory generation using the visible
evidence and record uncertain depth/material details for review.

After the pipeline generates a `create<Name>Model()` TypeScript factory, build and optionally open
its preview:

```powershell
npm run build:model -- path\to\createModel.ts --out-dir work\model-preview --assets-dir work\model-maps --name "Model name" --open
```

The command bundles the factory with the local Three.js runtime, copies optional map assets while
preserving their relative paths, creates the preview page, and opens it in the native viewer. The
factory should reference those maps with paths relative to the preview page. The viewer provides
inspection plus GLB and FBX export; it does not edit the model or require maps to proceed.

Three.js is MIT licensed. The FBX exporter is MIT licensed by Comfy Org, and its `fflate`
dependency is MIT licensed; notices are kept in `THREE-LICENSE.txt`, `FBX-LICENSE.txt`, and
`FFLATE-LICENSE.txt`.

For automated comparison of any loaded GLB or generated factory, call
`window.captureModelReview('front')` in the viewer. It returns PNG data URLs for the orthographic
beauty render and silhouette, plus the pixel frame needed by the silhouette comparison manifest.
Pass the returned `registration` as the second argument when capturing a revision in the same model
coordinate system. Use the same viewport size for repeated captures. Use `front`, `side`, or `back`.
The mask shows visible mesh geometry with a solid material. Alpha-cutout details need a separate
mask if their transparency defines the silhouette.
