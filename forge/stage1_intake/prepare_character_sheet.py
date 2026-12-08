#!/usr/bin/env python3
"""Package AI-produced character-sheet layout, view crops, and silhouette evidence.

The AI sheet-analysis stage emits normalized layout JSON with crops and landmarks. This script
packages that analysis with the original sheet. Masks are conservative background-color flood
fills, not semantic segmentation or inferred depth.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import deque
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_pbr_evidence import build_foreground_mask, load_image, write_png_rgb  # noqa: E402


def crop_pixels(
    pixels: list[tuple[int, int, int, int]], image_width: int,
    x0: int, y0: int, width: int, height: int,
) -> list[tuple[int, int, int, int]]:
    return [pixels[(y0 + y) * image_width + x0 + x] for y in range(height) for x in range(width)]


def remove_tiny_components(mask: list[bool], width: int, height: int) -> list[bool]:
    """Drop disconnected palette swatches/text while preserving substantial subject parts."""
    seen = bytearray(width * height)
    components: list[list[int]] = []
    for start, foreground in enumerate(mask):
        if not foreground or seen[start]:
            continue
        seen[start] = 1
        queue: deque[int] = deque([start])
        component = []
        while queue:
            index = queue.popleft()
            component.append(index)
            x, y = index % width, index // width
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nx, ny = x + dx, y + dy
                    if nx < 0 or nx >= width or ny < 0 or ny >= height:
                        continue
                    adjacent = ny * width + nx
                    if mask[adjacent] and not seen[adjacent]:
                        seen[adjacent] = 1
                        queue.append(adjacent)
        components.append(component)
    if not components:
        return mask
    largest = max(map(len, components))
    cutoff = max(8, round(largest * 0.015))
    clean = [False] * len(mask)
    for component in components:
        if len(component) >= cutoff:
            for index in component:
                clean[index] = True
    return clean


def silhouette_mask(
    width: int, height: int, pixels: list[tuple[int, int, int, int]],
) -> tuple[list[bool], float, tuple[int, int, int]]:
    mask, diagnostics, _warnings = build_foreground_mask(width, height, pixels)
    mask = remove_tiny_components(mask, width, height)
    coverage = sum(mask) / max(1, width * height)
    background_hex = diagnostics.get("backgroundColor", "#000000").lstrip("#")
    background = tuple(int(background_hex[i:i + 2], 16) for i in (0, 2, 4))
    return mask, coverage, background


def rgb_payload(pixels: list[tuple[int, int, int, int]]) -> bytes:
    return bytes(channel for pixel in pixels for channel in pixel[:3])


def write_mask(path: Path, width: int, height: int, mask: list[bool]) -> None:
    rgb = bytearray()
    for value in mask:
        rgb.extend((255, 255, 255) if value else (0, 0, 0))
    write_png_rgb(path, width, height, bytes(rgb))


def write_landmark_overlay(
    path: Path, width: int, height: int, pixels: list[tuple[int, int, int, int]], landmarks: list[dict[str, Any]],
) -> None:
    rgb = bytearray(rgb_payload(pixels))
    color = (24, 226, 196)
    for point in landmarks:
        x, y = round(float(point["x"]) * (width - 1)), round(float(point["y"]) * (height - 1))
        for offset in range(-5, 6):
            for px, py in ((x + offset, y), (x, y + offset)):
                if 0 <= px < width and 0 <= py < height:
                    index = (py * width + px) * 3
                    rgb[index:index + 3] = bytes(color)
        for dy in range(-2, 3):
            for dx in range(-2, 3):
                px, py = x + dx, y + dy
                if 0 <= px < width and 0 <= py < height:
                    index = (py * width + px) * 3
                    rgb[index:index + 3] = bytes((255, 52, 170))
    write_png_rgb(path, width, height, bytes(rgb))


def resize_nearest(
    pixels: list[tuple[int, int, int, int]], width: int, height: int, target_height: int,
) -> tuple[int, list[tuple[int, int, int, int]]]:
    target_width = max(1, round(width * target_height / height))
    scaled = [
        pixels[min(height - 1, y * height // target_height) * width + min(width - 1, x * width // target_width)]
        for y in range(target_height) for x in range(target_width)
    ]
    return target_width, scaled


def make_aligned_board(
    out_path: Path, body_views: list[dict[str, Any]], bg: tuple[int, int, int], gap: int = 12,
) -> bool:
    if len(body_views) < 2:
        return False
    target_height = max(view["height"] for view in body_views)
    resized = [resize_nearest(view["pixels"], view["width"], view["height"], target_height) for view in body_views]
    widths = [item[0] for item in resized]
    board_width = sum(widths) + gap * (len(widths) + 1)
    board_height = target_height + gap * 2
    canvas = bytearray(bytes(bg) * (board_width * board_height))
    cursor_x = gap
    for view, (scaled_width, scaled_pixels) in zip(body_views, resized):
        for y in range(target_height):
            for x in range(scaled_width):
                p = scaled_pixels[y * scaled_width + x]
                target = ((y + gap) * board_width + cursor_x + x) * 3
                canvas[target : target + 3] = bytes(p[:3])
        cursor_x += scaled_width + gap
    write_png_rgb(out_path, board_width, board_height, bytes(canvas))
    return True


def mask_rows(mask: list[bool], width: int, height: int, resolution: int = 32) -> list[str]:
    return [
        "".join("1" if mask[min(height - 1, y * height // resolution) * width + min(width - 1, x * width // resolution)] else "0"
                for x in range(resolution))
        for y in range(resolution)
    ]


def anatomy_from_front(view: dict[str, Any]) -> dict[str, Any] | None:
    points = {point["id"]: point for point in view["landmarks"]}
    required = {"headTop", "chin", "shoulderLeft", "shoulderRight", "hipLeft", "hipRight", "ankleLeft", "ankleRight"}
    if not required.issubset(points):
        return None
    head_height = points["chin"]["y"] - points["headTop"]["y"]
    if head_height <= 0:
        return None
    mean = lambda a, b: (points[a]["y"] + points[b]["y"]) / 2
    proportions = {
        "headUnit": round(1.0 / head_height, 3),
        "torso": round((mean("hipLeft", "hipRight") - mean("shoulderLeft", "shoulderRight")) / head_height, 3),
        "legs": round((mean("ankleLeft", "ankleRight") - mean("hipLeft", "hipRight")) / head_height, 3),
        "shoulderWidth": round(abs(points["shoulderRight"]["x"] - points["shoulderLeft"]["x"]) / head_height, 3),
        "hipWidth": round(abs(points["hipRight"]["x"] - points["hipLeft"]["x"]) / head_height, 3),
    }
    face = {
        "hairline": points.get("hairline", {}).get("y", 0.0),
        "eyeLine": (points["leftEye"]["y"] + points["rightEye"]["y"]) / 2
        if "leftEye" in points and "rightEye" in points else 0.0,
        "eyeSpacing": abs(points["rightEye"]["x"] - points["leftEye"]["x"])
        if "leftEye" in points and "rightEye" in points else 0.0,
        "noseBase": points.get("noseBase", {}).get("y", 0.0),
        "mouthLine": points.get("mouthLine", {}).get("y", 0.0),
    }
    return {
        "applies": True,
        "styleHeads": round(1.0 / head_height, 2),
        "proportions": proportions,
        "pose": {"type": "reference-sheet-orthographic", "jointAngles": {}},
        "faceLandmarks": face,
        "features": [],
        "confidence": 0.55,
        "note": "Ratios are computed from manually placed front-view landmarks; review the points before using them to seed the character template.",
    }


def prepare(source: Path, layout_path: Path, out_dir: Path, force: bool) -> dict[str, Any]:
    layout = json.loads(layout_path.read_text(encoding="utf-8"))
    if layout.get("schemaVersion") != 1 or layout.get("coordinateSpace") != "normalized-image-and-view":
        raise ValueError("layout must have schemaVersion 1 and coordinateSpace 'normalized-image-and-view'")
    image_width, image_height, source_pixels, _warnings = load_image(source)
    dimensions = layout.get("source", {})
    if (dimensions.get("width"), dimensions.get("height")) != (image_width, image_height):
        raise ValueError("layout dimensions do not match the source sheet; reload the same image in the workspace")
    views = layout.get("views")
    if not isinstance(views, list) or not views:
        raise ValueError("layout must contain at least one marked view")
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "character-sheet.json"
    if manifest_path.exists() and not force:
        raise FileExistsError(f"{manifest_path} already exists; pass --force to replace outputs")

    manifest_views: list[dict[str, Any]] = []
    body_views: list[dict[str, Any]] = []
    hull_views: dict[str, dict[str, Any]] = {}
    front_for_anatomy: dict[str, Any] | None = None
    used_ids: set[str] = set()
    used_slugs: set[str] = set()
    warnings: list[str] = []
    for view in views:
        view_id = str(view.get("id", "")).strip()
        kind = str(view.get("kind", "other"))
        rect = view.get("rect")
        if not view_id or not isinstance(rect, list) or len(rect) != 4:
            raise ValueError("each view needs an id and normalized [x,y,width,height] rect")
        if view_id in used_ids:
            raise ValueError(f"duplicate view id: {view_id}")
        used_ids.add(view_id)
        rx, ry, rw, rh = (float(v) for v in rect)
        if rw <= 0 or rh <= 0 or min(rx, ry) < 0 or rx + rw > 1.00001 or ry + rh > 1.00001:
            raise ValueError(f"view {view_id!r} rectangle is outside the source image")
        x0, y0 = round(rx * image_width), round(ry * image_height)
        x1, y1 = round((rx + rw) * image_width), round((ry + rh) * image_height)
        width, height = max(1, x1 - x0), max(1, y1 - y0)
        crop = crop_pixels(source_pixels, image_width, x0, y0, width, height)
        mask, coverage, bg = silhouette_mask(width, height, crop)
        view_warnings = []
        if coverage < 0.025:
            view_warnings.append("very little foreground detected; redraw the crop or refine the mask")
        elif coverage > 0.85:
            view_warnings.append("most crop pixels were classified as foreground; inspect the crop/background")
        warnings.extend(f"{view_id}: {warning}" for warning in view_warnings)
        slug = "".join(c.lower() if c.isalnum() else "-" for c in view_id).strip("-") or "view"
        if slug in used_slugs:
            raise ValueError(f"view ids collide after filename normalization: {view_id}")
        used_slugs.add(slug)
        crop_name, mask_name = f"{slug}.png", f"{slug}-silhouette.png"
        write_png_rgb(out_dir / crop_name, width, height, rgb_payload(crop))
        write_mask(out_dir / mask_name, width, height, mask)
        landmarks = []
        for point in view.get("landmarks", []):
            px, py = float(point["x"]), float(point["y"])
            if not 0 <= px <= 1 or not 0 <= py <= 1:
                raise ValueError(f"landmark coordinates for {view_id!r} must be normalized to its view")
            landmarks.append({
                "id": str(point["id"]), "x": round(px, 6), "y": round(py, 6),
                "imageX": round(rx + px * rw, 6), "imageY": round(ry + py * rh, 6),
            })
        overlay_name = f"{slug}-landmarks.png"
        if landmarks:
            write_landmark_overlay(out_dir / overlay_name, width, height, crop, landmarks)
        item = {
            "id": view_id, "kind": kind,
            "sourceRectPixels": [x0, y0, width, height],
            "width": width, "height": height,
            "crop": crop_name, "silhouetteMask": mask_name,
            "landmarkOverlay": overlay_name if landmarks else None,
            "silhouetteForegroundCoverage": round(coverage, 5),
            "estimatedBackgroundRgb": list(bg),
            "landmarks": landmarks,
            "warnings": view_warnings,
            "confidence": "manual-view-box / heuristic-silhouette",
        }
        manifest_views.append(item)
        if kind == "front" and front_for_anatomy is None:
            front_for_anatomy = item
        if kind in {"front", "side", "back"}:
            body_views.append({"width": width, "height": height, "pixels": crop})
        if kind in {"front", "side"} and kind not in hull_views and not view_warnings:
            hull_views[kind] = {"width": width, "height": height, "mask": mask}

    board_written = make_aligned_board(out_dir / "aligned-body-views.png", body_views, (238, 216, 223))
    hull_path = None
    if {"front", "side"}.issubset(hull_views):
        front, side = hull_views["front"], hull_views["side"]
        visual_hull = {
            "projection": "orthographic", "boundsSpace": "component-local",
            "bounds": {
                "min": [-0.5 * front["width"] / front["height"], -0.5, -0.5 * side["width"] / side["height"]],
                "max": [0.5 * front["width"] / front["height"], 0.5, 0.5 * side["width"] / side["height"]],
            },
            "resolution": 32, "triangleBudget": 400000,
            "views": [
                {"axis": "front", "confidence": 0.55, "mask": mask_rows(front["mask"], front["width"], front["height"])},
                {"axis": "side", "confidence": 0.55, "mask": mask_rows(side["mask"], side["width"], side["height"])},
            ],
            "hiddenRegions": [
                "Two silhouettes constrain the outer envelope only; internal anatomy, clothing layers, and concavities remain unknown.",
                "For best alignment, front and side crop boxes must frame the same head-top-to-sole vertical span.",
            ],
        }
        hull_path = "character-visual-hull.json"
        (out_dir / hull_path).write_text(json.dumps(visual_hull, indent=2) + "\n", encoding="utf-8")
    result = {
        "schemaVersion": 1,
        "source": {
            "fileName": source.name, "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "width": image_width, "height": image_height,
        },
        "views": manifest_views,
        "warnings": warnings,
        "anatomySeed": anatomy_from_front(front_for_anatomy) if front_for_anatomy else None,
        "alignedBodyBoard": "aligned-body-views.png" if board_written else None,
        "visualHullDescriptor": hull_path,
        "mapPolicy": {
            "baseColor": "reference crop; treat line-art lighting as painted color unless de-lit evidence supports otherwise",
            "silhouette": "adaptive foreground estimate plus small-component filtering; review masks before geometry fitting",
            "depth": "not inferred from a single illustration; use aligned multi-view silhouettes as shape constraints",
            "height": "not inferred from flat color; reserve for observed relief or authored sculpt detail",
            "roughness": "not inferred from brightness; author from material-region evidence and bounded priors",
            "normal": "derive from fitted geometry or authored relief, not the color image",
            "ambientOcclusion": "render from fitted geometry",
            "shadow": "render from scene lighting; do not bake character-sheet shadows into albedo",
        },
    }
    manifest_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if result["anatomySeed"]:
        (out_dir / "character-anatomy.json").write_text(
            json.dumps(result["anatomySeed"], indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="original character sheet image")
    parser.add_argument("layout", type=Path, help="normalized layout JSON from AI sheet analysis")
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--assessment", type=Path, help="optional pre-spec assessment to seed with measured anatomy ratios")
    parser.add_argument("--assessment-out", type=Path, help="patched assessment path (default: <out-dir>/character-sheet-assessment.json)")
    parser.add_argument("--force", action="store_true", help="allow replacing existing outputs")
    args = parser.parse_args(argv)
    try:
        result = prepare(args.image.expanduser().resolve(), args.layout.expanduser().resolve(),
                         args.out_dir.expanduser().resolve(), args.force)
        if args.assessment:
            assessment = json.loads(args.assessment.expanduser().resolve().read_text(encoding="utf-8"))
            pre_spec = assessment.get("preSpecAssessment")
            if not isinstance(pre_spec, dict) or result.get("anatomySeed") is None:
                raise ValueError("assessment needs preSpecAssessment and the layout needs front-view anatomy landmarks")
            assessment_out = (args.assessment_out or args.out_dir / "character-sheet-assessment.json").expanduser().resolve()
            if assessment_out.exists() and not args.force:
                raise FileExistsError(f"{assessment_out} already exists; pass --force to replace outputs")
            pre_spec["anatomy"] = result["anatomySeed"]
            assessment_out.parent.mkdir(parents=True, exist_ok=True)
            assessment_out.write_text(json.dumps(assessment, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        else:
            assessment_out = None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps({"manifest": str(args.out_dir.resolve() / "character-sheet.json"),
                      "views": len(result["views"]),
                      "alignedBodyBoard": result["alignedBodyBoard"],
                      "visualHullDescriptor": result["visualHullDescriptor"],
                      "anatomySeed": str(args.out_dir.resolve() / "character-anatomy.json") if result["anatomySeed"] else None,
                      "assessment": str(assessment_out) if assessment_out else None}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
