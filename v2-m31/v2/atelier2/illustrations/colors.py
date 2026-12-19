"""Ink, paper and lighting for the print set. Palette names are persisted."""

from typing import NamedTuple


class Palette(NamedTuple):
    ink: str
    near: str
    far: str
    air: str
    sky: str
    horizon: str
    paper: str
    sun: str
    gilt: str
    accent: str
    wood: str
    sea: str
    teal: str


PALETTES = {
    "dawn": Palette(
        "#212039", "#34405a", "#9a7380", "#f3a074", "#787ea0",
        "#ffdda2", "#fff4de", "#fff7cc", "#f9ba67", "#ed6045",
        "#995146", "#3e8595", "#38a8a0",
    ),
    "twilight": Palette(
        "#141932", "#303467", "#6f609f", "#e6818b", "#1a234f",
        "#ffb992", "#fff0e7", "#ffefd5", "#f5af83", "#fa605a",
        "#804666", "#4367a4", "#63bcc4",
    ),
    "mint": Palette(
        "#16293a", "#2c505e", "#67989c", "#b9d3b9", "#468eab",
        "#ffe29e", "#fff8e7", "#ffface", "#f9c477", "#f56a50",
        "#975548", "#2b8e97", "#67c8b0",
    ),
}
