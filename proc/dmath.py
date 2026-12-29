"""跨平台确定性的 sin/cos（不依赖 libm）。

Windows UCRT 与 glibc 的 sin/cos 可能差 1 ulp，会经矩阵/几何放大进 GLB，导致
同一单位在 Linux CI 与本地 Windows 上字节不同（CI 的 golden/产物对账会失败）。
这里用「规约到 [-π/4, π/4] + 泰勒多项式」实现纯 IEEE 四则运算版本：
精度足够（~1e-13），且在所有平台逐位一致；导出前仍会量化到 1e-6。
"""
import math

_HALF_PI = math.pi / 2


def _sin_poly(r):
    r2 = r * r
    return r * (1.0 + r2 * (-1.0 / 6.0 + r2 * (1.0 / 120.0 + r2 * (
        -1.0 / 5040.0 + r2 * (1.0 / 362880.0 + r2 * (
            -1.0 / 39916800.0 + r2 * (1.0 / 6227020800.0)))))))


def _cos_poly(r):
    r2 = r * r
    return 1.0 + r2 * (-1.0 / 2.0 + r2 * (1.0 / 24.0 + r2 * (
        -1.0 / 720.0 + r2 * (1.0 / 40320.0 + r2 * (
            -1.0 / 3628800.0 + r2 * (1.0 / 479001600.0))))))


def _reduce(x):
    """x → (r, quadrant)，r ∈ [-π/4, π/4]；只用四则运算，跨平台逐位一致。"""
    k = math.floor(x / _HALF_PI + 0.5)
    r = x - k * _HALF_PI
    return r, int(k) % 4


def sin(x):
    r, q = _reduce(x)
    if q == 0:
        return _sin_poly(r)
    if q == 1:
        return _cos_poly(r)
    if q == 2:
        return -_sin_poly(r)
    return -_cos_poly(r)


def cos(x):
    r, q = _reduce(x)
    if q == 0:
        return _cos_poly(r)
    if q == 1:
        return -_sin_poly(r)
    if q == 2:
        return -_cos_poly(r)
    return _sin_poly(r)
