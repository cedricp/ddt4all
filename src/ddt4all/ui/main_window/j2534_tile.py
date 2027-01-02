"""J2534 PassThru tile for the device-selection ("Options") dialog.

Clicking the tile replaces the contents of the dialog's existing device list with the
installed J2534 drivers (OpenPort 2.0, GODIAG GD101, ...), marking which of them has a
device plugged in right now. "Connected mode" then works as for any other entry:
self.ports[...] holds (dll_path, description, "J2534", status), so
self.port = dll_path and options.port_name = description.

Status: device detection tested on real hardware with OpenPort 2.0 and GODIAG GD101.
"""

import os
import sys

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

import ddt4all.options as options
from ddt4all.core.j2534.j2534_device import (
    ISO15765,
    J2534Error,
    J2534Lib,
    scan_j2534_devices,
)
from ddt4all.core.usbdiag.usbdiag_device import PORT, UsbDiag3Lib
from ddt4all.ui.theme import set_item_background

try:
    from ddt4all.ui.main_window.icons_paths import ICON_J2534
except ImportError:  # icon not registered yet: the tile shows a text label instead
    ICON_J2534 = None

_ = options.translator('ddt4all')

ADAPTER_J2534 = "J2534"

# attribute names of the existing tiles in MainWindowOptions
_OTHER_TILES = ("usbbutton", "wifibutton", "btbutton", "obdlinkbutton", "elsbutton",
                "vlinkerbutton", "derelekbutton", "vgatebutton", "doipbutton")

_STATUS_ORDER = {"online": 0, "busy": 1, "offline": 2, "error": 3}
_STATUS_COLORS = {
    "online": (144, 238, 144),   # light green, like detected OBD devices
    "busy": (255, 200, 100),
    "offline": (192, 192, 192),
    "error": (205, 92, 92),
}


def _status_text(entry):
    status = entry.get("status")
    if status == "online":
        return _("connected")
    if status == "busy":
        return _("in use by another program")
    if status == "offline":
        return _("not detected")
    message = (entry.get("message") or "").strip()
    return _("driver error") + (": " + message[:60] if message else "")


class J2534ScanWorker(core.QThread):
    devicesFound = core.pyqtSignal(list)

    def run(self):
        try:
            devices = scan_j2534_devices()
        except Exception as exc:  # a broken driver must never take the UI down
            print(_("J2534 scan failed: %s") % exc)
            devices = []
        self.devicesFound.emit(devices)


def j2534_checker(port, speed, adapter, logview, app):
    """Same signature as elm.elm_checker(), used by the dialog's check button.
    `port` is the driver DLL path, or the USB-DIAG3; speed/adapter are ignored."""
    if port != PORT:
        logview.append(_("Opening J2534 driver: ") + str(port))
    app.processEvents()
    try:
        lib = UsbDiag3Lib() if port == PORT else J2534Lib(port)
        lib.open()
    except J2534Error as exc:
        options.last_error = str(exc)
        return False
    try:
        try:
            logview.append(_("Battery voltage: ") + "%.1f V" % (lib.read_vbatt_mv() / 1000.0))
        except J2534Error as exc:
            logview.append(_("Battery voltage not available: ") + str(exc))
        try:
            channel = lib.connect(ISO15765, 0, 500000)
            lib.disconnect(channel)
            logview.append(_("ISO15765 channel at 500 kbps opened successfully"))
        except J2534Error as exc:
            logview.append(_("Cannot open ISO15765 channel: ") + str(exc))
            options.last_error = str(exc)
            return False
    finally:
        lib.close()
    return True


