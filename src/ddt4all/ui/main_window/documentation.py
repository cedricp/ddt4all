"""The "Documentation" tab: a user guide in HTML, in the language and the colors of the program."""
import html

import PyQt5.QtWidgets as widgets

import ddt4all.options as options
import ddt4all.version as version
from ddt4all.file_manager import get_logs_dir
from ddt4all.ui.main_window.icons_paths import (
    ICON_AUTOREFRESH,
    ICON_AUTOREFRESH_B,
    ICON_COMMAND,
    ICON_DTC,
    ICON_EXPERT,
    ICON_EXPERT_B,
    ICON_FLOWCONTROL,
    ICON_HEX,
    ICON_LOG,
    ICON_OBD,
    ICON_REFRESH,
)
from ddt4all.ui.theme import color, notifier

_ = options.translator('ddt4all')

GITHUB = "https://github.com/cedricp/ddt4all"
DISCORD = "https://discord.gg/cBqDh9bTHP"
TEXT_WIDTH = 900


def _rows(rows):
    return '<table width="100%" cellspacing="0" cellpadding="7">' + "".join(
        "<tr%s>%s</tr>" % (' class="odd"' if i % 2 == 0 else "", "".join(
            '<td%s>%s</td>' % (' width="40"' if cell.startswith("<img") else "", cell) for cell in row))
        for i, row in enumerate(rows)) + "</table>"


def documentation_html(database_info=""):
    """The names of the buttons are the translated ones, as the user sees them."""
    dark = options.dark_mode
    steps = [
        _("In the connection window, choose the ECU database with \"%s\": the file ecu.zip or the DDT2000 folder.")
        % _("Browse"),
        _("Click the picture of your adapter, then select it in the list."),
        _("\"%(test)s\" checks the adapter, and \"%(connect)s\" opens the program. \"%(edit)s\" shows the screens without a vehicle.")
        % {"test": _("ELM benchmark"), "connect": _("Connected mode"), "edit": _("Edition mode")},
        _("Select your vehicle above the ECU list, then click \"%s\" to find its ECUs, or double click an ECU of the list.")
        % _("Scan vehicle"),
        _("Click the ECU in its window, then one of its screens: the values are in the tab \"%s\".") % _("Screen"),
    ]
    connections = [
        ("USB, Bluetooth", _("Select the serial port of the adapter. A Bluetooth adapter must first be paired with the computer.")),
        ("WiFi", _("Connect the computer to the network of the adapter, then type its address and port, for example 192.168.0.10:35000.")),
        ("J2534", _("Windows only: install the driver of the interface. A 32-bit driver needs the 32-bit version of Python.")),
        ("USB-DIAG3", _("CAN only. It needs the WinUSB driver on Windows, and the file DevDiagFirmware.xml of DDT2000.")),
        ("DoIP", _("Connect the vehicle to the Ethernet port of the computer, enable the DoIP scan, then select the vehicle in the list.")),
    ]
    buttons = [
        (ICON_LOG, _("Full log"), _("Also shows the requests of the automatic refresh in the log.")),
        (ICON_EXPERT_B if dark else ICON_EXPERT, _("Expert mode (enable writing)"),
         _("Allows writing to the ECU, and choosing the diagnostic session.")),
        (ICON_AUTOREFRESH_B if dark else ICON_AUTOREFRESH, _("Auto refresh"),
         _("Reads the values of the screen continuously, and records them.")),
        (ICON_REFRESH, _("Refresh (one shot)"), _("Reads the values of the screen once.")),
        (ICON_DTC, _("Read DTC"), _("Reads the faults of the ECU, which can then be cleared.")),
        (ICON_HEX, _("Manual command"), _("Sends a request typed in hexadecimal.")),
        (ICON_COMMAND, _("Manual request"), _("Sends a request of the ECU file, with the values you type.")),
        (ICON_FLOWCONTROL, _("Software flow control"), _("To try when the long replies of the ECU are incomplete.")),
    ]
    troubles = [_("1. Check device is properly connected"), _("2. Try different baud rates"),
                _("3. Ensure device drivers are installed"), _("4. Check port permissions (Linux/macOS)")]
    troubles = [text.split(".", 1)[-1].strip() for text in troubles]
    troubles.append(_("The logs are in the folder %s") % ("<code>%s</code>" % html.escape(str(get_logs_dir()))))
    links = [(_("Web Wiki"), GITHUB + "/wiki"), ("GitHub Issues", GITHUB + "/issues"), ("Discord", DISCORD)]

    def items(tag, texts):
        return "<%s>%s</%s>" % (tag, "".join("<li>%s</li>" % text for text in texts), tag)

    return "".join((
        "<html><head><style>",
        "h1 { font-size: xx-large; margin: 0; } h2 { color: %s; margin-top: 22px; }" % color("blue"),
        "a { color: %s; } li { margin-bottom: 7px; }" % color("blue"),
        ".odd { background-color: %s; }" % ("#2b2b2b" if dark else "#eef2f6"),
        ".warning { background-color: %s; color: %s; }" % (("#3d2a10", "#ffd08a") if dark else ("#fff1d6", "#6b3600")),
        "</style></head><body>",
        '<table cellpadding="6"><tr><td><img src="%s" width="64" height="64"></td>' % ICON_OBD,
        '<td valign="middle"><h1>%s</h1>%s</td></tr></table>' % (
            _("DDT4All Documentation"), " - ".join(filter(None, (version.__version__, html.escape(database_info))))),
        '<table width="100%" cellpadding="10"><tr class="warning"><td>',
        _("Only enable the expert mode if you know what you are doing: wrong values can damage the vehicle."),
        "</td></tr></table>",
        "<h2>%s</h2>" % _("Getting started"), items("ol", steps),
        "<h2>%s</h2>" % _("Connections"), _rows([("<b>%s</b>" % name, text) for name, text in connections]),
        "<h2>%s</h2>" % _("ToolBar"),
        _rows([('<img src="%s" width="24" height="24">' % icon, "<b>%s</b>" % name, text)
               for icon, name, text in buttons]),
        "<h2>%s</h2>" % _("Troubleshooting suggestions:").rstrip(" \xa0:："), items("ul", troubles),
        "<h2>%s</h2>" % _("More help"),
        "<p>%s</p>" % " &nbsp;|&nbsp; ".join('<a href="%s">%s</a>' % (url, text) for text, url in links),
        "</body></html>"))


class DocumentationView(widgets.QTextBrowser):
    def __init__(self, database_info="", parent=None):
        super().__init__(parent)
        self.database_info = database_info
        self.setOpenExternalLinks(True)
        self.setFrameShape(widgets.QFrame.NoFrame)
        self.document().setDocumentMargin(20)
        self.update_colors()
        notifier.changed.connect(self.update_colors)

    def update_colors(self):
        position = self.verticalScrollBar().value()
        self.setHtml(documentation_html(self.database_info))
        self.verticalScrollBar().setValue(position)

    def resizeEvent(self, event):
        # Long lines are hard to read: the text stays in the middle of a wide window
        margin = max(0, (self.width() - TEXT_WIDTH) // 2)
        if self.viewportMargins().left() != margin:
            self.setViewportMargins(margin, 0, max(0, margin - self.verticalScrollBar().sizeHint().width()), 0)
        super().resizeEvent(event)
