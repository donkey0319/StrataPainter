"""Desktop front end: GLFW window, Dear ImGui panels, viewport input.

The layout mirrors Substance 3D Painter's default workspace so Painter users can work without
re-learning where things are:

    +------------------------------------------------------------------------------+
    | File  Edit  Layer  Viewport  Window  Help                 [Search  Ctrl+K]   |  main menu
    | Paint | Size  Flow  Hardness  Spacing | Target: Layer/Mask | ...    Export   |  tool options
    +--+----------+--------------------------------------+-------------------+--+
    |T | Assets   |                                      | Texture Set List  |D |
    |o | (smart   |          3D / 2D viewport            +-------------------+o |
    |o |  mats,   |       (F1 split, F2 3D, F3 2D)       | Layer Stack | TSS |c |
    |l |  mats,   |                                      +-------------------+k |
    |s |  gens)   |                                      | Properties        |  |
    +--+----------+--------------------------------------+-------------------+--+
    | status / hints                                                     fps     |
    +------------------------------------------------------------------------------+

Every panel is a docking window: drag tabs to rearrange, Window > Reset Layout to go back.
All actions live in one command registry (ui/commands.py), which feeds the menus, the
keyboard shortcuts, the Ctrl+K command palette and the rebindable Shortcuts window.
"""
from __future__ import annotations

from .window import App
from .window import main

__all__ = ['App', 'main']
