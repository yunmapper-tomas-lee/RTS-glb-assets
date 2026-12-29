"""跨平台确定性：libm 的 sin/cos 末位差异不得改变 GLB 字节（CI 曾在 Ubuntu 上全红）。"""
import hashlib
import math
import unittest

import numpy as np

from proc.glb import build_glb
from proc.ra2_units import RA2_BUILDERS

NAMES = ("ra2_allies_nighthawk", "ra2_soviet_squid", "ra2_allies_gi")


def _hashes(names=NAMES):
    return {n: hashlib.sha256(build_glb(RA2_BUILDERS[n]())).hexdigest() for n in names}


class CrossPlatformBytes(unittest.TestCase):
    def test_one_ulp_libm_perturbation_is_ignored(self):
        base = _hashes()
        orig_sin, orig_cos = math.sin, math.cos
        try:
            math.sin = lambda x: np.nextafter(orig_sin(x), math.inf)
            math.cos = lambda x: np.nextafter(orig_cos(x), math.inf)
            perturbed = _hashes()
        finally:
            math.sin, math.cos = orig_sin, orig_cos
        self.assertEqual(base, perturbed)


if __name__ == "__main__":
    unittest.main()
