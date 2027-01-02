
import os
import re
import sys
import time

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

from ddt4all.core.doip.doip_devices import DoIPDevice
from ddt4all.core.ecu.ecu_database import findDatabase, getXmlVersion, getZipVersion
from ddt4all.core.elm.device_manager import DeviceManager
import ddt4all.core.elm.elm as elm
import ddt4all.options as options
from ddt4all.ui.main_window.donation_widget import DonationWidget
from ddt4all.core.usbdiag.usbdiag_device import PORT as USB_DIAG3
from ddt4all.ui.main_window.j2534_tile import ADAPTER_J2534, J2534TileMixin, j2534_checker
from ddt4all.ui.main_window.icons_paths import (
    ICON_BT,
    ICON_DERELEK,
    ICON_DOIP,
    ICON_ELS27,
    ICON_OBD,
    ICON_OBDLINK,
    ICON_USB,
    ICON_VGATE,
    ICON_VLINKER,
    ICON_WIFI,
)
from ddt4all.ui.main_window.utils import (
    is_configured_language,
    languages,
    get_database_info,
    get_window_title,
    set_theme_style,
    set_socket_timeout
)
from ddt4all.ui.theme import ThemeLabel, ThemeTextEdit, set_item_background
import ddt4all.version as version

_ = options.translator('ddt4all')

# Optional WebEngine import for enhanced features
try:
    import PyQt5.QtWebEngineWidgets as webkitwidgets
    HAS_WEBENGINE = True
except ImportError:
    print(_("Warning: PyQtWebEngine not available. Some features may be limited."))
    webkitwidgets = None
    HAS_WEBENGINE = False


def doip_checker(port, speed, adapter, logview, app):
    """Same signature as elm.elm_checker(), for the vehicle of this "ip:port"."""
    device = DoIPDevice(*port.rsplit(":", 1))
    try:
        if not device.connect():
            return False
        for vehicle in device.vehicle_info:
            logview.append(_("Vehicle VIN=%(vin)s logical address=0x%(address)04X EID=%(eid)s") % {
                "vin": vehicle["vin"],
                "address": vehicle["logical_address"],
                "eid": vehicle["eid"],
            })
        logview.append(_("DoIP routing activated for %(ip)s:%(port)s") % {
            "ip": device.target_ip, "port": device.target_port
        })
        return True
    finally:
        device.disconnect()


class PortScanWorker(core.QThread):
    portsFound = core.pyqtSignal(list)

    def run(self):
        ports = elm.get_available_ports()
        self.portsFound.emit(ports or [])


