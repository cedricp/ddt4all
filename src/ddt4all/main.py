import codecs
import json
import os
from pathlib import Path
import signal
import sys

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

from ddt4all.cli.cli_args_parser import build_parser
import ddt4all.core.ecu.ecu_database as ecu_db
import ddt4all.core.elm.elm as elm
from ddt4all.core.doip.doip_devices import DoIPDevice
from ddt4all.core.j2534.j2534_device import J2534Device
from ddt4all.core.usbdiag import usbdiag_device
from ddt4all.file_manager import (
    get_config_dir,
    get_json_dir,
    get_logs_dir,
    get_projects_path,
)
import ddt4all.generated.resources_rc  # noqa: F401
import ddt4all.options as options
from ddt4all.ui.main_window.main_widget import MainWidget
from ddt4all.ui.main_window.main_window_options import MainWindowOptions
from ddt4all.ui.main_window.utils import (
    ButtonTranslator,
    set_socket_timeout,
    set_theme_style
)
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

BASE_DIR = Path(__file__).resolve().parent
icons_base_dir = BASE_DIR / "resources" / "icons"

# remove Warning: Ignoring XDG_SESSION_TYPE=wayland on Gnome. Use QT_QPA_PLATFORM=wayland to run on Wayland anyway 
if sys.platform[:3] == "lin":
    os.environ["XDG_SESSION_TYPE"] = "xcb"


def load_this():
    try:
        with open(get_projects_path(), "r", encoding="UTF-8") as f:
            vehicles_loc = json.loads(f.read())
        ecu_db.set_vehicle_addressing(vehicles_loc["projects"]["All"])
        elm.snat = vehicles_loc["projects"]["All"]["snat"]
        elm.snat_ext = vehicles_loc["projects"]["All"]["snat_ext"]
        elm.dnat = vehicles_loc["projects"]["All"]["dnat"]
        elm.dnat_ext = vehicles_loc["projects"]["All"]["dnat_ext"]
        return vehicles_loc
    except (FileNotFoundError, json.JSONDecodeError, KeyError) as e:
        print(_("resources/projects.json not found or invalid.") + " " + _("Error: ") + str(e))
        exit(-1) # TODO raise ?


def quit_on_ctrl_c(app):
    """Close the application on Ctrl+C in the terminal: the KeyboardInterrupt in a Qt slot made it crash

    Keep the returned timer: Python only handles the signals when some of its code runs
    """
    def close(*args):
        # A second Ctrl+C stops it at once
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        core.QTimer.singleShot(0, app.closeAllWindows)

    signal.signal(signal.SIGINT, close)
    timer = core.QTimer()
    timer.timeout.connect(lambda: None)
    timer.start(250)
    return timer


