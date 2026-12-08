"""Validation for opt-in implicit signed-distance-field descriptors."""

from __future__ import annotations

import math
from typing import Any


VALID_SDF_PRIMITIVES = {"sphere", "capsule", "box", "cone", "ellipsoid"}
VALID_SDF_OPERATIONS = {"union", "smooth-union", "subtract", "intersect"}
MAX_SDF_PRIMITIVES = 64
MAX_SDF_OPERATIONS = 128
MAX_SDF_RESOLUTION = 128
MAX_SDF_STROKES = 256
_PRIMITIVE_FIELDS = {"id", "type", "center", "radius", "height", "size", "dimensions", "radii", "transform", "bevelRadius"}
_VECTOR_FIELDS = {"center", "size", "radii"}
_TRANSFORM_FIELDS = {"position", "translation", "rotation", "scale"}
_OPERATION_FIELDS = {"id", "output", "type", "left", "right", "radius"}
_STROKE_FIELDS = {"type", "position", "radius", "strength", "normal", "offset", "falloff", "symmetry", "smoothMode", "iterations", "scale", "rotation", "connectedOnly"}
_SDF_STROKE_TYPES = {
    "draw", "inflate", "deflate", "clay", "carve", "crease",
    "smooth", "auto-smooth", "flatten", "pinch", "grab", "scale", "rotate", "mask",
}
_MESH_STROKE_TYPES = {"smooth", "auto-smooth", "flatten", "pinch", "grab", "scale", "rotate", "mask"}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_finite(value: Any, label: str, errors: list[str]) -> None:
    if _is_number(value):
        if not math.isfinite(float(value)):
            errors.append(f"{label} must be finite")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _validate_finite(item, f"{label}[{index}]", errors)
    elif isinstance(value, dict):
        for key, item in value.items():
            _validate_finite(item, f"{label}.{key}", errors)


def _validate_vector(value: Any, label: str, errors: list[str], positive: bool = False) -> None:
    if not isinstance(value, list) or len(value) != 3:
        errors.append(f"{label} must be [number, number, number]")
        return
    for index, item in enumerate(value):
        if not _is_number(item):
            errors.append(f"{label}[{index}] must be numeric")
        elif positive and float(item) <= 0:
            errors.append(f"{label}[{index}] must be greater than 0")


def _validate_positive(value: Any, label: str, errors: list[str], allow_zero: bool = False) -> None:
    if not _is_number(value):
        errors.append(f"{label} must be numeric")
    elif float(value) < 0 or (not allow_zero and float(value) == 0):
        errors.append(f"{label} must be greater than {0 if allow_zero else 0}")


def _validate_primitive(primitive: Any, index: int, ids: set[str], errors: list[str]) -> None:
    label = f"geometryDescriptor.sdf.primitives[{index}]"
    if not isinstance(primitive, dict):
        errors.append(f"{label} must be an object")
        return
    primitive_id = primitive.get("id")
    if not isinstance(primitive_id, str) or not primitive_id.strip():
        errors.append(f"{label}.id is required")
    elif primitive_id in ids:
        errors.append(f"{label}.id duplicates {primitive_id!r}")
    else:
        ids.add(primitive_id)
    primitive_type = primitive.get("type")
    if primitive_type not in VALID_SDF_PRIMITIVES:
        errors.append(f"{label}.type must be one of: {', '.join(sorted(VALID_SDF_PRIMITIVES))}")
    for field in primitive:
        if field not in _PRIMITIVE_FIELDS:
            errors.append(f"{label}.{field} is not supported")
    for field in _VECTOR_FIELDS & set(primitive):
        _validate_vector(primitive[field], f"{label}.{field}", errors, positive=field in {"size", "radii"})
    transform = primitive.get("transform")
    if transform is not None:
        if not isinstance(transform, dict):
            errors.append(f"{label}.transform must be an object")
        else:
            for field in transform:
                if field not in _TRANSFORM_FIELDS:
                    errors.append(f"{label}.transform.{field} is not supported")
            for field in _TRANSFORM_FIELDS & set(transform):
                _validate_vector(
                    transform[field], f"{label}.transform.{field}", errors, positive=field == "scale"
                )
    if primitive_type in {"sphere", "capsule", "cone"}:
        _validate_positive(primitive.get("radius"), f"{label}.radius", errors)
    if primitive_type == "capsule":
        _validate_positive(primitive.get("height"), f"{label}.height", errors, allow_zero=True)
    if primitive_type == "cone":
        _validate_positive(primitive.get("height"), f"{label}.height", errors)
    if primitive_type == "box" and "size" not in primitive:
        _validate_vector(primitive.get("dimensions"), f"{label}.dimensions", errors, positive=True)
    if "bevelRadius" in primitive:
        bevel = primitive["bevelRadius"]
        size = primitive.get("size", primitive.get("dimensions"))
        if primitive_type != "box":
            errors.append(f"{label}.bevelRadius is only supported for box")
        elif not _is_number(bevel) or bevel <= 0:
            errors.append(f"{label}.bevelRadius must be positive")
        elif isinstance(size, list) and len(size) == 3 and all(_is_number(v) for v in size) and bevel >= min(size) / 2:
            errors.append(f"{label}.bevelRadius must be less than half the smallest box dimension")
    if primitive_type == "ellipsoid" and "radii" not in primitive:
        _validate_vector(primitive.get("radius"), f"{label}.radius", errors, positive=True)
    _validate_finite(primitive, label, errors)


