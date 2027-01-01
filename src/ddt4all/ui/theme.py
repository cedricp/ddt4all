"""Colors of the light and dark themes, and detection of the mode of the system."""
import re
import subprocess
import sys

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

import ddt4all.options as options

THEMES = ("system", "light", "dark")

# The style sheets do not set all the colors. Without a palette the others are the ones of the
# system, which can be in dark mode with the light theme (black on black), and the opposite.
LIGHT_PALETTE = {
    "Window": "#f3f3f3", "WindowText": "#111111", "Base": "#ffffff", "AlternateBase": "#eef2f6",
    "Text": "#111111", "Button": "#e2e6ea", "ButtonText": "#111111", "BrightText": "#ffffff",
    "Light": "#ffffff", "Midlight": "#e3e3e3", "Mid": "#a0a0a0", "Dark": "#6b6b6b", "Shadow": "#404040",
    "Highlight": "#0b57a4", "HighlightedText": "#ffffff", "Link": "#0b3fbf", "LinkVisited": "#6a1b9a",
    "ToolTipBase": "#fff8c4", "ToolTipText": "#111111", "PlaceholderText": "#5c5c5c",
}
DARK_PALETTE = {
    "Window": "#262626", "WindowText": "#f5f5f5", "Base": "#181818", "AlternateBase": "#202020",
    "Text": "#f5f5f5", "Button": "#3a3a3a", "ButtonText": "#f5f5f5", "BrightText": "#ffffff",
    "Light": "#707070", "Midlight": "#565656", "Mid": "#3a3a3a", "Dark": "#949494", "Shadow": "#000000",
    "Highlight": "#ffa02f", "HighlightedText": "#111111", "Link": "#8ab8ff", "LinkVisited": "#e0a0ff",
    "ToolTipBase": "#00ffff", "ToolTipText": "#000000", "PlaceholderText": "#a8a8a8",
}
DISABLED = ("#5c5c5c", "#a8a8a8")

# Colors of the messages by name, readable on the background of each theme: (light, dark)
COLORS = {
    "red": ("#b3001b", "#ff8a80"),
    "green": ("#0a6b1f", "#6fe07a"),
    "blue": ("#0b3fbf", "#8ab8ff"),
    "orange": ("#8f4700", "#ffb74d"),
    "purple": ("#6a1b9a", "#e0a0ff"),
    "yellow": ("#6e5200", "#ffe14d"),
    "border": ("#6b6b6b", "#949494"),
}
_HTML_COLOR = re.compile(r"""(color\s*[=:]\s*['"]?)(red|green|blue|orange|purple|yellow)\b""", re.IGNORECASE)


class ThemeNotifier(core.QObject):
    """Tells the widgets that have their own colors that the theme changed."""
    changed = core.pyqtSignal()


notifier = ThemeNotifier()


def color(name):
    return COLORS[name][1 if options.dark_mode else 0]


def theme_html(text):
    """Replace the named colors of a message (<font color='red'>) by the ones of the theme."""
    return _HTML_COLOR.sub(lambda match: match.group(1) + color(match.group(2).lower()), text)


def theme_palette(dark):
    palette = gui.QPalette()
    for role, value in (DARK_PALETTE if dark else LIGHT_PALETTE).items():
        palette.setColor(getattr(gui.QPalette, role), gui.QColor(value))
    for role in ("WindowText", "Text", "ButtonText"):
        palette.setColor(gui.QPalette.Disabled, getattr(gui.QPalette, role), gui.QColor(DISABLED[1 if dark else 0]))
    return palette


def set_item_background(item, *rgb):
    """Background of a list item, with the text in black or white to be readable on it."""
    background = gui.QColor(*rgb)
    channels = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in background.getRgbF()[:3]]
    luminance = 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    item.setBackground(background)
    item.setForeground(gui.QColor("#000000" if luminance > 0.179 else "#ffffff"))


class ThemeLabel(widgets.QLabel):
    """Label which can contain named colors."""

    def __init__(self, text="", parent=None):
        super(ThemeLabel, self).__init__(parent)
        self.source = ""
        self.setText(text)
        notifier.changed.connect(self.update_colors)

    def setText(self, text):
        self.source = text
        super(ThemeLabel, self).setText(theme_html(text))

    def update_colors(self):
        self.setText(self.source)


class ThemeTextEdit(widgets.QTextEdit):
    """Log view, its messages can contain named colors."""

    def __init__(self, parent=None):
        super(ThemeTextEdit, self).__init__(parent)
        notifier.changed.connect(self.update_colors)

    def append(self, text):
        super(ThemeTextEdit, self).append(theme_html(text))

    def setHtml(self, text):
        super(ThemeTextEdit, self).setHtml(theme_html(text))

    def update_colors(self):
        html = self.toHtml()
        updated = html
        for light, dark in COLORS.values():
            updated = updated.replace(*((light, dark) if options.dark_mode else (dark, light)))
        if updated != html:
            position = self.verticalScrollBar().value()
            super(ThemeTextEdit, self).setHtml(updated)
            self.verticalScrollBar().setValue(position)


def _output(*command):
    try:
        return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=2).stdout.decode("utf-8", "replace").strip().lower()
    except (OSError, subprocess.SubprocessError):
        return ""


def _portal_color_scheme():
    """Color scheme of the Linux desktops: 1 dark, 2 light, 0 no preference, None if unknown."""
    try:
        import PyQt5.QtDBus as dbus
    except ImportError:
        return None
    message = dbus.QDBusMessage.createMethodCall(
        "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.Settings", "Read")
    message.setArguments(["org.freedesktop.appearance", "color-scheme"])
    reply = dbus.QDBusConnection.sessionBus().call(message, dbus.QDBus.Block, 1000)
    if reply.type() != dbus.QDBusMessage.ReplyMessage or not reply.arguments():
        return None
    value = reply.arguments()[0]
    while isinstance(value, dbus.QDBusVariant):
        value = value.variant()
    return value if isinstance(value, int) else None


def system_is_dark(default=False):
    """Whether the system is in dark mode, default if it does not tell it."""
    if sys.platform == "win32":
        settings = core.QSettings(
            r"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            core.QSettings.NativeFormat)
        value = settings.value("AppsUseLightTheme")
        return default if value is None else int(value) == 0
    if sys.platform == "darwin":
        # The key does not exist in light mode
        return _output("defaults", "read", "-g", "AppleInterfaceStyle") == "dark"

    scheme = _portal_color_scheme()
    if scheme in (1, 2):
        return scheme == 1
    for key in ("color-scheme", "gtk-theme"):
        value = _output("gsettings", "get", "org.gnome.desktop.interface", key)
        if "dark" in value:
            return True
        if "light" in value:
            return False
    return default