def main(argv=None) -> int:

    parser = build_parser()
    args = parser.parse_args()

    # If subcommand : run then exit
    if hasattr(args, "handler"):
        result = args.handler(args)
        # Potential return code propagation
        raise SystemExit(result if isinstance(result, int) else 0)

    # For InnoSetup version.h auto generator
    if os.path.isdir('setup_tools/inno-win-setup'):
        try:
            with open("setup_tools/inno-win-setup/version.h", "w", encoding="UTF-8") as f:
                f.write(f'#define __appname__ "{version.__appname__}"\n')
                f.write(f'#define __author__ "{version.__author__}"\n')
                f.write(f'#define __copyright__ "{version.__copyright__}"\n')
                f.write(f'#define __version__ "{version.__version__}"\n')
                f.write(f'#define __email__ "{version.__email__}"\n')
                f.write(f'#define __codename__ "{version.__codename__}"\n')
                f.write(f'#define __status__ "{version.__status__}"\n')
                f.write(f'#define __ecu_version__ "{version.__ecu_version__}"')
        except (OSError, IOError) as e:
            print(_("Warning: Could not write version.h: %s") % e)

    try:
        sys.stdout = open(sys.stdout.fileno(), mode='w', encoding='utf8', buffering=1)
    except (OSError, ValueError):
        sys.stdout = codecs.getwriter('utf8')(sys.stdout)


    vehicles = load_this()

    options.simulation_mode = True
    options.socket_timeout = False

    app = widgets.QApplication(sys.argv)
    # For the windows which do not set their own one
    app.setWindowIcon(gui.QIcon(":icons/obd.png"))
    button_translator = ButtonTranslator()
    app.installTranslator(button_translator)
    ctrl_c_timer = quit_on_ctrl_c(app)  # noqa: F841

    try:
        with open(get_config_dir() / "config.json", "r", encoding="UTF-8") as f:
            configuration = json.loads(f.read())
        set_theme_style(app, configuration.get("theme", "system"))
        set_socket_timeout(1 if configuration.get("socket_timeout") else 0)
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        set_theme_style(app, "system")

    if os.name != "nt":
        # Same drawing on Linux and macOS: the native style of macOS ignores parts of the style sheets
        app.setStyle("Fusion")

    options.set_database_path(options.configuration.get("database_path", ""))
    if options.xml_database and os.path.exists(options.ecus_dir + '/eculist.xml'):
        print(_("Using custom DDT database"))

    Path(get_json_dir()).mkdir(parents=True, exist_ok=True)
    Path(get_logs_dir()).mkdir(parents=True, exist_ok=True)

    pc = MainWindowOptions(app)
    nok = True
    while nok:
        pcres = pc.exec_()

        if pc.mode == 0 or pcres == widgets.QDialog.Rejected:
            return 0
        # Mode 3: Language/DoIP change - reload dialog without exiting
        if pc.mode == 3:
            previous, pc = pc, MainWindowOptions(app)
            pc.continue_from(previous)
            continue

        options.opt_can2 = pc.CAN2

        if pc.mode == 1:
            options.promode = False
            options.simulation_mode = False
        if pc.mode == 2:
            options.promode = False
            options.simulation_mode = True
            break

        options.port = str(pc.port)
        port_speed = pc.selectedportspeed

        if not options.port:
            msgbox = widgets.QMessageBox()
            msgbox.setWindowIcon(gui.QIcon(":icons/obd.png"))
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Warning)
            msgbox.setText(_("No COM port selected"))
            msgbox.exec_()
            continue

        if options.port == usbdiag_device.PORT:
            options.elm = usbdiag_device.UsbDiag3Device(options.port, port_speed, pc.adapter)
        elif pc.adapter.upper() == "DOIP":
            try:
                target_ip, target_port = options.port.rsplit(":", 1)
                options.elm = DoIPDevice(target_ip, target_port)
                options.elm_failed = not options.elm.connect()
                if options.elm_failed:
                    options.last_error = options.elm.last_error
            except (ValueError, OSError) as exc:
                options.elm_failed = True
                options.last_error = str(exc)
        elif pc.adapter.upper() == "J2534":
            print(_("Opening J2534 device %s...") % options.port)
            options.elm = J2534Device(options.port, port_speed, pc.adapter)
        else:
            print(_("Initializing ELM with speed %i...") % port_speed)
            options.elm = elm.ELM(options.port, port_speed, pc.adapter, pc.raise_port_speed)

        if options.elm_failed:
            pc.show()
            last_error = options.get_last_error()  # reading it clears it: call only once
            pc.logview.append(last_error)
            msgbox = widgets.QMessageBox()
            msgbox.setWindowIcon(gui.QIcon(":icons/obd.png"))
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Critical)
            if options.port == usbdiag_device.PORT:
                msgbox.setText(last_error)
            elif pc.adapter.upper() == "DOIP":
                msgbox.setText(_("DoIP connection failed: ") + last_error)
            elif pc.adapter.upper() == "J2534":
                msgbox.setText(_("J2534 connection failed: ") + last_error)
            else:
                msgbox.setText(_("No ELM327 or OBDLINK-SX detected on COM port ") + options.port)
            msgbox.exec_()
        else:
            nok = False

    w = MainWidget(app, vehicles)
    options.main_window = w
    w.show()
    app.exec_()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())