def _validate_operation(operation: Any, index: int, known_ids: set[str], errors: list[str]) -> None:
    label = f"geometryDescriptor.sdf.operations[{index}]"
    if not isinstance(operation, dict):
        errors.append(f"{label} must be an object")
        return
    for field in operation:
        if field not in _OPERATION_FIELDS:
            errors.append(f"{label}.{field} is not supported")
    operation_type = operation.get("type")
    if not isinstance(operation_type, str) or operation_type not in VALID_SDF_OPERATIONS:
        errors.append(f"{label}.type must be one of: {', '.join(sorted(VALID_SDF_OPERATIONS))}")
    for side in ("left", "right"):
        value = operation.get(side)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{label}.{side} must reference a primitive or previous operation")
        elif value not in known_ids:
            errors.append(f"{label}.{side} references unknown SDF id {value!r}")
    if operation_type == "smooth-union":
        _validate_positive(operation.get("radius"), f"{label}.radius", errors)
    if "id" in operation and "output" in operation:
        errors.append(f"{label}.id and output cannot both be set")
    output = operation.get("id", operation.get("output", f"operation-{index}"))
    if not isinstance(output, str) or not output.strip():
        errors.append(f"{label}.id/output must be a non-empty string when present")
    elif output in known_ids:
        field = "id" if "id" in operation else "output"
        errors.append(f"{label}.{field} duplicates existing SDF id {output!r}")
    else:
        known_ids.add(output)
    _validate_finite(operation, label, errors)


def _validate_stroke(stroke: Any, index: int, errors: list[str]) -> None:
    label = f"geometryDescriptor.sdf.strokes[{index}]"
    if not isinstance(stroke, dict):
        errors.append(f"{label} must be an object")
        return
    for field in stroke:
        if field not in _STROKE_FIELDS:
            errors.append(f"{label}.{field} is not supported")
    stroke_type = stroke.get("type")
    if not isinstance(stroke_type, str) or stroke_type not in _SDF_STROKE_TYPES:
        errors.append(f"{label}.type must be one of: {', '.join(sorted(_SDF_STROKE_TYPES))}")
        return
    _validate_vector(stroke.get("position"), f"{label}.position", errors)
    _validate_positive(stroke.get("radius"), f"{label}.radius", errors)
    _validate_positive(stroke.get("strength"), f"{label}.strength", errors)
    if stroke_type in _MESH_STROKE_TYPES and _is_number(stroke.get("strength")):
        if float(stroke["strength"]) > 1.0:
            errors.append(f"{label}.strength must not exceed 1 for mesh brushes")
    elif _is_number(stroke.get("radius")) and _is_number(stroke.get("strength")):
        if float(stroke["strength"]) > float(stroke["radius"]) * 2.0:
            errors.append(f"{label}.strength must not exceed twice its radius")
    if "normal" in stroke:
        _validate_vector(stroke["normal"], f"{label}.normal", errors)
        normal = stroke["normal"]
        if isinstance(normal, list) and len(normal) == 3 and all(_is_number(v) for v in normal):
            if sum(float(v) ** 2 for v in normal) <= 1e-12:
                errors.append(f"{label}.normal must not be zero")
    if "offset" in stroke:
        _validate_vector(stroke["offset"], f"{label}.offset", errors)
        offset = stroke["offset"]
        if isinstance(offset, list) and len(offset) == 3 and all(_is_number(v) for v in offset):
            if sum(float(v) ** 2 for v in offset) <= 1e-12:
                errors.append(f"{label}.offset must not be zero")
    if stroke_type == "flatten" and "normal" not in stroke:
        errors.append(f"{label}.normal is required for flatten")
    elif "normal" in stroke and stroke_type != "flatten":
        errors.append(f"{label}.normal is supported only for flatten")
    if stroke_type == "grab" and "offset" not in stroke:
        errors.append(f"{label}.offset is required for grab")
    elif "offset" in stroke and stroke_type != "grab":
        errors.append(f"{label}.offset is supported only for grab")
    for field, brush in (("scale", "scale"), ("rotation", "rotate")):
        if stroke_type == brush:
            _validate_vector(stroke.get(field), f"{label}.{field}", errors, positive=field == "scale")
        elif field in stroke:
            errors.append(f"{label}.{field} is only supported for {brush}")
    if "connectedOnly" in stroke and (stroke_type not in ("scale", "rotate") or not isinstance(stroke["connectedOnly"], bool)):
        errors.append(f"{label}.connectedOnly must be a boolean on scale or rotate")
    if "smoothMode" in stroke or "iterations" in stroke:
        if stroke_type not in ("smooth", "auto-smooth"):
            errors.append(f"{label}.smoothMode and iterations are only supported for smooth and auto-smooth")
        if stroke.get("smoothMode", "laplacian") not in ("laplacian", "tangent"):
            errors.append(f"{label}.smoothMode must be laplacian or tangent")
        iterations = stroke.get("iterations", 1)
        if type(iterations) is not int or not 1 <= iterations <= 6:
            errors.append(f"{label}.iterations must be an integer from 1 to 6")
    if stroke.get("falloff", "smooth") not in {"smooth", "linear"}:
        errors.append(f"{label}.falloff must be smooth or linear")
    if stroke.get("symmetry", "none") not in {"none", "x", "y", "z"}:
        errors.append(f"{label}.symmetry must be none, x, y, or z")
    _validate_finite(stroke, label, errors)