class J2534TileMixin:
    """Mix into MainWindowOptions *before* QDialog:
    class MainWindowOptions(J2534TileMixin, widgets.QDialog)"""

    # ---- setup -----------------------------------------------------------------
    def _init_j2534_tile(self, medialayout):
        """Call after the other tiles exist, before layout.addLayout(medialayout)."""
        self._j2534_worker = None
        self.j2534button = widgets.QPushButton()
        if ICON_J2534:
            self.j2534button.setIcon(gui.QIcon(ICON_J2534))
            self.j2534button.setIconSize(core.QSize(52, 52))
        else:
            self.j2534button.setText("J2534")
        self.j2534button.setFixedHeight(64)
        self.j2534button.setFixedWidth(64)
        self.j2534button.setProperty("adapter", True)
        self.j2534button.setCheckable(True)
        self.j2534button.setToolTip(_("J2534 PassThru (OpenPort 2.0, GODIAG GD101, ...)"))
        self.j2534button.setVisible(sys.platform == "win32")  # J2534 drivers are Windows-only
        medialayout.addWidget(self.j2534button)

        # `clicked` fires only for user clicks, so programmatic changes do not re-trigger a scan
        self.j2534button.clicked.connect(self._on_j2534_clicked)
        # the existing handlers do not know about this tile: un-check it when another one is chosen
        for name in _OTHER_TILES:
            button = getattr(self, name, None)
            if button is not None:
                button.toggled.connect(self._on_other_tile_toggled)

    def _j2534_active(self):
        button = getattr(self, "j2534button", None)
        return button is not None and button.isChecked()

    # ---- tile handling ------------------------------------------------------------
    def _on_j2534_clicked(self, checked=False):
        # clicking an already selected tile just refreshes the list
        self.j2534button.blockSignals(True)
        self.j2534button.setChecked(True)
        self.j2534button.blockSignals(False)
        for name in _OTHER_TILES:
            button = getattr(self, name, None)
            if button is not None:
                button.blockSignals(True)
                button.setChecked(False)
                button.blockSignals(False)

        self.adapter = ADAPTER_J2534
        self.obdlinkspeedcombo.clear()
        self.obdlinkspeedcombo.addItem(_("N/A"))  # no UART speeds for J2534 (same as DoIP)
        self.speedcombo.setEnabled(False)
        self.wifiinput.setEnabled(False)
        self._start_j2534_scan()

    def _on_other_tile_toggled(self, checked):
        if checked and self._j2534_active():
            self.j2534button.setChecked(False)
            self.portcount = -1   # force the serial list to be rebuilt
            self.rescan_ports()

    # ---- scanning / list ----------------------------------------------------------
    def _j2534_placeholder(self, text):
        item = widgets.QListWidgetItem(self.listview)
        item.setText(text)
        item.setFlags(core.Qt.NoItemFlags)  # not selectable

    def _start_j2534_scan(self):
        if self._j2534_worker is not None and self._j2534_worker.isRunning():
            return
        self.listview.clear()
        self.ports = {}
        self._j2534_placeholder(_("Scanning for J2534 devices..."))
        self._j2534_worker = J2534ScanWorker()
        self._j2534_worker.devicesFound.connect(self._on_j2534_found)
        self._j2534_worker.start()

    def _on_j2534_found(self, devices):
        if not self._j2534_active():  # user switched to another tile meanwhile
            return
        self.listview.clear()
        self.ports = {}
        self.portcount = -1
        if not devices:
            self._j2534_placeholder(_("No J2534 drivers found. Install the driver of your interface."))
            return

        first_choice = None
        for entry in sorted(devices, key=lambda d: _STATUS_ORDER.get(d.get("status"), 9)):
            label = entry["name"]
            vendor = entry.get("vendor") or ""
            if vendor and vendor not in label:
                label += " [" + vendor + "]"
            text = "%s - %s" % (label, _status_text(entry))
            if text in self.ports:  # two drivers with the same name
                text += " [%s]" % os.path.basename(entry["dll"])

            item = widgets.QListWidgetItem(self.listview)
            item.setText(text)
            set_item_background(item, *_STATUS_COLORS.get(entry.get("status"), (192, 192, 192)))
            if entry.get("message"):
                item.setToolTip(entry["message"])
            if entry.get("status") == "online":
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            if not entry.get("iso15765", True):
                item.setFlags(item.flags() & ~core.Qt.ItemIsEnabled)  # no CAN diagnostics support
            elif first_choice is None:
                first_choice = item  # list is sorted: connected devices come first

            # same tuple shape as get_available_ports(): (port, description, hwid, status)
            self.ports[text] = (entry["dll"], "J2534 - " + entry["name"], "J2534",
                                entry.get("status", "unknown"))

        if first_choice is not None:
            self.listview.setCurrentItem(first_choice)

    # ---- shutdown -----------------------------------------------------------------
    def done(self, result):
        # never close the dialog (and hand the device to the main window) while a probe is running
        worker = getattr(self, "_j2534_worker", None)
        if worker is not None and worker.isRunning():
            worker.wait()
        super().done(result)
