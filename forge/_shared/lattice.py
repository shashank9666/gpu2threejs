"""Validate sparse trilinear deformation cages."""
import math


def validate_lattice(value, label, errors):
    def vector(item):
        return isinstance(item, list) and len(item) == 3 and all(
            type(n) in (int, float) and math.isfinite(n) for n in item
        )

    if not isinstance(value, dict) or set(value) != {"min", "max", "divisions", "controls"}:
        errors.append(f"{label} requires min, max, divisions, and controls")
        return
    low, high = value["min"], value["max"]
    if not vector(low) or not vector(high) or any(a >= b for a, b in zip(low, high)):
        errors.append(f"{label} requires finite min and max with positive extent on each axis")
    divisions = value["divisions"]
    if not isinstance(divisions, list) or len(divisions) != 3 or any(
        type(n) is not int or not 2 <= n <= 6 for n in divisions
    ):
        errors.append(f"{label}.divisions must contain three integers from 2 to 6")
        return
    controls = value["controls"]
    if not isinstance(controls, list) or not 1 <= len(controls) <= math.prod(divisions):
        errors.append(f"{label}.controls must contain one entry per moved point")
        return
    seen = set()
    for index, control in enumerate(controls):
        prefix = f"{label}.controls[{index}]"
        if not isinstance(control, dict) or set(control) != {"index", "offset"}:
            errors.append(f"{prefix} requires index and offset")
            continue
        position = control["index"]
        if not isinstance(position, list) or len(position) != 3 or any(
            type(n) is not int or not 0 <= n < count for n, count in zip(position, divisions)
        ):
            errors.append(f"{prefix}.index must be a valid cage coordinate")
        elif tuple(position) in seen:
            errors.append(f"{prefix}.index duplicates a cage coordinate")
        else:
            seen.add(tuple(position))
        if not vector(control["offset"]):
            errors.append(f"{prefix}.offset must contain three finite numbers")
