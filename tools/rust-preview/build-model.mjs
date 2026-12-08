#!/usr/bin/env node
import { spawn } from 'node:child_process';
import { readFile, writeFile, mkdir, cp } from 'node:fs/promises';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

function usage() {
  console.log(`Build a standalone preview from an AI-authored Three.js model factory.

Usage:
  node build-model.mjs <factory.ts> [--out-dir DIR] [--assets-dir DIR] [--name NAME] [--open]

Maps and extra views are optional. The factory may use the reference image and any maps
available in its sculpt spec. The output preview includes GLB and FBX export controls.`);
}

const args = process.argv.slice(2);
if (args.includes('--help') || args.includes('-h') || args.length === 0) {
  usage();
  process.exit(args.length === 0 ? 2 : 0);
}

const factoryArg = args[0];
let outDirArg;
let assetsDirArg;
let modelName;
let openPreview = false;
for (let i = 1; i < args.length; i += 1) {
  if (args[i] === '--out-dir') outDirArg = args[++i];
  else if (args[i] === '--assets-dir') assetsDirArg = args[++i];
  else if (args[i] === '--name') modelName = args[++i];
  else if (args[i] === '--open') openPreview = true;
  else throw new Error(`Unknown argument: ${args[i]}`);
}

const root = path.dirname(fileURLToPath(import.meta.url));
const factoryPath = path.resolve(factoryArg);
const source = await readFile(factoryPath, 'utf8');
const match = source.match(/export\s+function\s+(create[A-Za-z0-9_$]*Model)\s*\(/);
if (!match) throw new Error('Factory must export a function named create<Name>Model().');
const factoryName = match[1];
modelName ||= factoryName.replace(/^create/, '').replace(/Model$/, '').replace(/([a-z0-9])([A-Z])/g, '$1 $2');
const outDir = path.resolve(outDirArg || path.join(path.dirname(factoryPath), 'preview'));
await mkdir(outDir, { recursive: true });
if (assetsDirArg) {
  const assetsDir = path.resolve(assetsDirArg);
  if (assetsDir === outDir || outDir.startsWith(`${assetsDir}${path.sep}`)) {
    throw new Error('--assets-dir must not contain the preview output directory.');
  }
  await cp(assetsDir, outDir, { recursive: true, force: true });
}

const viewerSource = path.join(root, 'viewer-src.js');
const entry = `import { ${factoryName} } from ${JSON.stringify(factoryPath)};\n` +
  `import { loadGeneratedModel } from ${JSON.stringify(viewerSource)};\n` +
  `const model = ${factoryName}();\n` +
  `loadGeneratedModel(model, ${JSON.stringify(modelName)});\n`;
const bundlePath = path.join(outDir, 'model-preview.bundle.js');
await build({
  stdin: { contents: entry, resolveDir: path.dirname(factoryPath), sourcefile: 'model-preview-entry.js', loader: 'js' },
  absWorkingDir: root,
  nodePaths: [path.join(root, 'node_modules')],
  bundle: true,
  format: 'esm',
  platform: 'browser',
  target: ['es2022'],
  outfile: bundlePath,
  legalComments: 'external',
});

const viewerTemplate = await readFile(path.join(root, 'viewer.html'), 'utf8');
const html = viewerTemplate.replace('/viewer.bundle.js', '/model-preview.bundle.js');
const htmlPath = path.join(outDir, 'model-preview.html');
await writeFile(htmlPath, html);
console.log(`Preview created: ${htmlPath}`);
console.log('Maps and extra views are optional; the source image can be the only visual input.');

if (openPreview) {
  const cargo = process.platform === 'win32' ? 'cargo.exe' : 'cargo';
  const child = spawn(cargo, ['run', '--release', '--', htmlPath], {
    cwd: root,
    stdio: 'inherit',
    shell: process.platform === 'win32',
  });
  child.on('error', (error) => { throw error; });
}
