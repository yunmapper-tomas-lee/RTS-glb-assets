"""测试共享工具：单位/GLB 缓存、GLB 拆包、几何不变量断言。"""
import struct
from functools import lru_cache

from proc.glb import build_glb
from proc.ra2_units import RA2_BUILDERS

RA2_NAMES = sorted(RA2_BUILDERS)


@lru_cache(maxsize=None)
def unit(name):
    """按名字构建并缓存 Unit（测试只读，复用可把整套测试压到秒级）。"""
    return RA2_BUILDERS[name]()


@lru_cache(maxsize=None)
def glb(name):
    """按名字构建并缓存 GLB bytes。"""
    return build_glb(unit(name))


def split_glb(data):
    """拆出 (json_root, bin_chunk)，测试里用来逐字节/逐字段检查。"""
    jlen = struct.unpack("<I", data[12:16])[0]
    off = 20 + jlen
    blen = struct.unpack("<I", data[off:off + 4])[0]
    import json
    return json.loads(data[20:20 + jlen]), data[off + 8:off + 8 + blen]
