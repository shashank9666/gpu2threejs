import os
import unittest
from unittest.mock import patch

from forge._shared import accel


class TestAccel(unittest.TestCase):
    def setUp(self) -> None:
        accel.get_device_info.cache_clear()

    def test_get_device_info_returns_expected_keys(self) -> None:
        info = accel.get_device_info()
        for key in ("os", "has_nvidia_gpu", "gpu_name", "vram_mb", "backend", "cuda_available"):
            self.assertIn(key, info)

    def test_force_cpu_returns_empty_args(self) -> None:
        self.assertEqual(accel.chromium_gpu_args(force_cpu=True), [])

    def test_env_disable_gpu_overrides_detection(self) -> None:
        with patch.dict(os.environ, {"IMG2THREEJS_NO_GPU": "1"}):
            self.assertFalse(accel.has_gpu())
            self.assertEqual(accel.chromium_gpu_args(), [])

    def test_chromium_gpu_args_when_gpu_present(self) -> None:
        with patch.object(accel, "has_gpu", return_value=True):
            args = accel.chromium_gpu_args()
            self.assertIn("--enable-webgl", args)
            self.assertIn("--ignore-gpu-blocklist", args)
            self.assertIn("--use-gl=angle", args)

    def test_delight_pixels_fast_parity(self) -> None:
        from forge.stage1_intake import delight_albedo

        width, height = 8, 8
        pixels = [((x * 31) % 256, (y * 29) % 256, ((x + y) * 17) % 256, 255) for y in range(height) for x in range(width)]
        fast = accel.delight_pixels_fast(width, height, pixels, strength=0.65, blur_radius=2)
        if fast is None:
            self.skipTest("neither torch nor numpy installed")
        fast_bytes, fast_stats = fast

        with patch.object(delight_albedo, "delight_pixels_fast", return_value=None):
            std_bytes, std_stats = delight_albedo.delight(width, height, pixels, strength=0.65, blur_radius=2)

        self.assertEqual(len(fast_bytes), len(std_bytes))
        self.assertAlmostEqual(fast_stats["targetLuma"], std_stats["targetLuma"], delta=0.01)
        self.assertAlmostEqual(fast_stats["meanCorrectionScale"], std_stats["meanCorrectionScale"], delta=0.01)


if __name__ == "__main__":
    unittest.main()
