import errno
import gc
import os
from pathlib import Path
import sys
import tempfile

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

import ddt4all.options as options
import ddt4all.ui.theme as theme
import ddt4all.version as version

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

def languages():
    """Names and codes of the languages; the default one shows the language of the system."""
    system = next(name for name, code in options.lang_list.items() if code == options.system_language())
    return [(_("Default") + " (%s)" % system if code == options.DEFAULT_LANGUAGE else name, code)
            for name, code in options.lang_list.items()]


def is_configured_language(code):
    return code.split("_")[0] == str(options.configuration["lang"]).split("_")[0]


_following_system = False
_default_dark = None


def follow_system():
    """Update the "system" theme if the mode changed, when the user comes back to the application."""
    if options.configuration.get("theme") == "system" and theme.system_is_dark(_default_dark) != options.dark_mode:
        set_theme_style(widgets.QApplication.instance(), "system")


class ButtonTranslator(core.QTranslator):
    """Standard buttons of the message boxes: Qt does not have them in all our languages."""

    def isEmpty(self):
        return False

    def translate(self, context, text, disambiguation=None, n=-1):
        if context != "QPlatformTheme":
            return None
        return {"OK": _("OK"), "Yes": _("Yes"), "No": _("No"), "Cancel": _("Cancel"),
                "Abort": _("Abort")}.get(text.replace("&", ""))


def set_theme_style(app, name):
    """Apply a theme: "system", "light" or "dark", or the state of a check box (dark if checked)."""
    global _following_system, _default_dark
    if name not in theme.THEMES:
        name = "dark" if name else "light"

    if _default_dark is None:
        # Colors of the system, before they are replaced by the ones of the theme
        _default_dark = widgets.QApplication.palette().color(gui.QPalette.Window).lightness() < 128
    if name == "system" and not _following_system:
        _following_system = True
        widgets.QApplication.instance().applicationStateChanged.connect(
            lambda state: follow_system() if state == core.Qt.ApplicationActive else None)

    options.dark_mode = theme.system_is_dark(_default_dark) if name == "system" else name == "dark"
    stylefile = core.QFile(":/styles/qstyle-d.qss" if options.dark_mode else ":/styles/qstyle.qss")
    stylefile.open(core.QFile.ReadOnly)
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

    # Delete the closed screens now: Python could do it while Qt goes through all the widgets, and crash
    gc.collect()
    widgets.QApplication.setPalette(theme.theme_palette(options.dark_mode))
    app.setStyleSheet(StyleSheet)
    options.configuration["theme"] = name
    # For the previous versions
    options.configuration["dark"] = options.dark_mode
    options.save_config()
    theme.notifier.changed.emit()


def get_database_info(zip_version, xml_version):
    """Version of ecu.zip and date of the XML database, empty if there is none of them."""
    databases = (("ECU", zip_version), ("DDT2000data", xml_version))
    versions = [name + " " + (v or _("unknown")) for name, v in databases if v is not None]
    if not versions:
        return ""
    return _("Database version: %s") % " + ".join(versions)


def get_vehicles_warning(vehicles, zip_version, xml_version):
    """Text if projects.json is not the one of the database, empty if it is or if nobody knows."""
    ours = {vehicles.get("version"), vehicles.get("date")}
    others = [v for v in (zip_version, xml_version) if v and v not in ours]
    if not others:
        return ""
    return _("The vehicles (projects.json) are of the version %(vehicles)s, the ECU database is %(database)s") % {
        "vehicles": vehicles.get("version") or _("unknown"), "database": " + ".join(others)}


def get_window_title(database_info):
    title = version.__appname__ + " - Version: " + version.__version__ + " - Build status: " + version.__codename__
    return title + " - " + database_info if database_info else title


def set_socket_timeout(onoff):
    if (onoff):
        options.configuration["socket_timeout"] = True
    else:
        options.configuration["socket_timeout"] = False

    options.save_config()



