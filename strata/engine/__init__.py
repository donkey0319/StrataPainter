"""Engine: project state + all GPU subsystems. Has no UI dependency, so it runs headless.

A project is one mesh split into texture sets (one per material). Each texture set has its own
resolution, mesh-map bakes, layer stack and compositor. `engine.layers`, `engine.comp`,
`engine.bakes`, `engine.res` and `engine.selected` refer to the active texture set.
"""
from __future__ import annotations

from .core import Engine
from .common import TextureSet

__all__ = ['Engine', 'TextureSet']
