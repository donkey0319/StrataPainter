"""GLSL sources. Everything targets GL 3.3 core.

Layout of the shared data (all UV space, one texel per surface point):

  accumulated stack   A0 = base colour (sRGB) rgb          A1 = roughness, metallic, height, opacity
                      A2 = emissive (sRGB) rgb             A3 = tangent-space normal, encoded 0-1
  layer content       T0 = colour rgb, coverage            T1 = roughness, metallic, height, opacity
                      T2 = emissive rgb, coverage          T3 = normal rgb (encoded), coverage
                      T4 = coverage of roughness, metallic, height, opacity
  paint layer data    C/N/E: rgb premultiplied by coverage, a = coverage
                      R/M/H/O: r = value * coverage, g = coverage
"""
from .lib import *  # noqa: F401,F403
from .passes import *  # noqa: F401,F403
from .bake import *  # noqa: F401,F403
from .content import *  # noqa: F401,F403
from .masks import *  # noqa: F401,F403
from .blend import *  # noqa: F401,F403
from .brush import *  # noqa: F401,F403
from .viewport import *  # noqa: F401,F403
