#!/usr/bin/env python3
"""Compare explicit silhouette masks in a common orthographic frame."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stage1_intake"))
from extract_pbr_evidence import load_image, write_png_rgb


def mask_in_frame(path: Path, frame: list, window: list, size: int) -> bytearray:
    center, floor, height = frame
    if not all(math.isfinite(value) for value in frame) or height <= 0:
        raise ValueError("frame requires finite center and floor with positive height")
    width, rows, pixels, _ = load_image(path)
    # Input is an explicit white-on-black mask, separate from any beauty render.
    foreground = bytearray(min(pixel[:3]) >= 128 and pixel[3] >= 128 for pixel in pixels)
    if not any(foreground) or all(foreground):
        raise ValueError(f"mask must contain foreground and background: {path}")
    xmin, ymin, xmax, ymax = window
    columns = [math.floor(center + height * (xmin + (i + .5) / size * (xmax - xmin)))
               for i in range(size)]
    lines = [math.floor(floor - height * (ymax - (i + .5) / size * (ymax - ymin)))
             for i in range(size)]
    if min(columns) < 0 or max(columns) >= width or min(lines) < 0 or max(lines) >= rows:
        raise ValueError(f"comparison window extends outside {path}; pad the mask or narrow the window")
    samples = bytearray(foreground[y * width + x] for y in lines for x in columns)
    if not any(samples):
        raise ValueError(f"comparison window contains no foreground in {path}")
    return samples


def compare_view(view: dict, base: Path, output: Path, size: int) -> dict:
    window = view.get("window", [-.5, 0, .5, 1])
    xmin, ymin, xmax, ymax = window
    if not all(math.isfinite(value) for value in window) or xmin >= xmax or ymin >= ymax:
        raise ValueError("window must contain finite, increasing bounds")
    masks = [mask_in_frame(base / view[key]["mask"], view[key]["frame"], window, size)
             for key in ("reference", "render")]
    regions = {"whole": window, **view.get("regions", {})}
    for name, bounds in regions.items():
        x0, y0, x1, y1 = bounds
        if not (xmin <= x0 < x1 <= xmax and ymin <= y0 < y1 <= ymax):
            raise ValueError(f"{name}: region must be inside the comparison window")
    counts = {name: [0, 0, 0, 0] for name in regions}
    palette = [bytes((239, 239, 243)), bytes((232, 85, 82)),
               bytes((50, 143, 226)), bytes((70, 77, 88))]
    rgb = bytearray()
    for index, (reference, render) in enumerate(zip(*masks)):
        code = reference + 2 * render
        rgb.extend(palette[code])
        row, col = divmod(index, size)
        x = xmin + (col + .5) / size * (xmax - xmin)
        y = ymax - (row + .5) / size * (ymax - ymin)
        for name, (x0, y0, x1, y1) in regions.items():
            if x0 <= x < x1 and y0 <= y < y1:
                counts[name][code] += 1
    write_png_rgb(output, size, size, bytes(rgb))
    report = {}
    for name, (_, missing, excess, overlap) in counts.items():
        union = overlap + missing + excess
        report[name] = {
            "overlapPixels": overlap, "missingPixels": missing, "excessPixels": excess,
            "iou": round(overlap / union, 4) if union else None,
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--size", type=int, default=512)
    args = parser.parse_args()
    if not 64 <= args.size <= 1024:
        parser.error("--size must be between 64 and 1024")
    try:
        entries = json.loads(args.manifest.read_text(encoding="utf-8"))["views"]
        names = [entry["kind"] for entry in entries]
        if not names or len(set(names)) != len(names) or set(names) - {"front", "side", "back"}:
            raise ValueError("views must have distinct front, side, or back labels")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        report = {
            entry["kind"]: compare_view(
                entry, args.manifest.parent, args.out_dir / f"{entry['kind']}-silhouette.png", args.size,
            ) for entry in entries
        }
        payload = {"legend": {"red": "reference only", "blue": "render only", "dark": "overlap"},
                   "views": report}
        (args.out_dir / "silhouette-report.json").write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8",
        )
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
