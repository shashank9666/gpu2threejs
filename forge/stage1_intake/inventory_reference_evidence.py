#!/usr/bin/env python3
"""Inventory supplied reference images and mark optional evidence that is not available yet.

This records files and provenance; it does not infer what a map means or score its quality.
Run before assessment/modeling so missing channels are explicit without blocking the image-only path.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_image import probe  # noqa: E402


OPTIONAL_INPUTS = (
    "view-front", "view-side", "view-back", "view-left", "view-right", "view-top", "view-bottom",
    "silhouette", "part-mask", "landmarks", "depth", "normal", "albedo", "roughness",
    "metallic", "height", "ambient-occlusion", "shadow", "confidence", "position",
    "emissive", "opacity",
)
MODEL_OUTPUTS = ("curvature", "ambient-occlusion", "shadow")
SOURCES = {"user-supplied", "ai-estimate", "derived-from-reference", "derived-from-geometry", "other"}


def parse_asset(value: str, allowed_sources: set[str]) -> tuple[str, Path, str]:
    """Parse CHANNEL=PATH or CHANNEL=SOURCE=PATH (split only twice for Windows paths)."""
    parts = value.split("=", 2)
    if len(parts) == 2:
        channel, raw_path = parts
        source = "user-supplied"
    elif len(parts) == 3:
        channel, source, raw_path = parts
    else:
        raise ValueError("asset must be CHANNEL=PATH or CHANNEL=SOURCE=PATH")
    if channel not in OPTIONAL_INPUTS:
        raise ValueError(f"unsupported input channel {channel!r}; choose from: {', '.join(OPTIONAL_INPUTS)}")
    if source not in allowed_sources:
        raise ValueError(f"unsupported source {source!r}; choose from: {', '.join(sorted(allowed_sources))}")
    path = Path(raw_path).expanduser().resolve()
    if not path.is_file():
        raise ValueError(f"asset file does not exist: {path}")
    return channel, path, source


def describe_asset(channel: str, path: Path, source: str) -> dict[str, Any]:
    facts = probe(path)
    payload: dict[str, Any] = {
        "channel": channel,
        "path": str(path),
        "source": source,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "bytes": facts["bytes"],
        "fileType": facts["type"],
        "width": facts["width"],
        "height": facts["height"],
        "status": "available",
    }
    if facts["warnings"]:
        payload["technicalWarnings"] = facts["warnings"]
    return payload


def build_inventory(reference: Path, asset_args: list[str]) -> dict[str, Any]:
    if not reference.is_file():
        raise ValueError(f"reference image does not exist: {reference}")
    user_assets: list[dict[str, Any]] = []
    derived_assets: list[dict[str, Any]] = []
    for raw in asset_args:
        channel, path, source = parse_asset(raw, SOURCES)
        item = describe_asset(channel, path, source)
        (user_assets if source == "user-supplied" else derived_assets).append(item)

    channel_inventory = []
    for channel in OPTIONAL_INPUTS:
        records = [item for item in user_assets + derived_assets if item["channel"] == channel]
        channel_inventory.append({
            "channel": channel,
            "status": "available" if records else "not-provided",
            "required": False,
            "assets": records,
        })
    reference_record = describe_asset("reference-rgb", reference, "user-supplied")
    outputs = [{
        "channel": channel,
        "status": "generated-after-geometry",
        "requiredBeforeModeling": False,
    } for channel in MODEL_OUTPUTS]
    return {
        "schemaVersion": 1,
        "stage": "pre-model-input-inventory",
        "modelingMayProceed": True,
        "reference": reference_record,
        "optionalInputs": channel_inventory,
        "modelOutputs": outputs,
        "summary": {
            "referenceAvailable": True,
            "availableOptionalChannels": [row["channel"] for row in channel_inventory if row["status"] == "available"],
            "notProvidedOptionalChannels": [row["channel"] for row in channel_inventory if row["status"] == "not-provided"],
            "rule": "Not-provided optional evidence remains unknown; it does not block modeling from reference-rgb.",
        },
        "notes": [
            "File inventory and metadata do not verify semantic correctness, alignment, map convention, or confidence.",
            "The AI must visually inspect each available asset and add view, projection, colorSpace, convention, and confidence when known.",
            "Do not use reference shadow/AO baked into albedo as geometry or as model-generated output.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="required RGB reference image")
    parser.add_argument("--asset", action="append", default=[], metavar="CHANNEL[=SOURCE]=PATH",
                        help="optional image/map; repeat as needed. Source defaults to user-supplied")
    parser.add_argument("--out", type=Path, required=True, help="write the inventory JSON here")
    args = parser.parse_args(argv)
    try:
        result = build_inventory(args.reference.expanduser().resolve(), args.asset)
        target = args.out.expanduser().resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "inventory": str(target),
        "availableOptionalChannels": result["summary"]["availableOptionalChannels"],
        "notProvidedCount": len(result["summary"]["notProvidedOptionalChannels"]),
        "modelingMayProceed": result["modelingMayProceed"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
