"""Hardware GPU and vectorized-compute detection with pure-stdlib fallback.

This module keeps img2threejs zero-dependency by default: if ``torch`` (CUDA),
``cupy``, or ``numpy`` are not installed, every helper falls back cleanly to
Python's standard library. It also detects system GPUs (e.g. via ``nvidia-smi``
or OS display adapters) so browser/WebGL runners like Playwright can enable
hardware acceleration when available.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from functools import lru_cache
from typing import Any


def _run_quiet(cmd: list[str], timeout: float = 2.0) -> str | None:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return None


@lru_cache(maxsize=1)
def get_device_info() -> dict[str, Any]:
    """Return detected GPU hardware and optional Python compute backends."""
    info: dict[str, Any] = {
        "os": platform.system().lower(),
        "has_nvidia_gpu": False,
        "gpu_name": None,
        "vram_mb": None,
        "backend": "stdlib",
        "cuda_available": False,
    }

    if shutil.which("nvidia-smi"):
        out = _run_quiet(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ]
        )
        if out:
            first_line = out.splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if parts:
                info["has_nvidia_gpu"] = True
                info["gpu_name"] = parts[0]
                if len(parts) > 1 and parts[1].isdigit():
                    info["vram_mb"] = int(parts[1])

    # Check optional Python compute backends in order of preference
    try:
        import torch  # type: ignore[import-not-found]

        if torch.cuda.is_available():
            info["backend"] = "torch-cuda"
            info["cuda_available"] = True
            if not info["gpu_name"]:
                info["gpu_name"] = torch.cuda.get_device_name(0)
            return info
    except ImportError:
        pass

    try:
        import cupy  # type: ignore[import-not-found]

        if cupy.cuda.is_available():
            info["backend"] = "cupy"
            info["cuda_available"] = True
            return info
    except ImportError:
        pass

    try:
        import numpy  # type: ignore[import-not-found]  # noqa: F401

        info["backend"] = "numpy"
    except ImportError:
        pass

    return info


def has_gpu() -> bool:
    """Return True if a hardware GPU or CUDA backend is detected."""
    if os.environ.get("IMG2THREEJS_NO_GPU", "").strip() in {"1", "true", "yes"}:
        return False
    info = get_device_info()
    return bool(info["has_nvidia_gpu"] or info["cuda_available"])


def chromium_gpu_args(force_cpu: bool = False) -> list[str]:
    """Return Chromium launch flags for hardware-accelerated WebGL.

    Returns an empty list when ``force_cpu`` is True or no GPU is detected.
    """
    if force_cpu or not has_gpu():
        return []

    system = platform.system().lower()
    args = [
        "--enable-webgl",
        "--ignore-gpu-blocklist",
        "--use-gl=angle",
    ]
    if system == "windows":
        args.append("--use-angle=d3d11")
    elif system == "linux":
        args.append("--use-angle=vulkan")
        args.append("--enable-features=Vulkan")
    elif system == "darwin":
        args.append("--use-angle=metal")
    return args


def delight_pixels_fast(
    width: int,
    height: int,
    pixels: list[tuple[int, int, int, int]],
    strength: float,
    blur_radius: int,
) -> tuple[bytes, dict[str, Any]] | None:
    """GPU/vectorized implementation of albedo delighting.

    Returns ``(rgba_bytes, stats)`` using ``torch`` (CUDA if available) or
    ``numpy``, or ``None`` if neither library is installed.
    """
    if not pixels or width <= 0 or height <= 0:
        return None

    strength_c = max(0.0, min(1.0, float(strength)))

    try:
        import torch  # type: ignore[import-not-found]

        if has_gpu() and torch.cuda.is_available():
            device = "cuda"
            arr = torch.tensor(pixels, dtype=torch.float32, device=device).view(height, width, 4)
            rgb = arr[..., :3]
            alpha = arr[..., 3:4]

            lumas = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]) / 255.0
            flat_lumas = lumas.reshape(-1)
            target = float(torch.quantile(flat_lumas, 0.5).item())

            if blur_radius > 0:
                k = 2 * blur_radius + 1
                x = lumas.unsqueeze(0).unsqueeze(0)
                num = torch.nn.functional.avg_pool2d(
                    x, kernel_size=k, stride=1, padding=blur_radius, count_include_pad=False
                )
                low_freq = num.squeeze(0).squeeze(0)
            else:
                low_freq = lumas

            shade = torch.clamp(low_freq, 0.05, 1.0)
            raw_scale = target / shade
            scale = torch.clamp(1.0 + (raw_scale - 1.0) * strength_c, 0.35, 2.6)

            out_rgb = torch.round(torch.clamp(rgb * scale.unsqueeze(-1), 0.0, 255.0))
            out_rgba = torch.cat([out_rgb, alpha], dim=-1).to(torch.uint8).cpu().numpy().tobytes()

            q95 = float(torch.quantile(flat_lumas, 0.95).item())
            q05 = float(torch.quantile(flat_lumas, 0.05).item())
            stats = {
                "targetLuma": round(target, 4),
                "blurRadius": blur_radius,
                "lumaRangeBefore": round(q95 - q05, 4),
                "meanCorrectionScale": round(float(scale.mean().item()), 4),
                "maxCorrectionScale": round(float(scale.max().item()), 4),
                "minCorrectionScale": round(float(scale.min().item()), 4),
                "accelBackend": "torch-cuda",
            }
            return out_rgba, stats
    except ImportError:
        pass

    try:
        import numpy as np  # type: ignore[import-not-found]

        arr = np.asarray(pixels, dtype=np.float32).reshape(height, width, 4)
        rgb = arr[..., :3]
        alpha = arr[..., 3:4]

        lumas = (0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]) / 255.0
        target = float(np.percentile(lumas, 50.0))

        if blur_radius > 0:
            # Fast 2D box blur via 1D cumsum passes
            r = blur_radius
            # Horizontal
            pad_h = np.pad(lumas, ((0, 0), (r, r)), mode="constant", constant_values=0.0)
            cnt_h = np.pad(np.ones_like(lumas), ((0, 0), (r, r)), mode="constant", constant_values=0.0)
            cs_h = np.cumsum(np.pad(pad_h, ((0, 0), (1, 0))), axis=1)
            cc_h = np.cumsum(np.pad(cnt_h, ((0, 0), (1, 0))), axis=1)
            w_span = 2 * r + 1
            horiz = (cs_h[:, w_span:] - cs_h[:, :-w_span]) / np.maximum(1.0, cc_h[:, w_span:] - cc_h[:, :-w_span])

            # Vertical
            pad_v = np.pad(horiz, ((r, r), (0, 0)), mode="constant", constant_values=0.0)
            cnt_v = np.pad(np.ones_like(horiz), ((r, r), (0, 0)), mode="constant", constant_values=0.0)
            cs_v = np.cumsum(np.pad(pad_v, ((1, 0), (0, 0))), axis=0)
            cc_v = np.cumsum(np.pad(cnt_v, ((1, 0), (0, 0))), axis=0)
            low_freq = (cs_v[w_span:, :] - cs_v[:-w_span, :]) / np.maximum(1.0, cc_v[w_span:, :] - cc_v[:-w_span, :])
        else:
            low_freq = lumas

        shade = np.clip(low_freq, 0.05, 1.0)
        raw_scale = target / shade
        scale = np.clip(1.0 + (raw_scale - 1.0) * strength_c, 0.35, 2.6)

        out_rgb = np.rint(np.clip(rgb * scale[..., None], 0.0, 255.0))
        out_rgba = np.concatenate([out_rgb, alpha], axis=-1).astype(np.uint8).tobytes()

        q95 = float(np.percentile(lumas, 95.0))
        q05 = float(np.percentile(lumas, 5.0))
        stats = {
            "targetLuma": round(target, 4),
            "blurRadius": blur_radius,
            "lumaRangeBefore": round(q95 - q05, 4),
            "meanCorrectionScale": round(float(scale.mean()), 4),
            "maxCorrectionScale": round(float(scale.max()), 4),
            "minCorrectionScale": round(float(scale.min()), 4),
            "accelBackend": "numpy",
        }
        return out_rgba, stats
    except ImportError:
        return None

