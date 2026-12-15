"""Compositor constants: texture formats, effect kinds and region-safe effect sets."""
from __future__ import annotations



T_DTYPES = ("f1", "f2", "f1", "f1", "f1")


CONTENT_KINDS = {"hsl": 1, "levels": 2, "invert": 3, "blur": 4, "brightness_contrast": 5, "graph": 6}


# Effects evaluated texel by texel (no neighbour sampling): a stroke's changed
# region can be recomposited on its own when every layer above it uses only these.
REGION_CONTENT_EFFECTS = {"hsl", "levels", "invert", "brightness_contrast"}


REGION_MASK_EFFECTS = {"paint", "fill", "generator", "levels", "invert", "color_select", "mesh_map",
                       "threshold", "scratches", "tiles"}


MASK_KINDS = {"fill": 1, "generator": 2, "levels": 3, "invert": 4, "color_select": 5, "anchor": 6,
              "mesh_map": 7, "threshold": 8, "bevel": 12, "outline": 13,
              "distort": 14, "scratches": 15, "tiles": 16}


DILATE_ITERS = 4