def validate_sdf_descriptor(component_id: str, descriptor: Any, errors: list[str]) -> None:
    """Append schema errors for an opt-in component SDF descriptor."""
    label = f"component {component_id!r} geometryDescriptor.sdf"
    if not isinstance(descriptor, dict):
        errors.append(f"{label} must be an object")
        return
    primitives = descriptor.get("primitives")
    if not isinstance(primitives, list) or not primitives:
        errors.append(f"{label}.primitives must be a non-empty array")
        return
    if len(primitives) > MAX_SDF_PRIMITIVES:
        errors.append(f"{label}.primitives must not contain more than {MAX_SDF_PRIMITIVES} entries")
    ids: set[str] = set()
    for index, primitive in enumerate(primitives):
        _validate_primitive(primitive, index, ids, errors)
    operations = descriptor.get("operations", [])
    if not isinstance(operations, list):
        errors.append(f"{label}.operations must be an array")
    else:
        if len(operations) > MAX_SDF_OPERATIONS:
            errors.append(f"{label}.operations must not contain more than {MAX_SDF_OPERATIONS} entries")
        for index, operation in enumerate(operations):
            _validate_operation(operation, index, ids, errors)
    strokes = descriptor.get("strokes", [])
    if not isinstance(strokes, list):
        errors.append(f"{label}.strokes must be an array")
    else:
        if len(strokes) > MAX_SDF_STROKES:
            errors.append(f"{label}.strokes must not contain more than {MAX_SDF_STROKES} entries")
        for index, stroke in enumerate(strokes):
            _validate_stroke(stroke, index, errors)
    resolution = descriptor.get("resolution")
    if not isinstance(resolution, int) or isinstance(resolution, bool) or resolution < 4:
        errors.append(f"{label}.resolution must be an integer from 4 to {MAX_SDF_RESOLUTION}")
    elif resolution > MAX_SDF_RESOLUTION:
        errors.append(f"{label}.resolution must not exceed {MAX_SDF_RESOLUTION}")
    if "minFeatureSize" in descriptor:
        _validate_positive(descriptor["minFeatureSize"], f"{label}.minFeatureSize", errors)
        if "bounds" not in descriptor:
            errors.append(f"{label}.bounds is required when minFeatureSize is set")
    bounds = descriptor.get("bounds")
    if bounds is not None:
        if not isinstance(bounds, dict):
            errors.append(f"{label}.bounds must be an object")
        else:
            minimum = bounds.get("min")
            maximum = bounds.get("max")
            _validate_vector(minimum, f"{label}.bounds.min", errors)
            _validate_vector(maximum, f"{label}.bounds.max", errors)
            if isinstance(minimum, list) and isinstance(maximum, list) and len(minimum) == len(maximum) == 3:
                for index, (minimum_value, maximum_value) in enumerate(zip(minimum, maximum)):
                    if _is_number(minimum_value) and _is_number(maximum_value) and minimum_value >= maximum_value:
                        errors.append(f"{label}.bounds.min[{index}] must be less than bounds.max[{index}]")
    _validate_finite(descriptor, label, errors)
