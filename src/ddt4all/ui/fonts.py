"""Fonts of the ECU screens, which were designed for Windows.

They are not all available on Linux and macOS, and the bitmap ones of Windows have only a
few sizes: an available font, as similar as possible, is used instead.
"""
from functools import lru_cache

import PyQt5.QtGui as gui

_SANS = ("Arial", "Liberation Sans", "Arimo", "Nimbus Sans", "Helvetica", "FreeSans",
         "Noto Sans", "Open Sans", "Ubuntu", "DejaVu Sans")
_SERIF = ("Times New Roman", "Liberation Serif", "Tinos", "Nimbus Roman", "Times", "FreeSerif",
          "Noto Serif", "DejaVu Serif")
_MONO = ("Courier New", "Liberation Mono", "Cousine", "Nimbus Mono PS", "FreeMono", "Courier",
         "Noto Sans Mono", "Ubuntu Mono", "DejaVu Sans Mono")

# Average width of the characters, for a size of 1
_SAMPLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_ "
_WIDTHS = {_SANS: 0.574, _SERIF: 0.547, _MONO: 0.6}

# Bitmap fonts of Windows
_BITMAP_FONTS = {
    "ms sans serif": "Microsoft Sans Serif",
    "small fonts": "Microsoft Sans Serif",
    "system": "Microsoft Sans Serif",
    "ms serif": "Times New Roman",
    "courier": "Courier New",
}

_SIMILAR_FONTS = {
    "calibri": (("Carlito",) + _SANS, 0.499),
    "arial narrow": (("Liberation Sans Narrow",) + _SANS, 0.471),
    "tahoma": (_SANS, 0.544),
    "trebuchet ms": (_SANS, 0.537),
    "times new roman": (_SERIF, _WIDTHS[_SERIF]),
    "cambria": (("Caladea",) + _SERIF, _WIDTHS[_SERIF]),
    "century schoolbook": (_SERIF, _WIDTHS[_SERIF]),
    "palatino linotype": (_SERIF, _WIDTHS[_SERIF]),
    "book antiqua": (_SERIF, _WIDTHS[_SERIF]),
    "courier new": (_MONO, _WIDTHS[_MONO]),
    "lucida console": (_MONO, _WIDTHS[_MONO]),
}


@lru_cache(maxsize=None)
def available_fonts():
    """Names of the installed fonts by lowercase name, without their foundry ("Arial [Mono]")."""
    return {name.split(" [")[0].lower(): name.split(" [")[0] for name in gui.QFontDatabase().families()}


@lru_cache(maxsize=None)
def screen_font(name):
    """Name of the font to use for the one of an ECU file, and the factor to apply to its size.

    The factor is less than 1 if the characters of the replacement are wider, otherwise the
    texts would be cut.
    """
    fonts = available_fonts()
    # The @ is for the vertical texts
    name = name.strip().lstrip("@")
    name = _BITMAP_FONTS.get(name.lower(), name)
    if name.lower() in fonts:
        return fonts[name.lower()], 1.0

    similar, width = _SIMILAR_FONTS.get(name.lower(), (_SANS, _WIDTHS[_SANS]))
    for candidate in similar:
        if candidate.lower() in fonts:
            family = fonts[candidate.lower()]
            break
    else:
        family = gui.QFontDatabase.systemFont(gui.QFontDatabase.GeneralFont).family()

    font = gui.QFont(family)
    font.setPixelSize(100)
    used = gui.QFontMetricsF(font).horizontalAdvance(_SAMPLE) / len(_SAMPLE) / 100
    return family, min(1.0, width / used) if used else 1.0
