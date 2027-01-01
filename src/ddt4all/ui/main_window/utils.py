import errno
import os
from pathlib import Path
import sys
import tempfile

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

import ddt4all.options as options

_ = options.translator('ddt4all')

BASE_DIR = Path(__file__).resolve().parent
styles_base_dir = BASE_DIR / ".." / ".." / "resources" / "styles"

def isWritable(path):
    try:
        testfile = tempfile.TemporaryFile(dir=path)
        testfile.close()
        return True
    except OSError as e:
        if e.errno == errno.EACCES:  # 13
            return False
        e.filename = path
        return False
    except Exception:
        return False

# The style sheets do not set all the colors. Without a palette the others are the ones of the
# system, which can be in dark mode with the light theme (black on black), and the opposite.
LIGHT_PALETTE = {
    "Window": "#f0f0f0", "WindowText": "#000000", "Base": "#ffffff", "AlternateBase": "#f5f5f5",
    "Text": "#000000", "Button": "#f0f0f0", "ButtonText": "#000000", "BrightText": "#ffffff",
    "Light": "#ffffff", "Midlight": "#e3e3e3", "Mid": "#a0a0a0", "Dark": "#a0a0a0", "Shadow": "#696969",
    "Highlight": "#0078d4", "HighlightedText": "#ffffff", "Link": "#0000ff", "LinkVisited": "#800080",
    "ToolTipBase": "#ffffdc", "ToolTipText": "#000000", "PlaceholderText": "#80000000",
}
DARK_PALETTE = {
    "Window": "#323232", "WindowText": "#e1e1e1", "Base": "#242424", "AlternateBase": "#2b2b2b",
    "Text": "#e1e1e1", "Button": "#4e4e4e", "ButtonText": "#e1e1e1", "BrightText": "#ffffff",
    "Light": "#646464", "Midlight": "#565656", "Mid": "#3a3a3a", "Dark": "#1e1e1e", "Shadow": "#000000",
    "Highlight": "#d7801a", "HighlightedText": "#000000", "Link": "#4da6ff", "LinkVisited": "#c08cff",
    "ToolTipBase": "#00ffff", "ToolTipText": "#000000", "PlaceholderText": "#80e1e1e1",
}


def theme_palette(dark):
    palette = gui.QPalette()
    for role, color in (DARK_PALETTE if dark else LIGHT_PALETTE).items():
        palette.setColor(getattr(gui.QPalette, role), gui.QColor(color))
    for role in ("WindowText", "Text", "ButtonText"):
        palette.setColor(gui.QPalette.Disabled, getattr(gui.QPalette, role), gui.QColor("#808080" if dark else "#787878"))
    palette.setColor(gui.QPalette.Disabled, gui.QPalette.Base, gui.QColor("#323232" if dark else "#f0f0f0"))
    return palette


# Colors of the ECUs found by a scan, readable on the background of each theme: (light, dark)
SCAN_COLORS = {
    "xml": ("#8a6d00", "#ffff00"),
    "json": ("#007a00", "#00ff00"),
    "approximate": ("#0000ff", "#7ab8ff"),
}


def scan_color(kind):
    return gui.QColor(SCAN_COLORS[kind][1 if options.dark_mode else 0])


def set_theme_style(app, onoff):

    if (onoff):
        stylefile = core.QFile(":/styles/qstyle-d.qss")
        options.dark_mode = True
        stylefile.open(core.QFile.ReadOnly)
        StyleSheet = bytes(stylefile.readAll()).decode()
    else:
        stylefile = core.QFile(":/styles/qstyle.qss")
        stylefile.open(core.QFile.ReadOnly)
        options.dark_mode = False
        StyleSheet = bytes(stylefile.readAll()).decode()

    # Apply platform-specific font size and font family adjustments
    if sys.platform == "darwin":
        # macOS: keep 14pt for better readability with .AppleSystemUIFont
        # Remove Windows-specific "Segoe UI" font to avoid 276ms lookup delay
        StyleSheet = StyleSheet.replace(
            '".AppleSystemUIFont", "Segoe UI", "Helvetica Neue",',
            '".AppleSystemUIFont", "Helvetica Neue",'
        )
    else:
        # Windows/Linux: revert to 10pt for proper sizing
        StyleSheet = StyleSheet.replace("font-size: 14pt;", "font-size: 10pt;")

    widgets.QApplication.setPalette(theme_palette(options.dark_mode))
    app.setStyleSheet(StyleSheet)
    options.configuration["dark"] = options.dark_mode
    options.save_config()


def set_socket_timeout(onoff):
    if (onoff):
        options.configuration["socket_timeout"] = True
    else:
        options.configuration["socket_timeout"] = False

    options.save_config()



