#!/usr/bin/env python3
"""Fit a component's lattice to named landmarks in registered orthographic views."""

from __future__ import annotations

import argparse
import json
import math
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_shared"))
from lattice import validate_lattice
from fit_orthographic_landmarks import HORIZONTAL


def cage_weights(point, cage):
    weights = []
    for control in cage["controls"]:
        weight = 1.0
        for axis, index in enumerate(control["index"]):
            lo, hi = cage["min"][axis], cage["max"][axis]
            t = min(1.0, max(0.0, (point[axis] - lo) / (hi - lo)))
            weight *= max(0.0, 1.0 - abs(t * (cage["divisions"][axis] - 1) - index))
        weights.append(weight)
    return weights


def finite_vector(value, length):
    return isinstance(value, list) and len(value) == length and all(
        type(n) in (int, float) and math.isfinite(n) for n in value
    )


def build_rows(evidence, cage):
    rows = []
    points = evidence["modelLandmarks"]
    if not isinstance(points, dict) or not all(finite_vector(p, 3) for p in points.values()):
        raise ValueError("modelLandmarks must contain finite component-local XYZ vectors")
    weights = {name: cage_weights(point, cage) for name, point in points.items()}
    seen = set()
    for view in evidence["views"]:
        kind, frame = view["kind"], view["frame"]
        if kind not in HORIZONTAL or kind in seen or not finite_vector(frame, 3) or frame[2] <= 0:
            raise ValueError("use distinct front, side or back views with valid frames")
        seen.add(kind)
        cx, cy, scale = frame
        axis, sign = HORIZONTAL[kind]
        for name, observation in view["points"].items():
            pixel = observation["pixel"]
            confidence = observation.get("confidence", 1)
            if name not in points or not finite_vector(pixel, 2) or not finite_vector([confidence], 1) or not 0 < confidence <= 1:
                raise ValueError(f"{kind}/{name}: invalid observation or missing model point")
            for dim, origin, slope, target in ((axis, cx, sign*scale, pixel[0]), (1, cy, -scale, pixel[1])):
                terms = [slope * value for value in weights[name]]
                rows.append((kind, name, dim, terms, origin + slope * points[name][dim] - target, confidence))
    if not rows:
        raise ValueError("at least one landmark observation is required")
    return rows


def residuals(rows, offsets):
    return [base + sum(w * offset[axis] for w, offset in zip(terms, offsets))
            for _, _, axis, terms, base, _ in rows]


def metrics(rows, residual):
    totals = {}
    landmarks = {}
    for (view, name, _, _, _, weight), error in zip(rows, residual):
        result = totals.setdefault(view, [0.0, 0.0])
        result[0] += weight * error**2
        result[1] += weight / 2
        landmarks[(view, name)] = landmarks.get((view, name), 0.0) + error**2
    return (math.sqrt(sum(v[0] for v in totals.values()) / sum(v[1] for v in totals.values())),
            {view: math.sqrt(total / count) for view, (total, count) in totals.items()},
            {f"{view}/{name}": math.sqrt(error) for (view, name), error in landmarks.items()})


def fit(cage, rows, max_move, penalty, view_tolerance):
    initial = [c["offset"][:] for c in cage["controls"]]
    offsets = deepcopy(initial)
    errors = residuals(rows, offsets)
    before, before_views, before_points = metrics(rows, errors)
    for axis in range(3):
        axis_rows = [(index, terms, weight) for index, (_, _, dim, terms, _, weight) in enumerate(rows) if dim == axis]
        for _ in range(48):
            largest = 0.0
            for control, offset in enumerate(offsets):
                denominator = penalty
                numerator = penalty * (offset[axis] - initial[control][axis])
                for row, terms, weight in axis_rows:
                    coefficient = terms[control]
                    denominator += weight * coefficient**2
                    numerator += weight * coefficient * errors[row]
                old = offset[axis]
                origin = initial[control][axis]
                offset[axis] = min(origin + max_move, max(origin - max_move, old - numerator / denominator))
                change = offset[axis] - old
                largest = max(largest, abs(change))
                for row, terms, _ in axis_rows:
                    errors[row] += terms[control] * change
            if largest < 1e-8:
                break

    for step in (1.0, .5, .25, .125, .0625):
        candidate = [[lo + step * (hi - lo) for lo, hi in zip(a, b)] for a, b in zip(initial, offsets)]
        after, views, points = metrics(rows, residuals(rows, candidate))
        if (before - after > 1e-5 and all(views[v] <= e + view_tolerance for v, e in before_views.items())
                and all(points[k] <= e + view_tolerance for k, e in before_points.items())):
            for control, offset in zip(cage["controls"], candidate):
                control["offset"] = offset
            return {"accepted": True, "step": step, "beforePixels": before, "afterPixels": after,
                    "beforeByView": before_views, "afterByView": views, "beforeByLandmark": before_points,
                    "afterByLandmark": points}
    return {"accepted": False, "beforePixels": before, "beforeByView": before_views,
            "beforeByLandmark": before_points, "reason": "No candidate improved the fit within the view and landmark tolerances."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--max-move", type=float, required=True)
    parser.add_argument("--penalty", type=float, default=1.0)
    parser.add_argument("--tolerance-px", type=float, default=.25)
    args = parser.parse_args()
    try:
        targets = [p.resolve() for p in (args.spec, args.evidence, args.out, args.report)]
        if len(set(targets)) != 4:
            raise ValueError("inputs, revised spec and report must use distinct files")
        if args.out.exists() or args.report.exists():
            raise ValueError("choose new paths for the revised spec and report")
        options = [args.max_move, args.penalty, args.tolerance_px]
        if not finite_vector(options, 3) or min(options[:2]) <= 0 or options[2] < 0:
            raise ValueError("max move and penalty must be positive and tolerance must be nonnegative")
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        evidence = json.loads(args.evidence.read_text(encoding="utf-8"))
        parts = [c for c in spec["componentTree"] if c["id"] == evidence["componentId"]]
        if len(parts) != 1:
            raise ValueError("componentId must identify exactly one component")
        cage = parts[0]["geometryDescriptor"]["lattice"]
        errors = []
        validate_lattice(cage, "lattice", errors)
        if errors:
            raise ValueError("; ".join(errors))
        rows = build_rows(evidence, cage)
        report = fit(cage, rows, *options)
        report["componentId"] = evidence["componentId"]
        report["candidateOnly"] = True
        args.report.parent.mkdir(parents=True, exist_ok=True)
        if report["accepted"]:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8") as stream:
                json.dump(spec, stream, indent=2, ensure_ascii=False, allow_nan=False)
                stream.write("\n")
        with args.report.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        parser.error(str(error))
    return 0 if report["accepted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