class MainWindowOptions(J2534TileMixin, widgets.QDialog):
    def __init__(self, app):
        portSpeeds = [38400, 57600, 115200, 230400, 500000, 1000000]
        self.port = None
        self.ports = {}
        self.mode = 0
        self.securitycheck = False
        self.CAN2 = False
        self.selectedportspeed = 38400
        self.adapter = "STD"
        self.raise_port_speed = _("No")
        self.app = app  # Store app reference for reload
        super(MainWindowOptions, self).__init__(None)
        # Set window icon and title
        appIcon = gui.QIcon(ICON_OBD)
        self.setWindowIcon(appIcon)
        self.setWindowTitle(_("Options"))
        layout = widgets.QVBoxLayout()
        self.listview = widgets.QListWidget(self)
        label = widgets.QLabel(self)
        label.setText(_("ELM port selection"))
        # Title of the list below it
        label.setStyleSheet("font-size: %dpt; font-weight: bold;" % (16 if sys.platform == "darwin" else 12))
        label.setBuddy(self.listview)
        donationwidget = DonationWidget()
        self.setLayout(layout)
        self.adjustSize()

        layout.addWidget(label)
        layout.addWidget(self.listview)

        medialayout = widgets.QHBoxLayout()
        self.usbbutton = widgets.QPushButton()
        self.usbbutton.setIcon(gui.QIcon(ICON_USB))
        self.usbbutton.setIconSize(core.QSize(52, 52))
        self.usbbutton.setFixedHeight(64)
        self.usbbutton.setFixedWidth(64)
        self.usbbutton.setProperty("adapter", True)
        self.usbbutton.setCheckable(True)
        self.usbbutton.setToolTip(_("USB"))
        medialayout.addWidget(self.usbbutton)

        self.wifibutton = widgets.QPushButton()
        self.wifibutton.setIcon(gui.QIcon(ICON_WIFI))
        self.wifibutton.setIconSize(core.QSize(52, 52))
        self.wifibutton.setFixedHeight(64)
        self.wifibutton.setFixedWidth(64)
        self.wifibutton.setProperty("adapter", True)
        self.wifibutton.setCheckable(True)
        self.wifibutton.setToolTip(_("WiFi"))
        medialayout.addWidget(self.wifibutton)

        self.btbutton = widgets.QPushButton()
        self.btbutton.setIcon(gui.QIcon(ICON_BT))
        self.btbutton.setIconSize(core.QSize(52, 52))
        self.btbutton.setFixedHeight(64)
        self.btbutton.setFixedWidth(64)
        self.btbutton.setProperty("adapter", True)
        self.btbutton.setCheckable(True)
        self.btbutton.setToolTip(_("Bluetooth"))
        medialayout.addWidget(self.btbutton)

        self.obdlinkbutton = widgets.QPushButton()
        self.obdlinkbutton.setIcon(gui.QIcon(ICON_OBDLINK))
        self.obdlinkbutton.setIconSize(core.QSize(52, 52))
        self.obdlinkbutton.setFixedHeight(64)
        self.obdlinkbutton.setFixedWidth(64)
        self.obdlinkbutton.setProperty("adapter", True)
        self.obdlinkbutton.setCheckable(True)
        self.obdlinkbutton.setToolTip(_("OBDLINK SX/EX"))
        medialayout.addWidget(self.obdlinkbutton)

        self.elsbutton = widgets.QPushButton()
        self.elsbutton.setIcon(gui.QIcon(ICON_ELS27))
        self.elsbutton.setIconSize(core.QSize(52, 52))
        self.elsbutton.setFixedHeight(64)
        self.elsbutton.setFixedWidth(64)
        self.elsbutton.setProperty("adapter", True)
        self.elsbutton.setCheckable(True)
        self.elsbutton.setToolTip(_("ELS27/ELS27 V5 - May appear as FTDI/CH340/CP210x device"))
        medialayout.addWidget(self.elsbutton)

        self.vlinkerbutton = widgets.QPushButton()
        self.vlinkerbutton.setIcon(gui.QIcon(ICON_VLINKER))
        self.vlinkerbutton.setIconSize(core.QSize(52, 52))
        self.vlinkerbutton.setFixedHeight(64)
        self.vlinkerbutton.setFixedWidth(64)
        self.vlinkerbutton.setProperty("adapter", True)
        self.vlinkerbutton.setCheckable(True)
        self.vlinkerbutton.setToolTip(_("Vlinker FS/MC"))
        medialayout.addWidget(self.vlinkerbutton)

        self.derelekbutton = widgets.QPushButton()
        self.derelekbutton.setIcon(gui.QIcon(ICON_DERELEK))
        self.derelekbutton.setIconSize(core.QSize(52, 52))
        self.derelekbutton.setFixedHeight(64)
        self.derelekbutton.setFixedWidth(64)
        self.derelekbutton.setProperty("adapter", True)
        self.derelekbutton.setCheckable(True)
        self.derelekbutton.setToolTip(_("DERLEK USB-DIAG2/3"))
        medialayout.addWidget(self.derelekbutton)

        self.vgatebutton = widgets.QPushButton()
        self.vgatebutton.setIcon(gui.QIcon(ICON_VGATE))
        self.vgatebutton.setIconSize(core.QSize(52, 52))
        self.vgatebutton.setFixedHeight(64)
        self.vgatebutton.setFixedWidth(64)
        self.vgatebutton.setProperty("adapter", True)
        self.vgatebutton.setCheckable(True)
        self.vgatebutton.setToolTip(_("VGate (High-Speed)"))
        medialayout.addWidget(self.vgatebutton)

        self.doipbutton = widgets.QPushButton()
        self.doipbutton.setIcon(gui.QIcon(ICON_DOIP))
        self.doipbutton.setIconSize(core.QSize(52, 52))
        self.doipbutton.setFixedHeight(64)
        self.doipbutton.setFixedWidth(64)
        self.doipbutton.setProperty("adapter", True)
        self.doipbutton.setCheckable(True)
        self.doipbutton.setToolTip(_("DoIP (Diagnostics over IP)"))
        medialayout.addWidget(self.doipbutton)

        self._init_j2534_tile(medialayout)

        layout.addLayout(medialayout)

        self.btbutton.toggled.connect(self.bt)
        self.wifibutton.toggled.connect(self.wifi)
        self.usbbutton.toggled.connect(self.usb)
        self.obdlinkbutton.toggled.connect(self.obdlink)
        self.elsbutton.toggled.connect(self.els)
        self.vlinkerbutton.toggled.connect(self.vlinker)
        self.derelekbutton.toggled.connect(self.derelek)
        self.vgatebutton.toggled.connect(self.vgate)
        self.doipbutton.toggled.connect(self.doip)
        for button in (self.btbutton, self.wifibutton, self.usbbutton, self.obdlinkbutton,
                       self.elsbutton, self.vlinkerbutton, self.derelekbutton, self.vgatebutton,
                       self.doipbutton):
            button.toggled.connect(self._update_firmware_visibility)

        # languages setting
        langlayout = widgets.QHBoxLayout()
        self.langcombo = widgets.QComboBox()
        langlabels = widgets.QLabel(_("Interface language"))
        langlayout.addWidget(langlabels)
        langlayout.addWidget(self.langcombo)
        for name, code in languages():
            self.langcombo.addItem(name, code)
            if is_configured_language(code):
                self.langcombo.setCurrentIndex(self.langcombo.count() - 1)
        
        # Connect to real-time language switching
        self.langcombo.activated.connect(self.change_language_realtime)
        
        layout.addLayout(langlayout)
        #

        databaselayout = widgets.QHBoxLayout()
        self.databaseinput = widgets.QLineEdit()
        self.databaseinput.setReadOnly(True)
        databasebutton = widgets.QPushButton(_("Browse"))
        databasemenu = widgets.QMenu(databasebutton)
        databasemenu.addAction(_("ZIP file (ecu.zip)")).triggered.connect(lambda: self.choose_database_file())
        databasemenu.addAction(_("DDT2000 folder (XML files)")).triggered.connect(lambda: self.choose_database_folder())
        databasemenu.addAction(_("Automatic")).triggered.connect(lambda: self.set_database(""))
        databasebutton.setMenu(databasemenu)
        # Room for the arrow on both sides of the centered text
        databasebutton.setMinimumWidth(databasebutton.sizeHint().width() + 24)
        databaselayout.addWidget(widgets.QLabel(_("ECU database")))
        databaselayout.addWidget(self.databaseinput)
        databaselayout.addWidget(databasebutton)
        layout.addLayout(databaselayout)
        self.databaseerror = ThemeLabel("<font color='red'>%s</font>" % _("No database found"))
        layout.addWidget(self.databaseerror)

        self.firmware_widget = widgets.QWidget()
        firmwarelayout = widgets.QHBoxLayout(self.firmware_widget)
        firmwarelayout.setContentsMargins(0, 0, 0, 0)
        self.firmwareinput = widgets.QLineEdit()
        self.firmwareinput.setReadOnly(True)
        firmwarebutton = widgets.QPushButton(_("Browse"))
        firmwaremenu = widgets.QMenu(firmwarebutton)
        firmwaremenu.addAction(_("Folder with DevDiagFirmware.xml")).triggered.connect(
            lambda: self.choose_firmware_folder())
        firmwaremenu.addAction(_("Automatic")).triggered.connect(lambda: self.set_firmware(""))
        firmwarebutton.setMenu(firmwaremenu)
        firmwarebutton.setMinimumWidth(firmwarebutton.sizeHint().width() + 24)
        firmwarelayout.addWidget(widgets.QLabel(_("USB-DIAG3 firmware")))
        firmwarelayout.addWidget(self.firmwareinput)
        firmwarelayout.addWidget(firmwarebutton)
        layout.addWidget(self.firmware_widget)
        self.firmwareerror = ThemeLabel("<font color='red'>%s</font>" % _("No firmware found"))
        layout.addWidget(self.firmwareerror)
        self.firmware_widget.setVisible(self.adapter == "DERLEK")
        self.firmwareerror.setVisible(False)

        speedlayout = widgets.QHBoxLayout()
        self.speedcombo = widgets.QComboBox()
        speedlabel = widgets.QLabel(_("Port speed"))
        speedlayout.addWidget(speedlabel)
        speedlayout.addWidget(self.speedcombo)

        self.speedcombo.addItem(_("Automatic"), 0)
        for s in portSpeeds:
            self.speedcombo.addItem(str(s), s)

        self.set_default_speed(38400)

        layout.addLayout(speedlayout)

        button_layout = widgets.QHBoxLayout()
        button_con = widgets.QPushButton(_("Connected mode"))
        button_dmo = widgets.QPushButton(_("Edition mode"))
        button_elm_chk = widgets.QPushButton(_("ELM benchmark"))

        self.elmchk = button_elm_chk

        wifilayout = widgets.QHBoxLayout()
        wifilabel = widgets.QLabel(_("WiFi port : "))
        self.wifiinput = widgets.QLineEdit()
        self.wifiinput.setText("192.168.0.10:35000")
        wifilayout.addWidget(wifilabel)
        wifilayout.addWidget(self.wifiinput)
        layout.addLayout(wifilayout)

        safetychecklayout = widgets.QHBoxLayout()
        self.safetycheck = widgets.QCheckBox()
        self.safetycheck.setChecked(False)
        safetylabel = widgets.QLabel(_("I acknowledge that improper use may cause damage to my vehicle."))
        safetychecklayout.addWidget(self.safetycheck)
        safetychecklayout.addWidget(safetylabel)
        safetychecklayout.addStretch()
        layout.addLayout(safetychecklayout)

        can2checklayout = widgets.QHBoxLayout()
        self.safetyCAN2check = widgets.QCheckBox()
        self.safetyCAN2check.setChecked(False)
        can2label = widgets.QLabel(_("Enable CAN2"))
        can2checklayout.addWidget(self.safetyCAN2check)
        can2checklayout.addWidget(can2label)
        can2checklayout.addStretch()
        layout.addLayout(can2checklayout)

        darkstylelayout = widgets.QHBoxLayout()
        self.themecombo = widgets.QComboBox()
        for name, text in (("system", _("System Theme")), ("light", _("Light Theme")), ("dark", _("Dark Theme"))):
            self.themecombo.addItem(text, name)
        self.themecombo.setCurrentIndex(max(self.themecombo.findData(options.configuration.get("theme")), 0))
        self.themecombo.currentIndexChanged.connect(
            lambda index: set_theme_style(app, self.themecombo.itemData(index))
        )
        darkstylelayout.addWidget(widgets.QLabel(_("Theme")))
        darkstylelayout.addWidget(self.themecombo)
        darkstylelayout.addStretch()
        layout.addLayout(darkstylelayout)

        socket_timeoutlayout = widgets.QHBoxLayout()
        self.socket_timeoutcheck = widgets.QCheckBox()
        self.socket_timeoutcheck.setChecked(options.configuration.get('socket_timeout', False))
        self.socket_timeoutcheck.stateChanged.connect(set_socket_timeout)
        socket_timeoutlabel = widgets.QLabel(_("WiFi Socket-TimeOut"))
        socket_timeoutlayout.addWidget(self.socket_timeoutcheck)
        socket_timeoutlayout.addWidget(socket_timeoutlabel)
        socket_timeoutlayout.addStretch()
        layout.addLayout(socket_timeoutlayout)

        # DoIP Scan Enable
        doip_scanlayout = widgets.QHBoxLayout()
        self.doip_scancheck = widgets.QCheckBox()
        self.doip_scancheck.setChecked(options.configuration.get('doip_scan', True))
        self.doip_scancheck.stateChanged.connect(
            lambda checked: self.update_doip_scan_realtime(checked)
        )
        doip_scanlabel = widgets.QLabel(_("Enable DoIP Scan"))
        doip_scanlayout.addWidget(self.doip_scancheck)
        doip_scanlayout.addWidget(doip_scanlabel)
        doip_scanlayout.addStretch()
        layout.addLayout(doip_scanlayout)

        # DoIP configuration section
        doip_grouplayout = widgets.QVBoxLayout()
        self.doip_groupbox = widgets.QGroupBox(_("DoIP (Diagnostics over IP) Configuration (Experimental)"))
        self.doip_groupbox.setLayout(doip_grouplayout)
        
        # DoIP Preset Configuration
        doip_presetlayout = widgets.QHBoxLayout()
        doip_presetlabel = widgets.QLabel(_("Device Preset : "))
        self.doip_presetcombo = widgets.QComboBox()
        self.doip_presetcombo.addItem(_("Custom"))
        self.doip_presetcombo.addItem(_("Bosch MTS"))
        self.doip_presetcombo.addItem(_("VXDIAG VCX Nano"))
        self.doip_presetcombo.addItem(_("VAG ODIS"))
        self.doip_presetcombo.addItem(_("JLR DoIP VCI"))
        self.doip_presetcombo.addItem(_("Generic DoIP"))
        
        # Set current preset from saved configuration
        saved_preset = getattr(options, 'doip_preset', 'Custom')
        index = self.doip_presetcombo.findText(saved_preset)
        if index >= 0:
            self.doip_presetcombo.setCurrentIndex(index)
        
        self.doip_presetcombo.activated.connect(self.apply_doip_preset)
        doip_presetlayout.addWidget(doip_presetlabel)
        doip_presetlayout.addWidget(self.doip_presetcombo)
        doip_presetlayout.addStretch()
        doip_grouplayout.addLayout(doip_presetlayout)
        
        # DoIP IP Address configuration
        doip_iplayout = widgets.QHBoxLayout()
        doip_iplabel = widgets.QLabel(_("DoIP Target IP : "))
        self.doip_ipinput = widgets.QLineEdit()
        self.doip_ipinput.setText(getattr(options, 'doip_target_ip', '192.168.0.12'))
        doip_iplayout.addWidget(doip_iplabel)
        doip_iplayout.addWidget(self.doip_ipinput)
        doip_grouplayout.addLayout(doip_iplayout)
        
        # DoIP Port configuration
        doip_portlayout = widgets.QHBoxLayout()
        doip_portlabel = widgets.QLabel(_("DoIP Port : "))
        self.doip_portinput = widgets.QSpinBox()
        self.doip_portinput.setRange(1, 65535)
        self.doip_portinput.setValue(getattr(options, 'doip_target_port', 13400))
        doip_portlayout.addWidget(doip_portlabel)
        doip_portlayout.addWidget(self.doip_portinput)
        doip_portlayout.addStretch()
        doip_grouplayout.addLayout(doip_portlayout)
        
        # DoIP Timeout configuration
        doip_timeoutlayout = widgets.QHBoxLayout()
        doip_timeoutlabel = widgets.QLabel(_("DoIP Timeout (seconds) : "))
        self.doip_timeoutinput = widgets.QSpinBox()
        self.doip_timeoutinput.setRange(1, 60)
        self.doip_timeoutinput.setValue(getattr(options, 'doip_timeout', 5))
        doip_timeoutlayout.addWidget(doip_timeoutlabel)
        doip_timeoutlayout.addWidget(self.doip_timeoutinput)
        doip_timeoutlayout.addStretch()
        doip_grouplayout.addLayout(doip_timeoutlayout)
        
        # DoIP logical address of the tester
        doip_testerlayout = widgets.QHBoxLayout()
        doip_testerlabel = widgets.QLabel(_("DoIP tester logical address (0E00 to 0FFF) : "))
        self.doip_testerinput = widgets.QLineEdit()
        self.doip_testerinput.setValidator(gui.QRegExpValidator(core.QRegExp("0?[eEfF][0-9a-fA-F]{2}"), self))
        self.doip_testerinput.setText(options.configuration.get("doip_tester_address", options.doip_tester_address))
        doip_testerlayout.addWidget(doip_testerlabel)
        doip_testerlayout.addWidget(self.doip_testerinput)
        doip_grouplayout.addLayout(doip_testerlayout)

        # DoIP Vehicle Announcement
        doip_announcelayout = widgets.QHBoxLayout()
        self.doip_announcecheck = widgets.QCheckBox()
        self.doip_announcecheck.setChecked(getattr(options, 'doip_vehicle_announcement', True))
        doip_announcelabel = widgets.QLabel(_("Enable Vehicle Announcement Discovery"))
        doip_announcelayout.addWidget(self.doip_announcecheck)
        doip_announcelayout.addWidget(doip_announcelabel)
        doip_announcelayout.addStretch()
        doip_grouplayout.addLayout(doip_announcelayout)
        
        # DoIP Auto-reconnect
        doip_reconnectlayout = widgets.QHBoxLayout()
        self.doip_reconnectcheck = widgets.QCheckBox()
        self.doip_reconnectcheck.setChecked(getattr(options, 'doip_auto_reconnect', False))
        doip_reconnectlabel = widgets.QLabel(_("Auto-reconnect on connection loss"))
        doip_reconnectlayout.addWidget(self.doip_reconnectcheck)
        doip_reconnectlayout.addWidget(doip_reconnectlabel)
        doip_reconnectlayout.addStretch()
        doip_grouplayout.addLayout(doip_reconnectlayout)
        

        for field in (self.doip_ipinput, self.doip_portinput):
            field.editingFinished.connect(self.doip_address_edited)

        layout.addWidget(self.doip_groupbox)
        self.doip_groupbox.setVisible(bool(options.configuration.get('doip_scan', False)))

        obdlinkspeedlayout = widgets.QHBoxLayout()
        self.obdlinkspeedcombo = widgets.QComboBox()
        obdlinkspeedlabel = widgets.QLabel(_("Change UART speed"))
        obdlinkspeedlayout.addWidget(obdlinkspeedlabel)
        obdlinkspeedlayout.addWidget(self.obdlinkspeedcombo)
        obdlinkspeedlayout.addStretch()
        layout.addLayout(obdlinkspeedlayout)

        layout.addWidget(donationwidget)

        button_layout.addWidget(button_con)
        button_layout.addWidget(button_dmo)
        button_layout.addWidget(button_elm_chk)
        layout.addLayout(button_layout)

        self.logview = ThemeTextEdit()
        layout.addWidget(self.logview)
        self.logview.hide()

        button_con.clicked.connect(self.connectedMode)
        button_dmo.clicked.connect(self.demoMode)
        button_elm_chk.clicked.connect(self.check_elm)

        self._scan_worker = None
        self.timer = core.QTimer()
        self.timer.timeout.connect(self.rescan_ports)
        self.timer.start(2000)
        self.portcount = -1
        self.usb()
        elm.detect_usb_device()  # must run on main thread before any PortScanWorker starts
        self.rescan_ports()
        self.show_database()
        self.show_firmware()

    def continue_from(self, previous):
        """Keep what was chosen in the dialog which this one replaces, in another language."""
        buttons = {"STD_BT": self.btbutton, "STD_WIFI": self.wifibutton, "OBDLINK": self.obdlinkbutton,
                   "ELS27": self.elsbutton, "VLINKER": self.vlinkerbutton, "DERLEK": self.derelekbutton,
                   "VGATE": self.vgatebutton, ADAPTER_J2534: self.j2534button}
        if options.configuration.get("doip_scan", True):
            buttons["DOIP"] = self.doipbutton
        if previous.adapter in buttons:
            buttons[previous.adapter].click()

        if not self._j2534_active():
            # Without waiting for the next scan of the ports
            row = previous.listview.currentRow()
            while previous.listview.count():
                self.listview.addItem(previous.listview.takeItem(0))
            self.listview.setCurrentRow(row)
            self.ports, self.portcount = previous.ports, previous.portcount

        for name in ("speedcombo", "obdlinkspeedcombo", "doip_presetcombo"):
            combo = getattr(self, name)
            combo.blockSignals(True)
            combo.setCurrentIndex(getattr(previous, name).currentIndex())
            combo.blockSignals(False)
        for name in ("wifiinput", "doip_ipinput", "doip_testerinput", "firmwareinput"):
            getattr(self, name).setText(getattr(previous, name).text())
        for name in ("doip_portinput", "doip_timeoutinput"):
            getattr(self, name).setValue(getattr(previous, name).value())
        for name in ("safetycheck", "safetyCAN2check", "doip_announcecheck", "doip_reconnectcheck"):
            getattr(self, name).setChecked(getattr(previous, name).isChecked())
        self.move(previous.pos())

    def show_database(self):
        path = options.configuration.get("database_path", "")
        if path:
            database_missing = findDatabase(path) is None
            if database_missing:
                options.configuration["database_path"] = ""
                options.save_config()
                path = ""
        else:
            # Automatic mode: check if a database exists in any of the search locations.
            database_missing = not (
                os.path.isfile(os.path.join(options.get_config_dir(), "ecu.zip"))
                or os.path.isfile("ecu.zip")
                or os.path.isdir("ecus")
            )
        if database_missing:
            self.databaseinput.setText(_("No database found"))
            self.databaseinput.setStyleSheet("color: red;")
        else:
            self.databaseinput.setText(os.path.normpath(path) if path else _("Automatic"))
            self.databaseinput.setStyleSheet("")
        self.databaseinput.setCursorPosition(0)
        self.databaseinput.setToolTip(self.databaseinput.text())
        self.databaseerror.setVisible(False)
        # The database is not loaded yet, only its version is read
        self.setWindowTitle(get_window_title(get_database_info(getZipVersion(), getXmlVersion())))

    def show_firmware(self):
        path = options.configuration.get("firmware_path", "")
        if path:
            firmware_missing = not os.path.isfile(
                os.path.join(path, "DevDiagFirmware.xml")
            )
            if firmware_missing:
                # The configured folder does not contain DevDiagFirmware.xml:
                # fall back to automatic and show the error in the text box.
                options.configuration["firmware_path"] = ""
                options.save_config()
                path = ""
        else:
            # Automatic mode: check if the file exists in any of the search locations.
            from ddt4all.core.usbdiag.usbdiag_device import (
                FIRMWARE_FILE,
                firmware_folders,
            )
            firmware_missing = not any(
                (folder / FIRMWARE_FILE).is_file() for folder in firmware_folders()
            )
        if firmware_missing:
            self.firmwareinput.setText(_("No firmware found"))
            self.firmwareinput.setStyleSheet("color: red;")
        else:
            self.firmwareinput.setText(os.path.normpath(path) if path else _("Automatic"))
            self.firmwareinput.setStyleSheet("")
        self.firmwareinput.setCursorPosition(0)
        self.firmwareinput.setToolTip(self.firmwareinput.text())
        self.firmwareerror.setVisible(False)

    def _update_firmware_visibility(self):
        """Show the USB-DIAG3 firmware field only when the DERLEK adapter is selected."""
        self.firmware_widget.setVisible(self.adapter == "DERLEK")
        if self.adapter == "DERLEK":
            self.show_firmware()
        else:
            self.firmwareerror.setVisible(False)

    def choose_database_file(self):
        path = widgets.QFileDialog.getOpenFileName(
            self, _("ZIP file (ecu.zip)"), options.configuration.get("database_path", ""), "*.zip")[0]
        if path:
            self.set_database(path)

    def choose_database_folder(self):
        path = widgets.QFileDialog.getExistingDirectory(
            self, _("DDT2000 folder (XML files)"), options.configuration.get("database_path", ""))
        if path:
            self.set_database(path)

    def set_database(self, path):
        """Use the database of this zip file or folder, or the one of the DDT4ALL folder if it is empty."""
        database = findDatabase(path) if path else ""
        if database is None:
            widgets.QMessageBox.warning(self, version.__appname__, _("No ECU database in:\n%s") % os.path.normpath(path))
            return
        options.configuration["database_path"] = database
        options.save_config()
        if options.main_window is None:
            options.set_database_path(database)
        else:
            # The current one is already loaded
            widgets.QMessageBox.information(self, version.__appname__, _("Restart DDT4ALL to use this database."))
        self.show_database()

    def choose_firmware_folder(self):
        path = widgets.QFileDialog.getExistingDirectory(
            self, _("Folder with DevDiagFirmware.xml"), options.configuration.get("firmware_path", ""))
        if path:
            self.set_firmware(path)

    def set_firmware(self, path):
        """Remember the folder that holds DevDiagFirmware.xml for the USB-DIAG3."""
        options.configuration["firmware_path"] = path
        options.save_config()
        self.show_firmware()

    def save_config(self):
        # Save configuration (language is already saved by real-time switching)
        options.configuration["socket_timeout"] = options.socket_timeout

        self.apply_doip_config()
        options.configuration["doip_scan"] = self.doip_scancheck.isChecked()

        options.save_config()
        self.close()  # Just close dialog, don't exit app

    def apply_doip_config(self):
        """Use the DoIP values of the window."""
        values = {
            "doip_target_ip": self.doip_ipinput.text().strip(),
            "doip_target_port": self.doip_portinput.value(),
            "doip_timeout": self.doip_timeoutinput.value(),
            "doip_vehicle_announcement": self.doip_announcecheck.isChecked(),
            "doip_auto_reconnect": self.doip_reconnectcheck.isChecked(),
            "doip_preset": self.doip_presetcombo.currentText(),
        }
        if self.doip_testerinput.hasAcceptableInput():
            values["doip_tester_address"] = self.doip_testerinput.text().upper().zfill(4)
        for name, value in values.items():
            setattr(options, name, value)
            options.configuration[name] = value

    def doip_address_edited(self):
        """Show the vehicle of this address in the list of the ports."""
        if (options.doip_target_ip, options.doip_target_port) != (
                self.doip_ipinput.text().strip(), self.doip_portinput.value()):
            self.apply_doip_config()
            if not self._j2534_active():
                self._force_doip_update()

    def change_language_realtime(self, index):
        """Handle real-time language change from combo box"""
        lang_code = self.langcombo.itemData(index)
        if lang_code != options.configuration["lang"]:

            # Update configuration
            options.configuration["lang"] = lang_code

            # Update environment variable BEFORE saving
            os.environ['LANG'] = options.current_language()

            # Save configuration
            options.save_config()

            # Force reload configuration to apply new language
            options.load_configuration()

            # Reinitialize the global translator with new language BEFORE reload
            global _
            _ = options.translator('ddt4all', lang_code)

            # Close dialog to trigger reload in main loop
            self.mode = 3  # Set mode to 3 to trigger language reload
            self.accept()

    def update_doip_scan_realtime(self, checked):
        """Update DoIP scan configuration in real-time when checkbox changes"""
        # Update the configuration dictionary immediately
        options.configuration["doip_scan"] = bool(checked)
        # Save to config.json immediately
        options.save_config()
        
        # Update DoIP button visibility
        self.doipbutton.setVisible(bool(checked))

        self.doip_groupbox.setVisible(bool(checked))
        
        # Update device list based on scan status
        if checked:
            # Add DoIP device to list
            self._add_doip_device_to_list()
        else:
            # Remove DoIP device from list
            self._remove_doip_device_from_list()
        # Close dialog to trigger reload in main loop
        self.mode = 3  # Set mode to 3 to trigger DoIP reload
        self.accept()

    def _add_doip_device_to_list(self):
        """Add DoIP device to the device list"""
        try:
            # Get current DoIP configuration
            doip_ip = getattr(options, 'doip_target_ip', '192.168.0.12')
            doip_port = getattr(options, 'doip_target_port', 13400)
            
            # Check if DoIP device already exists in list
            itemname = f"{doip_ip}:{doip_port}[DoIP Device - {doip_ip}:{doip_port}]"
            for i in range(self.listview.count()):
                item = self.listview.item(i)
                if item.text() == itemname:
                    return  # Already exists, don't add duplicate
            
            # Add DoIP device to list
            item = widgets.QListWidgetItem(self.listview)
            item.setText(itemname)
            set_item_background(item, 150, 50, 50)  # Dark red for offline
            self.ports[itemname] = (f"{doip_ip}:{doip_port}", f"DoIP Device - {doip_ip}:{doip_port}", "", "offline")
            
            print(_("DoIP device added to list: %(ip)s:%(port)s") % {"ip": doip_ip, "port": doip_port})
        except Exception as e:
            print(_("Error adding DoIP device to list: %s") % e)

    def _remove_doip_device_from_list(self):
        """Remove DoIP device from the device list"""
        try:
            # Find and remove all DoIP devices
            items_to_remove = []
            for i in range(self.listview.count()):
                item = self.listview.item(i)
                item_text = item.text()
                if 'DoIP Device' in item_text:
                    items_to_remove.append(item)
            
            # Remove DoIP devices
            for item in items_to_remove:
                row = self.listview.row(item)
                itemname = item.text()
                if itemname in self.ports:
                    del self.ports[itemname]
                self.listview.takeItem(row)
            
            if items_to_remove:
                print(_("DoIP device removed from list"))
        except Exception as e:
            print(_("Error removing DoIP device from list: %s") % e)

    def check_elm(self):
        """Enhanced ELM connection checker with better error handling"""
        self.elmchk.setEnabled(False)
        self.elmchk.setText(_("Checking..."))
        currentitem = self.listview.currentItem()
        self.logview.show()
        self.logview.clear()
        options.simulation_mode = False
        
        try:
            if self.wifibutton.isChecked():
                port = str(self.wifiinput.text()).strip()
                if not port:
                    self.logview.append(_("Please enter WiFi adapter IP address"))
                    return
                # Validate IP:port format
                if not re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d{1,5}$", port):
                    self.logview.append(_("Invalid WiFi format. Use IP:PORT (e.g., 192.168.0.10:35000)"))
                    return
            else:
                if not currentitem:
                    self.logview.append(_("Please select a serial port"))
                    self.logview.hide()
                    return
                portinfo = currentitem.text()
                if portinfo not in self.ports:
                    self.logview.append(_("Selected port is no longer available"))
                    return
                port = self.ports[portinfo][0]

            speed = self.port_speed(port)
            
            # Show connection attempt
            self.logview.append(_("Attempting connection..."))
            self.logview.append(_("Port: ") + str(port))
            self.logview.append(_("Speed: ") + (str(speed) if self.speedcombo.currentData() else _("Automatic")))
            
            # Process events to update UI
            core.QCoreApplication.processEvents()
            
            if self._j2534_active() or port == USB_DIAG3:
                checker = j2534_checker
            elif self.adapter == "DOIP":
                self.apply_doip_config()
                checker = doip_checker
            else:
                checker = elm.elm_checker
            res = checker(port, speed, self.adapter, self.logview, core.QCoreApplication)
            if not res:
                error_msg = options.get_last_error()
                if error_msg:
                    self.logview.append(_("Connection failed: ") + error_msg)
                else:
                    self.logview.append(_("Connection test failed"))
                    
                # Suggest troubleshooting steps
                self.logview.append("")
                self.logview.append(_("Troubleshooting suggestions:"))
                self.logview.append(_("1. Check device is properly connected"))
                self.logview.append(_("2. Try different baud rates"))
                self.logview.append(_("3. Ensure device drivers are installed"))
                if not self.wifibutton.isChecked():
                    self.logview.append(_("4. Check port permissions (Linux/macOS)"))
            else:
                self.logview.append("")
                self.logview.append(_("Connection test successful!"))
                if self.adapter != "DOIP":
                    self.logview.append(_("Checking port speed:") + " " + str(options.port_speed))
                
        except Exception as e:
            self.logview.append(_("Error during connection test: ") + str(e))
        finally:
            self.elmchk.setText(_("Reset and Recheck"))
            self.elmchk.setEnabled(True)
            
    def rescan_ports(self):
        """Enhanced port rescanning with device identification"""
        if self._j2534_active():
            return
        if self._scan_worker is not None and self._scan_worker.isRunning():
            return
        self._scan_worker = PortScanWorker()
        self._scan_worker.portsFound.connect(self._on_ports_found)
        self._scan_worker.start()

    def _on_ports_found(self, ports):
        if self._j2534_active():
            return
        try:
            if not ports:
                self.listview.clear()
                self.ports = {}
                self.portcount = 0
                return

            # Not only their number: a DoIP vehicle found later has its VIN
            if len(ports) == self.portcount and (
                    {tuple(p[:3]) for p in ports} == {p[:3] for p in self.ports.values()}):
                return

            selected = self.listview.currentItem()
            selected = self.ports.get(selected.text(), (None,))[0] if selected else None
            self.listview.clear()
            self.ports = {}
            self.portcount = len(ports)

            for p in ports:
                if len(p) >= 4:
                    port, desc, hwid, status = p
                elif len(p) >= 3:
                    port, desc, hwid = p
                    status = "unknown"
                else:
                    port, desc = p
                    hwid = ""
                    status = "unknown"

                # Use port description with USB VID:PID if available
                item = widgets.QListWidgetItem(self.listview)
                if hwid and 'USB VID:PID=' in hwid:
                    itemname = f"{port}[{desc}] {hwid}"
                else:
                    itemname = f"{port}[{desc}]"
                item.setText(itemname)
                self.ports[itemname] = (port, desc, hwid, status)
                if port == selected:
                    self.listview.setCurrentItem(item)

                # Highlight potential OBD devices based on description first
                desc_lower = desc.lower()
                is_obd_device = any(keyword in desc_lower for keyword in ['elm327', 'elm', 'obd', 'vlinker', 'obdlink', 'els27', 'doip', 'usb-diag'])
                
                # Set device type with realistic, distinctive colors
                if is_obd_device:
                    if 'doip' in desc_lower:
                        item.setData(32, "doip")  # Qt.UserRole + 1 for device type
                        set_item_background(item, 135, 206, 235)  # Sky blue for DoIP
                    else:
                        item.setData(32, "obd")  # Qt.UserRole + 1 for device type
                        set_item_background(item, 144, 238, 144)  # Light green for OBD
                    font = item.font()
                    font.setBold(True)
                    item.setFont(font)
                elif status == "online":
                    set_item_background(item, 60, 179, 113)  # Medium sea green
                elif status == "offline":
                    set_item_background(item, 205, 92, 92)  # Indian red
                else:
                    set_item_background(item, 192, 192, 192)  # Silver

            # Auto-select first OBD device if available
            if self.listview.count() > 0 and not self.listview.currentItem():
                # Prioritize known OBD devices
                for i in range(self.listview.count()):
                    item = self.listview.item(i)
                    if any(device in item.text().upper() for device in ['ELM', 'OBD', 'VLINKER', 'OBDLINK', 'USB-DIAG']):
                        self.listview.setCurrentItem(item)
                        break
                else:
                    # If no known OBD device, select first item
                    self.listview.setCurrentItem(self.listview.item(0))

        except Exception as e:
            print(_("Error updating port list: %s") % e)

    def set_default_speed(self, speed):
        """Usual speed of the selected adapter, the first one to be tried by the automatic mode."""
        self.default_speed = speed
        self.speedcombo.setCurrentIndex(0)

    def port_speed(self, port):
        """Chosen speed, or the one to begin with: the last one which worked with this adapter on this port."""
        if self.speedcombo.currentData():
            return self.speedcombo.currentData()
        device = "%s_%s" % (DeviceManager.normalize_adapter_type(self.adapter), port)
        return options.configuration.get("device_settings", {}).get(device, {}).get("baudrate", self.default_speed)

    def bt(self):
        self.adapter = "STD_BT"
        self.obdlinkspeedcombo.clear()
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)

        self.set_default_speed(115200)
        self.btbutton.setChecked(True)
        self.wifibutton.setChecked(False)
        self.usbbutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.derelekbutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(True)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        self.firmware_widget.setVisible(self.adapter == "DERLEK")
        self.firmwareerror.setVisible(False)
        # self.elmchk.setEnabled(True)

    def wifi(self):
        self.adapter = "STD_WIFI"
        self.obdlinkspeedcombo.clear()
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)

        self.wifibutton.setChecked(True)
        self.btbutton.setChecked(False)
        self.usbbutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.derelekbutton.setChecked(False)
        self.wifiinput.setEnabled(True)
        self.speedcombo.setEnabled(False)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        self.firmware_widget.setVisible(self.adapter == "DERLEK")
        self.firmwareerror.setVisible(False)
        # self.elmchk.setEnabled(True)

    def usb(self):
        self.adapter = "STD_USB"
        self.obdlinkspeedcombo.clear()
        self.obdlinkspeedcombo.addItem(_("No"))
        self.obdlinkspeedcombo.addItem("57600")
        self.obdlinkspeedcombo.addItem("115200")
        self.obdlinkspeedcombo.addItem("230400")
        # This mode seems to not be supported by all adapters
        self.obdlinkspeedcombo.addItem("500000")
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)

        self.usbbutton.setChecked(True)
        self.set_default_speed(38400)
        self.btbutton.setChecked(False)
        self.wifibutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(True)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        self.firmware_widget.setVisible(self.adapter == "DERLEK")
        self.firmwareerror.setVisible(False)
        # self.elmchk.setEnabled(True)

    def obdlink(self):
        self.adapter = "OBDLINK"
        self.obdlinkspeedcombo.clear()
        self.obdlinkspeedcombo.addItem(_("No"))
        self.obdlinkspeedcombo.addItem("500000")
        self.obdlinkspeedcombo.addItem("1000000")
        self.obdlinkspeedcombo.addItem("2000000")
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)

        self.usbbutton.setChecked(False)
        self.set_default_speed(115200)
        self.btbutton.setChecked(False)
        self.wifibutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(True)
        self.obdlinkbutton.setChecked(True)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        # self.elmchk.setEnabled(False)

    def els(self):
        self.adapter = "ELS27"
        self.obdlinkspeedcombo.clear()
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)

        self.usbbutton.setChecked(False)
        self.set_default_speed(38400)
        self.btbutton.setChecked(False)
        self.wifibutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(True)
        self.elsbutton.setChecked(True)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        # self.elmchk.setEnabled(False)

    def vlinker(self):
        self.adapter = "VLINKER"
        self.obdlinkspeedcombo.clear()
        self.obdlinkspeedcombo.addItem(_("No"))
        self.obdlinkspeedcombo.addItem("57600")
        self.obdlinkspeedcombo.addItem("115200")  # Vlinker can handle moderate speeds
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)
        self.vgatebutton.blockSignals(True)

        self.usbbutton.setChecked(False)
        self.set_default_speed(38400)
        self.btbutton.setChecked(False)
        self.wifibutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.derelekbutton.setChecked(False)
        self.vgatebutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(True)
        self.vlinkerbutton.setChecked(True)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        self.vgatebutton.blockSignals(False)

    def derelek(self):
        self.adapter = "DERLEK"
        self.obdlinkspeedcombo.clear()
        self.obdlinkspeedcombo.addItem(_("No"))
        self.obdlinkspeedcombo.addItem("38400")
        self.obdlinkspeedcombo.addItem("115200")  # DERLEK can handle high speeds (optional)
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)
        self.vgatebutton.blockSignals(True)

        self.usbbutton.setChecked(False)
        self.set_default_speed(38400)
        self.btbutton.setChecked(False)
        self.wifibutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.vgatebutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(True)
        self.derelekbutton.setChecked(True)
        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        self.vgatebutton.blockSignals(False)

    def vgate(self):
        self.adapter = "VGATE"
        self.obdlinkspeedcombo.clear()
        self.obdlinkspeedcombo.addItem(_("No"))
        self.obdlinkspeedcombo.addItem("115200")
        self.obdlinkspeedcombo.addItem("230400")
        self.obdlinkspeedcombo.addItem("500000")
        self.obdlinkspeedcombo.addItem("1000000")  # VGate can handle very high speeds

        # Display STPX support information
        self.logview.append(_("VGate iCar Pro selected - Enhanced STN/STPX support enabled"))
        self.logview.append(_("Long command support and high-speed communication available"))

        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)

        self.usbbutton.setChecked(False)
        self.set_default_speed(115200)
        self.btbutton.setChecked(False)
        self.wifibutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.derelekbutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(True)
        self.vgatebutton.setChecked(True)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        # self.elmchk.setEnabled(False)

    def apply_doip_preset(self, index):
        """Apply DoIP device preset configurations"""
        # Prevent multiple rapid calls
        if hasattr(self, '_last_preset_time') and time.time() - self._last_preset_time < 1.0:
            return
        
        self._last_preset_time = time.time()
        
        preset_name = self.doip_presetcombo.itemText(index)
        
        presets = {
            _("Bosch MTS"): {
                "ip": "192.168.0.100",
                "port": 13400,
                "timeout": 10,
                "announcement": True,
                "auto_reconnect": True
            },
            _("VXDIAG VCX Nano"): {
                "ip": "192.168.0.200",
                "port": 13400,
                "timeout": 8,
                "announcement": True,
                "auto_reconnect": False
            },
            _("VAG ODIS"): {
                "ip": "192.168.0.10",
                "port": 13400,
                "timeout": 5,
                "announcement": True,
                "auto_reconnect": True
            },
            _("JLR DoIP VCI"): {
                "ip": "192.168.0.50",
                "port": 13400,
                "timeout": 7,
                "announcement": True,
                "auto_reconnect": True
            },
            _("Generic DoIP"): {
                "ip": "192.168.0.12",
                "port": 13400,
                "timeout": 5,
                "announcement": True,
                "auto_reconnect": False
            }
        }
        
        if preset_name in presets:
            preset = presets[preset_name]
            
            # Update GUI fields
            self.doip_ipinput.setText(preset["ip"])
            self.doip_portinput.setValue(preset["port"])
            self.doip_timeoutinput.setValue(preset["timeout"])
            self.doip_announcecheck.setChecked(preset["announcement"])
            self.doip_reconnectcheck.setChecked(preset["auto_reconnect"])
            
            # Check if the IP actually changed BEFORE updating options
            current_ip = getattr(options, 'doip_target_ip', '192.168.0.12')
            ip_changed = current_ip != preset['ip']
            
            # Update options module variables
            options.doip_target_ip = preset["ip"]
            options.doip_target_port = preset["port"]
            options.doip_timeout = preset["timeout"]
            options.doip_vehicle_announcement = preset["announcement"]
            options.doip_auto_reconnect = preset["auto_reconnect"]
            options.doip_preset = preset_name
            
            # Update configuration dictionary
            options.configuration["doip_target_ip"] = preset["ip"]
            options.configuration["doip_target_port"] = preset["port"]
            options.configuration["doip_timeout"] = preset["timeout"]
            options.configuration["doip_vehicle_announcement"] = preset["announcement"]
            options.configuration["doip_auto_reconnect"] = preset["auto_reconnect"]
            options.configuration["doip_preset"] = preset_name
            
            # Save configuration automatically
            options.save_config()
            
            # Reload device list to reflect new DoIP configuration
            # Use robust DoIP-only mode to prevent all crashes
            try:
                if ip_changed:
                    # Use QTimer to delay the update and prevent crashes
                    core.QTimer.singleShot(300, self._force_doip_update)
                    print(_("DoIP preset applied: %(name)s -> %(ip)s") % {"name": preset_name, "ip": preset['ip']})
                else:
                    print(_("DoIP preset applied: %(name)s (IP unchanged)") % {"name": preset_name})
            except Exception as e:
                print(_("Error preparing DoIP update: %s") % e)
            
            # Log the preset application
            self.logview.append(_("Applied %s preset:") % preset_name)
            self.logview.append(_("  IP: %s") % preset['ip'])
            self.logview.append(_("  Port: %s") % preset['port'])
            self.logview.append(_("  Timeout: %ss") % preset['timeout'])
            self.logview.append(_("  Configuration saved and device list reloaded"))

    def _force_doip_update(self):
        """Force DoIP update bypassing all problematic operations"""
        try:
            # Get current DoIP configuration
            doip_ip = getattr(options, 'doip_target_ip', '192.168.0.12')
            doip_port = getattr(options, 'doip_target_port', 13400)
            doip_scan_enabled = options.configuration.get('doip_scan', True)
            
            # Clear the device list completely - no rescan_ports()
            self.listview.clear()
            self.ports = {}
            self.portcount = 0
            
            # Add DoIP device only if scan is enabled
            if doip_scan_enabled:
                item = widgets.QListWidgetItem(self.listview)
                itemname = f"{doip_ip}:{doip_port}[DoIP Device - {doip_ip}:{doip_port}]"
                item.setText(itemname)
                set_item_background(item, 150, 50, 50)  # Dark red for offline
                self.ports[itemname] = (f"{doip_ip}:{doip_port}", f"DoIP Device - {doip_ip}:{doip_port}", "", "offline")
            
        except Exception as e:
            print(_("Error in force DoIP update: %s") % e)

    def doip(self):
        self.adapter = "DOIP"
        self.obdlinkspeedcombo.clear()
        self.obdlinkspeedcombo.addItem(_("N/A"))  # DoIP doesn't use UART speeds
        
        # Display DoIP support information
        self.logview.append(_("DoIP (Diagnostics over IP) selected"))
        self.logview.append(_("Ethernet-based diagnostic communication"))
        self.logview.append(_("Select an ISO 13400 DoIP entity by its IP address"))
        
        self.wifibutton.blockSignals(True)
        self.btbutton.blockSignals(True)
        self.usbbutton.blockSignals(True)
        self.obdlinkbutton.blockSignals(True)
        self.elsbutton.blockSignals(True)
        self.vlinkerbutton.blockSignals(True)
        self.derelekbutton.blockSignals(True)
        self.vgatebutton.blockSignals(True)

        self.usbbutton.setChecked(False)
        self.btbutton.setChecked(False)
        self.wifibutton.setChecked(False)
        self.obdlinkbutton.setChecked(False)
        self.elsbutton.setChecked(False)
        self.vlinkerbutton.setChecked(False)
        self.vgatebutton.setChecked(False)
        self.wifiinput.setEnabled(False)
        self.speedcombo.setEnabled(False)  # DoIP doesn't use serial port speeds
        self.doipbutton.setChecked(True)

        self.wifibutton.blockSignals(False)
        self.btbutton.blockSignals(False)
        self.usbbutton.blockSignals(False)
        self.obdlinkbutton.blockSignals(False)
        self.elsbutton.blockSignals(False)
        self.vlinkerbutton.blockSignals(False)
        self.derelekbutton.blockSignals(False)
        self.vgatebutton.blockSignals(False)
        # self.elmchk.setEnabled(False)

    def showEvent(self, event):
        # Also when it is shown again after a failed connection
        self.timer.start()
        super().showEvent(event)

    def done(self, result):
        self.timer.stop()
        if self._scan_worker is not None and self._scan_worker.isRunning():
            self._scan_worker.wait()
        super().done(result)

    def connectedMode(self):
        self.apply_doip_config()
        self.securitycheck = self.safetycheck.isChecked()
        self.CAN2 = self.safetyCAN2check.isChecked()
        if not self.securitycheck:
            msgbox = widgets.QMessageBox()
            appIcon = gui.QIcon(ICON_OBD)
            msgbox.setWindowIcon(appIcon)
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Warning)
            msgbox.setText(_("You must check the recommandations"))
            msgbox.exec_()
            return

        if self.wifibutton.isChecked():
            options.simulation_mode = False
            self.port = str(self.wifiinput.text())
            self.selectedportspeed = self.port_speed(self.port)
            self.mode = 1
            self.done(True)
        else:
            currentitem = self.listview.currentItem()
            if currentitem:
                options.simulation_mode = False
                portinfo = currentitem.text()
                port_data = self.ports[portinfo]
                self.port = port_data[0]
                self.selectedportspeed = self.port_speed(self.port)
                options.port_name = port_data[1]
                self.mode = 1
                self.raise_port_speed = self.obdlinkspeedcombo.currentText()
                self.done(True)
            else:
                msgbox = widgets.QMessageBox()
                appIcon = gui.QIcon(ICON_OBD)
                msgbox.setWindowIcon(appIcon)
                msgbox.setWindowTitle(version.__appname__)
                msgbox.setIcon(widgets.QMessageBox.Warning)
                msgbox.setText(_("Please select a communication port"))
                msgbox.exec_()

    def demoMode(self):
        self.securitycheck = self.safetycheck.isChecked()
        self.CAN2 = self.safetyCAN2check.isChecked()
        self.port = 'DUMMY'
        self.mode = 2
        options.report_data = False
        options.simulation_mode = True
        self.done(True)
