import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { GLTFExporter } from 'three/examples/jsm/exporters/GLTFExporter.js';
import { FBXExporter } from '@comfyorg/fbx-exporter-three';

const stage = document.querySelector('#stage');
const hint = document.querySelector('#hint');
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xeee9e9);
const camera = new THREE.PerspectiveCamera(35, 1, 0.01, 10000);
camera.position.set(4, 3, 6);
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1;
stage.prepend(renderer.domElement);
scene.add(new THREE.HemisphereLight(0xffffff, 0x766b68, 2));
const key = new THREE.DirectionalLight(0xffffff, 3);
key.position.set(3, 6, 5);
scene.add(key);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
const grid = new THREE.GridHelper(10, 20, 0x8b8b8b, 0xcacaca);
scene.add(grid);
let model = null;
const fileInput = document.querySelector('#file');
const loader = new GLTFLoader();

function resize() {
  const w = stage.clientWidth, h = stage.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / Math.max(h, 1);
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(stage);
resize();
renderer.setAnimationLoop(() => { controls.update(); renderer.render(scene, camera); });

function frame(object) {
  const box = new THREE.Box3().setFromObject(object);
  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const span = Math.max(size.x, size.y, size.z, 0.1);
  controls.target.copy(center);
  camera.position.copy(center).add(new THREE.Vector3(span * 1.6, span * 1.05, span * 2.2));
  camera.near = span / 1000;
  camera.far = span * 100;
  camera.updateProjectionMatrix();
  grid.position.y = box.min.y;
  controls.update();
}

function enableExports(yes) {
  document.querySelector('#export-glb').disabled = !yes;
  document.querySelector('#export-fbx').disabled = !yes;
}

function loadScene(gltf, name) {
  if (model) scene.remove(model);
  model = gltf.scene;
  model.name ||= name.replace(/\.[^.]+$/, '');
  model.animations = gltf.animations || [];
  scene.add(model);
  frame(model);
  hint.hidden = true;
  enableExports(true);
}

export function loadGeneratedModel(root, name = 'Generated model') {
  loadScene({ scene: root, animations: root.animations || [] }, name);
}

async function loadUrl(url, name) {
  hint.textContent = `Loading ${name}…`;
  hint.hidden = false;
  try {
    loadScene(await loader.loadAsync(url), name);
  } catch (error) {
    hint.textContent = `Could not load ${name}: ${error.message}`;
    enableExports(false);
  }
}

fileInput.addEventListener('change', async () => {
  const file = fileInput.files?.[0];
  if (!file) return;
  if (!/\.glb$/i.test(file.name)) {
    hint.textContent = 'Open a single-file .glb model.';
    hint.hidden = false;
    return;
  }
  const url = URL.createObjectURL(file);
  await loadUrl(url, file.name);
});
document.querySelector('#reset').addEventListener('click', () => { if (model) frame(model); });
document.querySelector('#view').addEventListener('change', (event) => {
  if (!model) return;
  const box = new THREE.Box3().setFromObject(model);
  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const span = Math.max(size.x, size.y, size.z, 0.1) * 2.8;
  const directions = {
    front: new THREE.Vector3(0, 0, 1), back: new THREE.Vector3(0, 0, -1),
    side: new THREE.Vector3(1, 0, 0), perspective: new THREE.Vector3(1.6, 1.05, 2.2).normalize(),
  };
  camera.position.copy(center).addScaledVector(directions[event.target.value], span);
  camera.lookAt(center);
  controls.target.copy(center);
});
document.querySelector('#surface').addEventListener('change', (event) => {
  if (!model) return;
  model.traverse((object) => {
    if (!object.isMesh) return;
    if (!object.userData.originalMaterial) object.userData.originalMaterial = object.material;
    if (event.target.value === 'normals') {
      object.material = new THREE.MeshNormalMaterial();
    } else if (event.target.value === 'wireframe') {
      const source = object.userData.originalMaterial;
      object.material = (Array.isArray(source) ? source : [source]).map((material) =>
        new THREE.MeshBasicMaterial({ color: material.color || 0xd8d8d8, wireframe: true }));
    } else {
      object.material = object.userData.originalMaterial;
    }
  });
});

function download(data, filename, type) {
  const blob = data instanceof Blob ? data : new Blob([data], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

document.querySelector('#export-glb').addEventListener('click', () => {
  if (!model) return;
  const original = [];
  model.traverse((object) => {
    if (object.isMesh && object.userData.originalMaterial) {
      original.push([object, object.material]);
      object.material = object.userData.originalMaterial;
    }
  });
  new GLTFExporter().parse(model, (result) => {
    for (const [object, material] of original) object.material = material;
    download(result, `${model.name || 'model'}.glb`, 'model/gltf-binary');
  }, (error) => {
    for (const [object, material] of original) object.material = material;
    hint.textContent = `GLB export failed: ${error.message}`;
    hint.hidden = false;
  }, { binary: true, animations: model.animations || [], maxTextureSize: 4096 });
});

document.querySelector('#export-fbx').addEventListener('click', async () => {
  if (!model) return;
  try {
    const bytes = await new FBXExporter().parseAsync(model, {
      preset: 'blender', animations: model.animations || [], includeAnimations: true,
    });
    download(bytes, `${model.name || 'model'}.fbx`, 'application/octet-stream');
  } catch (error) {
    hint.textContent = `FBX export failed: ${error.message}`;
    hint.hidden = false;
  }
});

const initialModel = new URLSearchParams(location.search).get('model');
if (initialModel) loadUrl(initialModel, initialModel.split('/').pop() || 'model.glb');
window.addEventListener('dragover', (event) => event.preventDefault());
window.addEventListener('drop', async (event) => {
  event.preventDefault();
  const file = event.dataTransfer?.files?.[0];
  if (!file) return;
  fileInput.files = event.dataTransfer.files;
  fileInput.dispatchEvent(new Event('change'));
});
