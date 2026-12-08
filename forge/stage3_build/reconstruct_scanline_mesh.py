#!/usr/bin/env python3
"""Experimental front/rear silhouette to depth and mesh reconstruction.

Requires Pillow, NumPy and SciPy. View frames are explicit. Depth is inferred
from an authored per-height profile and each scanline's foreground intervals.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage


def aligned_mask(image, frame, x, y, reflect=False):
    center, floor, height = frame
    cols = np.rint(center + (-x if reflect else x) * height).astype(int)
    rows = np.rint(floor - y * height).astype(int)
    if min(cols) < 0 or max(cols) >= image.shape[1] or min(rows) < 0 or max(rows) >= image.shape[0]:
        raise ValueError("sampling window exceeds source image")
    crop = image[np.ix_(rows, cols)]
    background = np.median(image[:8, :].reshape(-1, 3), axis=0)
    mask = np.max(np.abs(crop - background), axis=2) > 16
    mask = ndimage.binary_fill_holes(ndimage.binary_closing(mask))
    labels, count = ndimage.label(mask)
    counts = np.bincount(labels.ravel(), minlength=count + 1)
    counts[0] = 0
    return (labels == counts.argmax()) if counts.max() else mask


def build_maps(mask, x, y, profile):
    front = np.full(mask.shape, np.nan)
    rear = front.copy()
    for row, height in enumerate(y):
        half_depth = np.interp(height, *np.asarray(profile).T)
        edges = np.flatnonzero(np.diff(np.r_[False, mask[row], False]))
        for start, end in edges.reshape(-1, 2):
            u = 2 * (np.arange(end - start) + .5) / (end - start) - 1
            radius = min(half_depth, (end - start) * (x[1] - x[0]) * .68)
            extent = radius * np.sqrt(1-u*u)
            front[row, start:end] = extent
            rear[row, start:end] = -extent
    # Smooth depth across neighboring rows without changing the measured outline.
    sigma = (3.0, 0.8)
    coverage = ndimage.gaussian_filter(mask.astype(float), sigma)
    distance = ndimage.distance_transform_edt(mask)
    edge_blend = np.clip(distance / 3.0, 0, 1)
    for depth in (front, rear):
        nearby = ndimage.gaussian_filter(np.nan_to_num(depth), sigma)
        smoothed = nearby[mask] / coverage[mask]
        depth[mask] = smoothed * edge_blend[mask]
    return front, rear


def mesh_from_maps(mask, front, rear, x, y):
    # One front and back surface per sample. Shared rim vertices close each grid patch.
    vertices, indices, ids = [], [], {}
    filled = mask[:-1,:-1] & mask[1:,:-1] & mask[:-1,1:] & mask[1:,1:]

    def vertex(r,c,side):
        key=(r,c,side)
        if key not in ids:
            ids[key]=len(vertices)
            vertices.append([x[c],y[r],(front if side else rear)[r,c]])
        return ids[key]

    for r,c in np.argwhere(filled):
        corners=[(r,c),(r+1,c),(r+1,c+1),(r,c+1)]
        f=[vertex(*point,True) for point in corners]
        b=[vertex(*point,False) for point in corners]
        indices.extend([f[0],f[1],f[2],f[0],f[2],f[3],b[0],b[2],b[1],b[0],b[3],b[2]])
        for i,(dr,dc) in enumerate(((0,-1),(1,0),(0,1),(-1,0))):
            nr,nc=r+dr,c+dc
            if 0<=nr<filled.shape[0] and 0<=nc<filled.shape[1] and filled[nr,nc]:
                continue
            j=(i+1)%4
            indices.extend([f[i],b[i],b[j],f[i],b[j],f[j]])
    return vertices, indices


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image",type=Path)
    parser.add_argument("layout",type=Path)
    parser.add_argument("--out-dir",type=Path,required=True)
    args=parser.parse_args()
    layout=json.loads(args.layout.read_text(encoding="utf-8"))
    source=np.asarray(Image.open(args.image).convert("RGB"),dtype=float)
    xmin,ymin,xmax,ymax=layout["window"]
    x=np.linspace(xmin,xmax,100)
    y=np.linspace(ymax,ymin,150)
    front_mask=aligned_mask(source,layout["front"],x,y)
    rear_mask=aligned_mask(source,layout["rear"],x,y,reflect=True)
    mask=front_mask & rear_mask
    front,rear=build_maps(mask,x,y,layout["halfDepth"])
    vertices,indices=mesh_from_maps(mask,front,rear,x,y)
    if not indices:
        parser.error("aligned masks have no common meshable area")
    out=args.out_dir
    out.mkdir(parents=True,exist_ok=True)
    for name,bitmap in (("front-mask",front_mask),("rear-aligned-mask",rear_mask),("merged-mask",mask)):
        Image.fromarray((bitmap*255).astype("uint8")).save(out/(name+".png"))
    depth_scale=float(np.nanmax(np.abs(front)))
    for name,depth in (("front-depth",front),("rear-depth",rear)):
        value=np.where(mask,1+np.nan_to_num(np.abs(depth))/depth_scale*65534,0)
        Image.fromarray(value.astype("uint16")).save(out/(name+".png"))
    mesh={"vertices":vertices,"indices":indices,"units":"body heights","depthProvenance":"inferred scanline profiles",
          "window":layout["window"],"depthScale":depth_scale,"depthEncoding":"0 background, 1 to 65535 magnitude, front positive and rear negative"}
    (out/"mesh.json").write_text(json.dumps(mesh,separators=(",",":")),encoding="utf-8")
    source = """import * as T from 'three';
export function createScanlineModel(){
 const g=new T.BufferGeometry();
 g.setAttribute('position',new T.Float32BufferAttribute(POSITIONS,3));
 g.setIndex(INDICES);
 g.computeVertexNormals();
 const root=new T.Group();
 const mesh=new T.Mesh(g,new T.MeshStandardMaterial({color:0x8296b2,roughness:.82}));
 mesh.name='Inferred scanline surface';root.add(mesh); return root;
}
"""
    (out/"ScanlineModel.ts").write_text(source.replace("POSITIONS",json.dumps([n for v in vertices for n in v])).replace("INDICES",json.dumps(indices)),encoding="utf-8")
    print(f"{len(vertices)} vertices, {len(indices)//3} triangles")


if __name__=="__main__":
    main()
