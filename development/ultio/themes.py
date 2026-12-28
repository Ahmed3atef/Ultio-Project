"""Define Ultio's custom Textual palettes and the F4 theme order."""

from itertools import pairwise

from textual.theme import Theme

CUSTOM_THEMES = (
    Theme(
        name="cyberpunk-2077",
        primary="#00E5F0",
        secondary="#FF4264",
        accent="#FCEE09",
        foreground="#D8F5FA",
        background="#060B10",
        surface="#091219",
        panel="#11242E",
        boost="#1A3040",
        success="#52FFAE",
        warning="#FFAB30",
        error="#FF4264",
    ),
    Theme(
        name="edgerunners",
        primary="#FE4B9C",
        secondary="#9664FF",
        accent="#56FFBC",
        foreground="#F0ECFF",
        background="#0C081B",
        surface="#110E24",
        panel="#241940",
        boost="#352059",
        success="#56FFBC",
        warning="#FFE32B",
        error="#FF674F",
    ),
)

THEME_ORDER = ("textual-dark", "textual-light", *(theme.name for theme in CUSTOM_THEMES))
NEXT_THEME = dict(pairwise(THEME_ORDER))
