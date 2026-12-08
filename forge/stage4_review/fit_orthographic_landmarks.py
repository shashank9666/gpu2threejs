#!/usr/bin/env python3
"""Fit named landmarks from aligned orthographic views and draw review overlays."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stage1_intake"))
from extract_pbr_evidence import load_image, write_png_rgb

# World coordinates are in body heights. +X is image-right in front,
# +Z points toward the front. The side reference faces image-left.
HORIZONTAL = {"front": (0, 1), "side": (2, -1), "back": (0, -1)}


def fit_landmarks(views: list[dict]) -> dict:
    samples: dict[str, list[list[tuple[float, float]]]] = {}
    for view in views:
        axis, direction = HORIZONTAL[view["kind"]]
        for name, point in view["points"].items():
            u, v = point["pixel"]
            weight = point.get("confidence", 1)
            if not all(math.isfinite(value) for value in (u, v, weight)) or not 0 < weight <= 1:
                raise ValueError(f"{name}: expected finite coordinates and confidence in (0, 1]")
            x0, floor, height = view["frame"]
            axes = samples.setdefault(name, [[], [], []])
            axes[axis].append((direction * (u - x0) / height, weight))
            axes[1].append(((floor - v) / height, weight))
    return {
        name: [sum(value * weight for value, weight in axis) / sum(weight for _, weight in axis)
               if axis else None for axis in axes]
        for name, axes in samples.items()
    }


def project(view: dict, point: list) -> tuple[float, float]:
    axis, sign = HORIZONTAL[view["kind"]]
    center, floor, height = view["frame"]
    return center + sign * point[axis] * height, floor - point[1] * height


def overlay(view: dict, source: Path, target: Path, fitted: dict, model: dict) -> dict:
    width, height, pixels, _ = load_image(source)
    rgb = bytearray(channel for pixel in pixels for channel in pixel[:3])

    def mark(point: tuple, color: bytes, radius: int) -> None:
        x, y = map(round, point)
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if dx * dx + dy * dy <= radius * radius and 0 <= x + dx < width and 0 <= y + dy < height:
                    index = ((y + dy) * width + x + dx) * 3
                    rgb[index:index + 3] = color

    report = {}
    for name, point in view["points"].items():
        observed = point["pixel"]
        predicted = project(view, fitted[name])
        report[name] = {"fitErrorPixels": round(math.dist(observed, predicted), 3)}
        mark(observed, bytes((0, 255, 178)), 6)
        mark(predicted, bytes((34, 93, 255)), 3)
        if name in model:
            projected = project(view, model[name])
            report[name]["modelErrorPixels"] = round(math.dist(observed, projected), 3)
            mark(projected, bytes((255, 66, 77)), 4)
    write_png_rgb(target, width, height, bytes(rgb))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        views = data["views"]
        if not views or len({v["kind"] for v in views}) != len(views):
            raise ValueError("supply one or more distinct front, side, or back views")
        for view in views:
            center, floor, height = view["frame"]
            if not all(math.isfinite(v) for v in (center, floor, height)) or height <= 0:
                raise ValueError("each frame needs finite center, floor and positive body height")
        fitted = fit_landmarks(views)
        if not fitted:
            raise ValueError("provide at least one named landmark")
        model = data.get("modelLandmarks", {})
        for name, point in model.items():
            if len(point) != 3 or not all(math.isfinite(value) for value in point):
                raise ValueError(f"{name}: model landmark needs three finite coordinates")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        reports = {}
        for view in views:
            kind = view["kind"]
            target = args.out_dir / f"{kind}-landmarks.png"
            reports[kind] = overlay(view, args.input.parent / view["image"], target, fitted, model)
        (args.out_dir / "landmark-fit.json").write_text(json.dumps({
            "units": "body-heights", "fittedLandmarks": fitted, "views": reports,
            "legend": {"green": "observed", "blue": "fit", "red": "model"},
        }, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
