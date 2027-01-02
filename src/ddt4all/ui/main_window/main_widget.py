import datetime
from importlib import import_module
import json
import os
from pkgutil import iter_modules
import sys
from pathlib import Path

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

import ddt4all.options as options
import ddt4all.plugins as plugins_package
from ddt4all.core.ecu.ecu_database import getXmlVersion, getZipVersion
from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.core.ecu.ecu_scanner import EcuScanner
from ddt4all.core.parameters.helpers import zipConvertXML
from ddt4all.file_manager import (
    get_dir,
    get_logs_dir,
    get_vehicles_dir
)
from ddt4all.ui.data_editor.button_editor import ButtonEditor
from ddt4all.ui.data_editor.request_editor import RequestEditor
from ddt4all.ui.data_editor.ecu_param_editor import EcuParamEditor
from ddt4all.ui.data_editor.data_editor import DataEditor
from ddt4all.ui.main_window.ecu_finder import EcuFinder
from ddt4all.ui.main_window.ecu_list import EcuList
from ddt4all.ui.main_window.icons_paths import (
    ICON_OBD,
    ICON_DTC,
    ICON_LOG,
    ICON_EXPERT,
    ICON_EXPERT_B,
    ICON_AUTOREFRESH,
    ICON_AUTOREFRESH_B,
    ICON_REFRESH,
    ICON_HEX,
    ICON_COMMAND,
    ICON_FLOWCONTROL,
)
from ddt4all.ui.main_window.main_window_options import MainWindowOptions
from ddt4all.ui.main_window.utils import (
    is_configured_language,
    languages,
    get_database_info,
    get_vehicles_warning,
    get_window_title,
    isWritable,
    set_theme_style
)
from ddt4all.ui.parameters.param_widget import ParamWidget
from ddt4all.ui.theme import ThemeTextEdit, color, notifier
from ddt4all.ui.sniffer.sniffer import Sniffer
from ddt4all.ui.utils import ElidedLabel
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

class ScreenArea(widgets.QScrollArea):
    """Shows the screen of the ECU, which follows its size: window resized, panel moved or closed..."""

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self.widget(), 'fit_width'):
            self.widget().fit_width()


class MainWidget(widgets.QMainWindow):
    def __init__(self, app, vehicles, parent=None, previous=None):
        """previous: window to replace, in another language. This one continues where it was."""
        super(MainWidget, self).__init__(parent)
        self.replaced = False
        self.scanning = False
        self.next_language = None  # chosen during a scan, used after it
        current_tab = previous.tabbedview.currentIndex() if previous else 1
        self.setIcon()
        if previous:
            self.screenlogfile = previous.screenlogfile
        elif not options.simulation_mode:
            Path(get_logs_dir()).mkdir(parents=True, exist_ok=True)
            self.screenlogfile = open(os.path.join(get_logs_dir() / "screens.txt"), "at", encoding="utf-8")
        else:
            self.screenlogfile = None

        self.app = app
        self.vehicles = vehicles
        self.plugins = {}
        self.carlist_sort_mode = "code"  # Default sorting by project code
        options.main_window = self  # Set reference for language switching
        self.ecu_scan = previous.ecu_scan if previous else EcuScanner()
        self.ecu_scan.qapp = app
        if not previous:
            options.socket_timeout = False
        options.ecu_scanner = self.ecu_scan
        if not previous:
            print(_("%d loaded ECUs in database.") % self.ecu_scan.getNumEcuDb())
        database = self.ecu_scan.ecu_database
        self.database_info = get_database_info(database.zip_version, database.xml_version)
        if self.database_info and not previous:
            print(self.database_info)
        self.setWindowTitle(get_window_title(self.database_info))
        if self.ecu_scan.getNumEcuDb() == 0:
            msgbox = widgets.QMessageBox()
            appIcon = gui.QIcon(ICON_OBD)
            msgbox.setWindowIcon(appIcon)
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Warning)
            msgbox.setText(_("No ECU database is installed"))
            msgbox.setInformativeText(_("Download the ECU database separately and copy the file (`ecu.zip` or the original DDT2000 XML database (`DDT2000DATA`)) to:\n%s\n(or in MacOs in (`~/Library/Application Support/ddt4all/`)\n\nRestart DDT4ALL after installing or updating the database.") % str(get_dir(".")))
            msgbox.exec_()
            exit(0)

        self.paramview = None
        
        # Initialize documentation view based on WebEngine availability
        if HAS_WEBENGINE and previous:
            self.docview = previous.docview
        elif HAS_WEBENGINE:
            self.docview = webkitwidgets.QWebEngineView()
            self.docview.load(core.QUrl("https://github.com/cedricp/ddt4all/wiki"))
            
            # Configure WebEngine settings for optimal GitHub wiki experience
            settings = self.docview.settings()
            settings.setAttribute(webkitwidgets.QWebEngineSettings.JavascriptEnabled, False)  # Disabled to prevent compatibility errors
            settings.setAttribute(webkitwidgets.QWebEngineSettings.AutoLoadImages, True)     # Better visual experience
            settings.setAttribute(webkitwidgets.QWebEngineSettings.PluginsEnabled, False)    # Security: disable plugins
            settings.setAttribute(webkitwidgets.QWebEngineSettings.LocalStorageEnabled, False)  # Security: no local storage
            settings.setAttribute(webkitwidgets.QWebEngineSettings.LocalContentCanAccessRemoteUrls, False)  # Security
        else:
            # Fallback to basic text widget for documentation
            self.docview = widgets.QTextEdit()
            self.docview.setReadOnly(True)
            self.docview.setHtml(f"""
            <h2>{_("DDT4All Documentation")}</h2>
            <p><strong>{_("WebEngine not available.")}</strong> {_("For full documentation with web browsing capability, install PyQtWebEngine:")}</p>
            <pre>pip install PyQtWebEngine</pre>
            <p>{_("Visit the online documentation at:")} <br>
            <a href="https://github.com/cedricp/ddt4all/wiki">https://github.com/cedricp/ddt4all/wiki</a></p>
            <p>{_("This basic view will still show ECU documentation when available.")}</p>
            """)

        self.screennames = []

        self.statusbar_widget = widgets.QStatusBar()
        self.setStatusBar(self.statusbar_widget)

        self.connectedstatus = widgets.QLabel()
        self.connectedstatus.setAlignment(core.Qt.AlignHCenter | core.Qt.AlignVCenter)
        self.protocolstatus = ElidedLabel()
        self.progressstatus = widgets.QProgressBar()
        self.infostatus = ElidedLabel()

        # ElidedLabel: some languages need more width than a small screen has
        self.connectedstatus.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)
        
        self.protocolstatus.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)
        
        self.progressstatus.setMinimumWidth(100)
        self.progressstatus.setMaximumHeight(20)
        self.progressstatus.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)
        
        self.infostatus.setSizePolicy(widgets.QSizePolicy.Expanding, widgets.QSizePolicy.Fixed)

        self.refreshtimebox = widgets.QSpinBox()
        self.refreshtimebox.setRange(5, 2000)
        self.refreshtimebox.setValue(options.refreshrate)
        self.refreshtimebox.setSingleStep(100)
        self.refreshtimebox.setMinimumWidth(60)
        self.refreshtimebox.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)
        self.refreshtimebox.valueChanged.connect(self.changeRefreshTime)
        refrestimelabel = ElidedLabel(_("Refresh rate (ms):"))
        refrestimelabel.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)

        self.cantimeout = widgets.QSpinBox()
        self.cantimeout.setRange(0, 1000)
        self.cantimeout.setSingleStep(200)
        self.cantimeout.setValue(options.cantimeout)
        self.cantimeout.setMinimumWidth(60)
        self.cantimeout.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)
        self.cantimeout.valueChanged.connect(self.changeCanTimeout)
        cantimeoutlabel = ElidedLabel(_("Can timeout (ms) [0:AUTO] :"))
        cantimeoutlabel.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)

        self.statusbar_widget.addWidget(self.connectedstatus)
        self.statusbar_widget.addWidget(self.protocolstatus)
        self.statusbar_widget.addWidget(self.progressstatus)
        self.statusbar_widget.addWidget(refrestimelabel)
        self.statusbar_widget.addWidget(self.refreshtimebox)
        self.statusbar_widget.addWidget(cantimeoutlabel)
        self.statusbar_widget.addWidget(self.cantimeout)
        self.statusbar_widget.addWidget(self.infostatus)

        self.tabbedview = widgets.QTabWidget()
        self.setCentralWidget(self.tabbedview)

        self.scrollview = ScreenArea()
        self.scrollview.setWidgetResizable(False)
        self.scrollview.setHorizontalScrollBarPolicy(core.Qt.ScrollBarAsNeeded)
        self.scrollview.setVerticalScrollBarPolicy(core.Qt.ScrollBarAsNeeded)

        self.snifferview = previous.snifferview if previous else Sniffer()

        self.tabbedview.addTab(self.docview, _("Documentation"))
        self.tabbedview.addTab(self.scrollview, _("Screen"))
        self.tabbedview.addTab(self.snifferview, _("CAN Sniffer"))

        if options.simulation_mode:
            self.buttonEditor = ButtonEditor()
            self.requesteditor = RequestEditor()
            self.dataitemeditor = DataEditor()
            self.ecuparameditor = EcuParamEditor()
            for editor, title in ((self.requesteditor, _("Requests")), (self.dataitemeditor, _("Data")),
                                  (self.buttonEditor, _("Buttons")), (self.ecuparameditor, _("Ecu parameters"))):
                # With scroll bars in a small window, instead of a limit to its size
                area = widgets.QScrollArea()
                area.setFrameShape(widgets.QFrame.NoFrame)
                area.setWidgetResizable(True)
                area.setWidget(editor)
                self.tabbedview.addTab(area, title)

        screen_widget = widgets.QWidget()
        self.treedock_widget = widgets.QDockWidget(self)
        self.treedock_widget.setWindowTitle(_("Screen Window"))
        self.treedock_widget.setWidget(screen_widget)
        self.treeview_params = widgets.QTreeWidget()
        self.treeview_params.setSortingEnabled(True)
        self.treeview_params.sortByColumn(0, core.Qt.AscendingOrder)

        treedock_layout = widgets.QVBoxLayout()
        treedock_layout.addWidget(self.treeview_params)
        screen_widget.setLayout(treedock_layout)
        self.treeview_params.setHeaderLabels([_("Screens")])
        self.treeview_params.clicked.connect(self.changeScreen)

        self.treedock_logs = widgets.QDockWidget(self)
        self.treedock_logs.setWindowTitle(_("Logs Window"))
        self.logview = ThemeTextEdit()
        self.logview.setReadOnly(True)
        if self.database_info:
            self.logview.append(self.database_info)
            warning = get_vehicles_warning(vehicles, database.zip_version, database.xml_version)
            if warning:
                self.logview.append(warning)
        self.treedock_logs.setWidget(self.logview)

        self.treedock_ecu = widgets.QDockWidget(self)
        self.treedock_ecu.setWindowTitle(_("Ecu Window"))
        self.treeview_ecu = widgets.QListWidget(self.treedock_ecu)
        self.treedock_ecu.setWidget(self.treeview_ecu)
        self.treeview_ecu.clicked.connect(self.changeECU)
        
        self.ecunamemap = {}

        if previous:
            # Filling it again with all the ECUs is slow
            self.eculistwidget = previous.eculistwidget
            self.eculistwidget.treeview_ecu = self.treeview_ecu
            self.eculistwidget.translate()
        else:
            self.eculistwidget = EcuList(self.ecu_scan, self.treeview_ecu, self.vehicles)
        self.treeview_eculist = widgets.QDockWidget(self)
        self.treeview_eculist.setWindowTitle(_("Ecu List Window"))
        self.treeview_eculist.setWidget(self.eculistwidget)

        self.addDockWidget(core.Qt.LeftDockWidgetArea, self.treeview_eculist)
        self.addDockWidget(core.Qt.LeftDockWidgetArea, self.treedock_ecu)
        self.addDockWidget(core.Qt.LeftDockWidgetArea, self.treedock_widget)
        self.addDockWidget(core.Qt.BottomDockWidgetArea, self.treedock_logs)

        self.toolbar = self.addToolBar(_("ToolBar"))
        self.toolbar.setContextMenuPolicy(core.Qt.PreventContextMenu)

        self.diagaction = widgets.QAction(gui.QIcon(ICON_DTC), _("Read DTC"), self)
        self.diagaction.triggered.connect(self.readDtc)
        self.diagaction.setEnabled(False)

        self.log = widgets.QAction(gui.QIcon(ICON_LOG), _("Full log"), self)
        self.log.setCheckable(True)
        self.log.setChecked(options.log_all)
        self.log.triggered.connect(self.changeLogMode)
        self.expert = widgets.QAction(_("Expert mode (enable writing)"), self)
        self.expert.setCheckable(True)
        self.expert.setChecked(options.promode)
        self.expert.triggered.connect(self.changeUserMode)

        self.autorefresh = widgets.QAction(_("Auto refresh"), self)
        self.autorefresh.setCheckable(True)
        self.autorefresh.setChecked(options.auto_refresh)
        self.autorefresh.triggered.connect(self.changeAutorefresh)

        self.refresh = widgets.QAction(gui.QIcon(ICON_REFRESH), _("Refresh (one shot)"), self)
        self.refresh.triggered.connect(self.refreshParams)
        self.refresh.setEnabled(not options.auto_refresh)

        self.hexinput = widgets.QAction(gui.QIcon(ICON_HEX), _("Manual command"), self)
        self.hexinput.triggered.connect(self.hexeditor)
        self.hexinput.setEnabled(False)

        self.cominput = widgets.QAction(gui.QIcon(ICON_COMMAND), _("Manual request"), self)
        self.cominput.triggered.connect(self.command_editor)
        self.cominput.setEnabled(False)

        self.fctrigger = widgets.QAction(gui.QIcon(ICON_FLOWCONTROL), _("Software flow control"), self)
        self.fctrigger.setCheckable(True)
        self.fctrigger.triggered.connect(self.flow_control)

        self.canlinecombo = widgets.QComboBox()
        self.canlinecombo.setMinimumWidth(120)
        self.canlinecombo.setSizePolicy(widgets.QSizePolicy.Preferred, widgets.QSizePolicy.Fixed)

        self.sdsready = False
        self.sdscombo = widgets.QComboBox()
        self.sdscombo.setMinimumWidth(250)
        self.sdscombo.setSizePolicy(widgets.QSizePolicy.Expanding, widgets.QSizePolicy.Fixed)
        self.sdscombo.currentIndexChanged.connect(self.changeSds)
        self.sdscombo.setEnabled(False)

        self.zoominbutton = widgets.QPushButton(_("Zoom In"))
        self.zoomoutbutton = widgets.QPushButton(_("Zoom Out"))
        self.zoominbutton.clicked.connect(self.zoomin)
        self.zoomoutbutton.clicked.connect(self.zoomout)
        self.fitbutton = widgets.QPushButton(_("Fit to window"))
        self.fitbutton.setCheckable(True)
        self.fitbutton.setChecked(previous.fitbutton.isChecked() if previous else True)
        self.fitbutton.clicked.connect(self.fit_to_window)

        self.toolbar.addSeparator()
        self.toolbar.addAction(self.log)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.expert)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.autorefresh)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.refresh)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.diagaction)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.hexinput)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.cominput)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.fctrigger)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(self.canlinecombo)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(self.sdscombo)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(self.zoominbutton)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(self.zoomoutbutton)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(self.fitbutton)

        if options.simulation_mode:
            self.ui_edit_button = widgets.QPushButton(_("UI Edit"))
            self.ui_edit_button.setCheckable(True)
            self.toolbar.addSeparator()
            self.toolbar.addWidget(self.ui_edit_button)
            self.ui_edit_button.clicked.connect(self.toggle_edit)

        # Lists of ECUs saved by the user, the folder is created along with the first one
        ecu_files = []
        for filename in os.listdir(get_vehicles_dir()) if os.path.isdir(get_vehicles_dir()) else []:
            basename, ext = os.path.splitext(filename)
            if ext == '.ecu':
                ecu_files.append(basename)

        menu = self.menuBar()

        diagmenu = menu.addMenu(_("File"))
        xmlopenaction = diagmenu.addAction(_("Open XML"))
        saveecuaction = diagmenu.addAction(_("Save current ECU"))
        saverecordaction = diagmenu.addAction(_("Save last record"))
        savevehicleaction = diagmenu.addAction(_("Save ECU list"))
        savevehicleaction.triggered.connect(self.saveEcus)
        saveecuaction.triggered.connect(self.saveEcu)
        saverecordaction.triggered.connect(self.saveRecord)
        xmlopenaction.triggered.connect(self.openxml)
        diagmenu.addSeparator()
        closeAllThis = diagmenu.addAction(_("Exit"))
        closeAllThis.triggered.connect(self.exit_all)
        diagmenu.addSeparator()

        for ecuf in ecu_files:
            ecuaction = diagmenu.addAction(ecuf)
            ecuaction.triggered.connect(lambda state, a=ecuf: self.loadEcu(a))

        # Tools menu
        tools_menu = menu.addMenu(_("Tools"))
        identecu = tools_menu.addAction(_("Identify ECU"))
        identecu.triggered.connect(self.identEcu)
        newecuction = tools_menu.addAction(_("Create New ECU"))
        newecuction.triggered.connect(self.newEcu)
        # Only show Zip database if there is no zip file (XML database)
        if options.xml_database and not os.path.exists(options.zip_file):
            zipdbaction = tools_menu.addAction(_("Zip database"))
            zipdbaction.triggered.connect(self.zipdb)
        clearhistoryaction = tools_menu.addAction(_("Clear DDT4ALL History"))
        clearhistoryaction.triggered.connect(self.clearHistory)
        tools_menu.addSeparator()
        resetconfigaction = tools_menu.addAction(_("Reset DDT4ALL Settings"))
        resetconfigaction.triggered.connect(self.resetConfig)

        self.screenmenu = menu.addMenu(_("Screens"))

        # View menu
        view_menu = menu.addMenu(_("View"))
        carlist_order_menu = view_menu.addMenu(_("CarList Order"))
        self.carlist_order_by_code = widgets.QAction(_("By Project Code"), carlist_order_menu)
        self.carlist_order_by_code.setCheckable(True)
        self.carlist_order_by_code.setChecked(options.get_carlist_sort_mode() == "code")
        self.carlist_order_by_code.triggered.connect(self.setCarListOrderCode)
        carlist_order_menu.addAction(self.carlist_order_by_code)
        self.carlist_order_by_name = widgets.QAction(_("By Car Name"), carlist_order_menu)
        self.carlist_order_by_name.setCheckable(True)
        self.carlist_order_by_name.setChecked(options.get_carlist_sort_mode() == "name")
        self.carlist_order_by_name.triggered.connect(self.setCarListOrderName)
        carlist_order_menu.addAction(self.carlist_order_by_name)
        
        # Make actions mutually exclusive
        self.carlist_order_group = widgets.QActionGroup(self)
        self.carlist_order_group.addAction(self.carlist_order_by_code)
        self.carlist_order_group.addAction(self.carlist_order_by_name)

        eculist_order_menu = view_menu.addMenu(_("ECU List Order"))
        self.eculist_order_group = widgets.QActionGroup(self)
        for mode, text in (("short", _("By Short Name")), ("full", _("By Full Name"))):
            action = self.eculist_order_group.addAction(text)
            action.setCheckable(True)
            action.setChecked(options.get_eculist_sort_mode() == mode)
            action.triggered.connect(lambda _checked, mode=mode: self.setEcuListOrder(mode))
            eculist_order_menu.addAction(action)

        # Theme menu (moved under View menu) with explicit Dark/Light selection
        theme_menu = view_menu.addMenu(_("Theme"))
        theme_system_action = widgets.QAction(_("System Theme"), theme_menu)
        theme_system_action.setCheckable(True)
        theme_dark_action = widgets.QAction(_("Dark Theme"), theme_menu)
        theme_dark_action.setCheckable(True)
        theme_light_action = widgets.QAction(_("Light Theme"), theme_menu)
        theme_light_action.setCheckable(True)

        language_menu = view_menu.addMenu(_("Interface language"))
        self.language_group = widgets.QActionGroup(self)
        for name, code in languages():
            action = self.language_group.addAction(name)
            action.setCheckable(True)
            action.setData(code)
            language_menu.addAction(action)
        self.language_group.triggered.connect(self.change_language)
        language_menu.aboutToShow.connect(self.check_language)
        self.check_language()

        show_menu = view_menu.addMenu(_("Panels"))
        show_menu.addAction(self.treedock_widget.toggleViewAction())
        show_menu.addAction(self.treedock_logs.toggleViewAction())
        show_menu.addAction(self.treedock_ecu.toggleViewAction())
        show_menu.addAction(self.treeview_eculist.toggleViewAction())

        view_menu.addSeparator()

        view_menu.addAction(self.toolbar.toggleViewAction())

        # Group theme actions so only one can be active
        theme_action_group = widgets.QActionGroup(self)
        theme_action_group.setExclusive(True)
        self.theme_actions = {"system": theme_system_action, "dark": theme_dark_action, "light": theme_light_action}
        for name, action in self.theme_actions.items():
            theme_action_group.addAction(action)
            theme_menu.addAction(action)
            action.triggered.connect(lambda checked, theme_name=name: set_theme_style(app, theme_name))
        self.theme_changed()
        notifier.changed.connect(self.theme_changed)

        actionmenu = self.screenmenu.addMenu(_("Action"))
        cat_action = widgets.QAction(_("New Category"), actionmenu)
        screen_action = widgets.QAction(_("New Screen"), actionmenu)
        rename_action = widgets.QAction(_("Rename"), actionmenu)
        actionmenu.addAction(cat_action)
        actionmenu.addAction(screen_action)
        actionmenu.addAction(rename_action)
        cat_action.triggered.connect(self.newCategory)
        screen_action.triggered.connect(self.newScreen)
        rename_action.triggered.connect(self.screenRename)

        plugins_menu = menu.addMenu(_("Plugins"))
        category_menus = {}

        if getattr(sys, "frozen", False):
            plugin_modules = plugins_package.PLUGIN_MODULES
        else:
            plugin_modules = (
                module.name
                for module in iter_modules(plugins_package.__path__)
                if not module.ispkg
            )
        for modulename in plugin_modules:
            try:
                plug = import_module("{}.{}".format(plugins_package.__name__, modulename))

                category = _(plug.category)
                name = _(plug.plugin_name)

                # if options.simulation_mode and need_hw:
                #    continue

                if category not in category_menus:
                    category_menus[category] = plugins_menu.addMenu(category)

                plug_action = category_menus[category].addAction(name)
                plug_action.triggered.connect(lambda state, a=plug.plugin_entry: self.launchPlugin(a))

                self.plugins[modulename] = plug
            except Exception as e:
                print(_("Cannot load plugin ") + modulename)
                print(e)

        # Help menu
        help_menu = menu.addMenu(_("Help"))
        wiki_about = help_menu.addAction(_("Web Wiki"))
        wiki_about.triggered.connect(self.wiki_about)
        devs = help_menu.addMenu(_("About Developers"))
        about_cedric = devs.addAction("Cedric PAILLE")
        about_cedric.triggered.connect(self.about_cedric)
        about_furtif = devs.addAction("--=FurtiF™=--")
        about_furtif.triggered.connect(self.about_furtif)
        githubupdate = help_menu.addAction(_("Get Git update"))
        githubupdate.triggered.connect(self.git_update)
        help_menu.addSeparator()
        about_content = help_menu.addAction(_("About"))
        about_content.triggered.connect(self.about_content_msg)

        self.setConnected(True)
        if previous:
            self.continue_from(previous)
        else:
            self.showMaximized()
            # Once the window has its size
            core.QTimer.singleShot(0, self.arrange_docks)
        self.tabbedview.setCurrentIndex(current_tab)

    def arrange_docks(self):
        """Leave most of the window to the ECU screen: the lists would take the width of the longest vehicle name."""
        self.resizeDocks([self.treeview_eculist], [min(max(self.width() // 4, 250), 450)], core.Qt.Horizontal)
        self.resizeDocks([self.treedock_logs], [min(self.height() // 5, 200)], core.Qt.Vertical)

    def continue_from(self, previous):
        """Take the contents of a window in another language: the ECU, its changes, the lists and the logs."""
        self.restoreGeometry(previous.saveGeometry())
        self.toolbar.setVisible(previous.toolbar.isVisible())
        docks = ("treeview_eculist", "treedock_ecu", "treedock_widget", "treedock_logs")
        for name in docks:
            old, new = getattr(previous, name), getattr(self, name)
            new.setFloating(old.isFloating())
            if old.isFloating():
                new.setGeometry(old.geometry())
            new.setVisible(old.isVisible())
        self.resizeDocks([self.treeview_eculist], [previous.treeview_eculist.width()], core.Qt.Horizontal)
        self.resizeDocks([getattr(self, name) for name in docks],
                         [getattr(previous, name).height() for name in docks], core.Qt.Vertical)

        self.logview.setHtml(previous.logview.toHtml())
        self.logview.moveCursor(gui.QTextCursor.End)

        self.ecunamemap = previous.ecunamemap
        current_ecu = previous.treeview_ecu.currentRow()
        while previous.treeview_ecu.count():
            self.treeview_ecu.addItem(previous.treeview_ecu.takeItem(0))
        self.treeview_ecu.setCurrentRow(current_ecu)

        self.screennames = previous.screennames
        root = previous.treeview_params.invisibleRootItem()
        expanded = [root.child(i).isExpanded() for i in range(root.childCount())]
        selected = [item.text(0) for item in previous.treeview_params.selectedItems()]
        items = root.takeChildren()
        self.treeview_params.addTopLevelItems(items)
        for item, is_expanded in zip(items, expanded):
            item.setExpanded(is_expanded)
            for child in [item] + [item.child(i) for i in range(item.childCount())]:
                if child.text(0) in selected:
                    child.setSelected(True)

        if previous.paramview:
            previous.scrollview.takeWidget()
            self.paramview, previous.paramview = previous.paramview, None
            self.paramview.move_to(self)
            if options.simulation_mode:
                self.show_in_editors(self.paramview.parser == "xml")
                self.show_screen_in_editor(self.paramview.pagename)
        self.protocolstatus.setText(previous.protocolstatus.text())

        for name in ("diagaction", "hexinput", "cominput", "refresh"):
            getattr(self, name).setEnabled(getattr(previous, name).isEnabled())
        self.fctrigger.setChecked(previous.fctrigger.isChecked())
        if options.simulation_mode:
            self.ui_edit_button.setChecked(previous.ui_edit_button.isChecked())

        if self.paramview:
            if previous.canlinecombo.count():
                self.set_can_combo(self.paramview.ecurequestsparser.ecu_protocol)
            self.canlinecombo.blockSignals(True)
            self.canlinecombo.setCurrentIndex(previous.canlinecombo.currentIndex())
            self.canlinecombo.blockSignals(False)
            # sdsready is not set yet: changing the combo box sends nothing
            self.sdscombo.addItems(list(self.paramview.sds))
            self.sdscombo.setCurrentIndex(previous.sdscombo.currentIndex())
            self.sdscombo.setEnabled(previous.sdscombo.isEnabled())
        self.sdsready = previous.sdsready

    def about_content_msg(self):
        msgbox = widgets.QMessageBox()
        appIcon = gui.QIcon(ICON_OBD)
        msgbox.setWindowIcon(appIcon)
        msgbox.setIcon(widgets.QMessageBox.Information)
        msgbox.setWindowTitle(_("About DDT4ALL"))
        text_about = version.__appname__ + _(" version:") + " %s" % version.__version__
        if self.database_info:
            text_about += "\n" + self.database_info
        msgbox.setText(text_about)
        html = '<h2>' + _("Created by:") + " %s" % (version.__author__) + '</h2><table>'
        roles = {"Collaborator": _("Collaborator"), "Contributor": _("Contributor"), "Translator": _("Translator")}
        for name, role in version.__contributors__.items():
            html += f'<tr><td><a href="https://github.com/{name}" style="text-decoration: none; cursor: pointer;" target="_blank">{name}</a>: </td><td>{roles.get(role, role)}</td></tr>'
        html += '</table>'
        msgbox.setInformativeText(html)
        msgbox.exec_()

    def setCarListOrderCode(self):
        """Set CarList sorting to by project code"""
        options.set_carlist_sort_mode("code")
        self.carlist_order_by_code.setChecked(True)
        self.carlist_order_by_name.setChecked(False)
        # Refresh the vehicle combo box
        self.eculistwidget.refreshVehicleList()

    def setCarListOrderName(self):
        """Set CarList sorting to by car name"""
        options.set_carlist_sort_mode("name")
        self.carlist_order_by_name.setChecked(True)
        self.carlist_order_by_code.setChecked(False)
        # Refresh the vehicle combo box
        self.eculistwidget.refreshVehicleList()

    def setEcuListOrder(self, mode):
        """Short or full names in the ECU list, which is sorted by them"""
        options.set_eculist_sort_mode(mode)
        self.eculistwidget.update_group_names()

    def clearHistory(self):
        """Clear last selected vehicle and last opened ECU history"""
        # First reset the live widgets (ECU / Screen windows) so that a restart
        # of DDT4ALL is not needed to get a clean state.
        self.clearHistoryWindows()
        # Clear the saved history last: refreshing the widgets may save it again
        options.clear_history()
        msgbox = widgets.QMessageBox()
        appIcon = gui.QIcon(ICON_OBD)
        msgbox.setWindowIcon(appIcon)
        msgbox.setWindowTitle(_("History cleared"))
        msgbox.setText(_("Last selected vehicle and ECU history has been cleared."))
        msgbox.setIcon(widgets.QMessageBox.Information)
        msgbox.exec_()

    def clearHistoryWindows(self):
        """Empty the "Ecu Window" and "Screen Window" docks.

        The currently opened ECU is unloaded as well so DDT4ALL comes back to
        the state it has just after a restart.
        """
        # Stop auto refresh and unload the current ECU parameter view
        options.auto_refresh = False
        self.autorefresh.setChecked(False)
        self.refresh.setEnabled(True)

        if self.paramview:
            try:
                self.paramview.tester_timer.stop()
            except (AttributeError, RuntimeError):
                pass
            self.paramview.setParent(None)
            self.paramview.close()
            self.paramview.destroy()
            self.paramview = None
        # Replace the removed parameter view by an empty widget
        self.scrollview.setWidget(widgets.QWidget())

        # "Ecu Window" dock
        self.treeview_ecu.clear()
        self.ecunamemap = {}

        # "Screen Window" dock
        self.treeview_params.clear()
        self.screennames = []

        # No ECU is loaded anymore: reset the actions that depend on it
        self.diagaction.setEnabled(False)
        self.hexinput.setEnabled(False)
        self.cominput.setEnabled(False)
        self.sdsready = False
        self.sdscombo.clear()
        self.sdscombo.setEnabled(False)
        self.expert.setChecked(False)
        options.promode = False

        # Back to the default vehicle of the car list
        if self.eculistwidget.vehicle_combo.count():
            self.eculistwidget.vehicle_combo.setCurrentIndex(0)
            self.eculistwidget.filterProject()

    def resetConfig(self):
        """Reset config"""
        options.create_new_config()
        msgbox = widgets.QMessageBox()
        appIcon = gui.QIcon(ICON_OBD)
        msgbox.setWindowIcon(appIcon)
        msgbox.setWindowTitle(_("Configuration Reset"))
        msgbox.setText(_("The configuration has been reset."))
        msgbox.setIcon(widgets.QMessageBox.Information)
        msgbox.exec_()

    def wiki_about(self):
        url = core.QUrl("https://github.com/cedricp/ddt4all/wiki", core.QUrl.TolerantMode)
        gui.QDesktopServices().openUrl(url)

    def about_cedric(self):
        url = core.QUrl("https://github.com/cedricp", core.QUrl.TolerantMode)
        gui.QDesktopServices().openUrl(url)

    def about_furtif(self):
        url = core.QUrl("https://github.com/Furtif", core.QUrl.TolerantMode)
        gui.QDesktopServices().openUrl(url)

    def git_update(self):
        url = core.QUrl("https://github.com/cedricp/ddt4all/releases", core.QUrl.TolerantMode)
        gui.QDesktopServices().openUrl(url)

    def setIcon(self):
        appIcon = gui.QIcon(ICON_OBD)
        self.setWindowIcon(appIcon)

    def updateMenuBar(self):
        """Update menu bar texts after language change"""
        try:
            # Update menu titles - find menus by object name or recreate
            menu_bar = self.menuBar()
            for action in menu_bar.actions():
                menu = action.menu()
                if menu:
                    # Update menu titles based on current translation
                    if "File" in action.text() or _("File") in action.text():
                        menu.setTitle(_("File"))
                    elif "Screens" in action.text() or _("Screens") in action.text():
                        menu.setTitle(_("Screens"))
                    elif "View" in action.text() or _("View") in action.text():
                        menu.setTitle(_("View"))
                    elif "Options" in action.text() or _("Options") in action.text():
                        menu.setTitle(_("Options"))
                    elif "Plugins" in action.text() or _("Plugins") in action.text():
                        menu.setTitle(_("Plugins"))
                    elif "Help" in action.text() or _("Help") in action.text():
                        menu.setTitle(_("Help"))
            
            # Update vehicle list with new language
            if hasattr(self, 'eculistwidget') and self.eculistwidget:
                self.eculistwidget.refreshVehicleList()
            
        except Exception as e:
            print(_("Error updating menu bar: %s") % e)
            
    def toggle_theme(self):
        """Toggle theme between light and dark"""
        new_theme = not options.dark_mode
        set_theme_style(self.app, "dark" if new_theme else "light")

    def check_language(self):
        for action in self.language_group.actions():
            if self.next_language:
                action.setChecked(action is self.next_language)
            else:
                action.setChecked(is_configured_language(action.data()))

    def change_language(self, action):
        """Replace this window by another one in the language, with the same contents."""
        if self.scanning:
            # The scan uses this window until its end
            self.next_language = action
            self.logview.append(_("The language will change at the end of the scan."))
            return
        if is_configured_language(action.data()):
            return
        options.configuration["lang"] = action.data()
        options.save_config()
        options.translator('ddt4all')
        window = MainWidget(self.app, self.vehicles, previous=self)
        window.show()
        self.replaced = True
        self.close()
        self.deleteLater()

    def theme_changed(self):
        self.theme_actions.get(options.configuration.get("theme"), self.theme_actions["light"]).setChecked(True)
        self.expert.setIcon(gui.QIcon(ICON_EXPERT_B if options.dark_mode else ICON_EXPERT))
        self.autorefresh.setIcon(gui.QIcon(ICON_AUTOREFRESH_B if options.dark_mode else ICON_AUTOREFRESH))
        
    def show_options_dialog(self):
        """Show options dialog for device settings"""
        options_dialog = MainWindowOptions(self.app)
        options_dialog.exec_()

    def set_can_combo(self, bus):
        self.canlinecombo.clear()
        try:
            self.canlinecombo.clicked.disconnect()
        except Exception:
            pass
        if bus == "CAN":
            self.canlinecombo.addItem(_("CAN Line 1 Auto"))
            self.canlinecombo.addItem(_("CAN Line 1@500K"))
            self.canlinecombo.addItem(_("CAN Line 1@250K"))
            if options.elm is not None and options.elm.adapter_type == "ELS":
                self.canlinecombo.addItem(_("CAN Line 2@500K"))
                self.canlinecombo.addItem(_("CAN Line 2@250K"))
                self.canlinecombo.addItem(_("CAN Line 2@125K"))
            self.canlinecombo.currentIndexChanged.connect(self.changecanspeed)
        else:
            if bus == "KWP2000":
                self.canlinecombo.addItem(_("KWP2000"))
            if bus == "ISO8":
                self.canlinecombo.addItem(_("ISO8"))

    def flow_control(self):
        enabled = self.fctrigger.isChecked()
        options.opt_cfc0 = enabled
        if self.paramview is not None:
            self.paramview.set_soft_fc(enabled)

    def identEcu(self):
        dialog = EcuFinder(self.ecu_scan)
        dialog.exec_()

    def changecanspeed(self):
        item = self.canlinecombo.currentIndex()
        if self.paramview:
            self.paramview.setCanLine(item)

    def zoomin(self):
        if self.paramview:
            self.paramview.zoomin_page()

    def zoomout(self):
        if self.paramview:
            self.paramview.zoomout_page()

    def fit_to_window(self, enabled):
        if self.paramview:
            self.paramview.set_auto_fit(enabled)

    def toggle_edit(self):
        options.mode_edit = self.ui_edit_button.isChecked()

        if self.paramview:
            self.paramview.reinitScreen()

    def changeSds(self):
        if not self.sdsready:
            return

        if self.paramview:
            currenttext = self.sdscombo.currentText()
            if len(currenttext):
                self.paramview.changeSDS(currenttext)

    def exit_all(self):
        self.close()
        exit(0)

    def zipdb(self):
        filename_tuple = widgets.QFileDialog.getSaveFileName(self, _("Save database (keep '.zip' extension)"),
                                                             "./ecu.zip", "*.zip")

        filename = str(filename_tuple[0])

        if not filename.endswith(".zip"):
            filename += ".zip"

        if not isWritable(str(os.path.dirname(filename))):
            mbox = widgets.QMessageBox()
            appIcon = gui.QIcon(ICON_OBD)
            mbox.setWindowIcon(appIcon)
            mbox.setWindowTitle(version.__appname__)
            mbox.setIcon(widgets.QMessageBox.Critical)
            mbox.setText(_("Cannot write to directory %s") % os.path.dirname(filename))
            mbox.exec_()
            return

        current = getZipVersion(filename) or _("unknown")
        dbversion, accepted = widgets.QInputDialog.getText(
            self, _("Zip database"), _("New version of the ECU database (current one: %s):") % current,
            text=getXmlVersion() or "")
        dbversion = dbversion.strip()
        if not accepted or not dbversion:
            self.logview.append(_("No version given, the database was not created"))
            return

        self.logview.append(_("Zipping XML database... (this can take a few minutes)"))
        core.QCoreApplication.processEvents()
        zipConvertXML(filename, dbversion, os.path.dirname(os.path.dirname(options.ecus_dir)) or ".")
        self.logview.append(_("Zip job finished"))

    def launchPlugin(self, pim):
        if self.paramview:
            self.paramview.init('')
        if self.ecu_scan.getNumEcuDb() == 0:
            msgbox = widgets.QMessageBox()
            appIcon = gui.QIcon(ICON_OBD)
            msgbox.setWindowIcon(appIcon)
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Warning)
            msgbox.setText(_("No database found"))
            msgbox.setInformativeText(_("Check documentation"))
            msgbox.exec_()
            return
        pim()
        if self.paramview:
            self.paramview.initELM()

    def screenRename(self):
        item = self.treeview_params.currentItem()
        if not item:
            return

        itemname = item.text(0)
        nin = widgets.QInputDialog.getText(self, 'DDT4All', _('Enter new name'))

        if not nin[1]:
            return

        newitemname = nin[0]

        if newitemname == itemname:
            return

        if item.parent():
            self.screennames.remove(itemname)
            self.screennames.append(newitemname)
            self.paramview.renameScreen(itemname, newitemname)
        else:
            self.paramview.renameCategory(itemname, newitemname)

        item.setText(0, newitemname)

    def newCategory(self):
        ncn = widgets.QInputDialog.getText(self, 'DDT4All', _('Enter category name'))
        necatname = ncn[0]
        if necatname:
            if self.ecu_scan.getNumEcuDb() == 0:
                msgbox = widgets.QMessageBox()
                appIcon = gui.QIcon(ICON_OBD)
                msgbox.setWindowIcon(appIcon)
                msgbox.setWindowTitle(version.__appname__)
                msgbox.setIcon(widgets.QMessageBox.Warning)
                msgbox.setText(_("No database found"))
                msgbox.setInformativeText(_("Check documentation"))
                msgbox.exec_()
                return
            self.paramview.createCategory(necatname)
            self.treeview_params.addTopLevelItem(widgets.QTreeWidgetItem([necatname]))

    def newScreen(self):
        item = self.treeview_params.currentItem()

        if not item:
            self.logview.append(
                "<font color=red>" + _("Please select a category before creating new screen") + "</font>")
            return

        if item.parent() is not None:
            item = item.parent()

        category = item.text(0)
        nsn = widgets.QInputDialog.getText(self, 'DDT4All', _('Enter screen name'))

        if not nsn[1]:
            return

        newscreenname = nsn[0]
        if newscreenname:
            self.paramview.createScreen(newscreenname, category)

            item.addChild(widgets.QTreeWidgetItem([newscreenname]))
            self.screennames.append(newscreenname)

    def showDataTab(self, name):
        self.tabbedview.setCurrentIndex(4)
        self.dataitemeditor.edititem(name)

    def hexeditor(self):
        if self.paramview:
            # Stop auto refresh
            options.auto_refresh = False
            self.refresh.setEnabled(False)
            self.paramview.hexeditor()

    def command_editor(self):
        if self.paramview:
            # Stop auto refresh
            options.auto_refresh = False
            self.refresh.setEnabled(False)
            self.paramview.command_editor()

    def changeRefreshTime(self):
        options.refreshrate = self.refreshtimebox.value()

    def changeCanTimeout(self):
        options.cantimeout = self.cantimeout.value()
        if self.paramview:
            self.paramview.setCanTimeout()

    def restore_last_ecu(self):
        """Restore last opened ECU if available in the current list"""
        last_ecu = options.get_last_opened_ecu()
        if last_ecu:
            # Its group can be written in another way: it was missing with the original database
            last_name = last_ecu.split(" ] ", 1)[-1]
            # Check if the ECU is in the current treeview_ecu list
            for i in range(self.treeview_ecu.count()):
                item_text = self.treeview_ecu.item(i).text()
                if item_text.split(" ] ", 1)[-1] == last_name or last_ecu in item_text:
                    # Found the ECU, select it
                    self.treeview_ecu.setCurrentRow(i)
                    # Trigger the changeECU function
                    index = self.treeview_ecu.model().index(i, 0)
                    self.changeECU(index)
                    break

    def scan_project(self, project):
        self.scanning = True
        paramview = self.paramview
        if paramview:
            paramview.pause()
        scanned = True
        try:
            scanned = self.run_scan(project)
        finally:
            self.scanning = False
            if paramview and paramview is self.paramview:
                # Still the same ECU, but the adapter is now on the last scanned address
                paramview.resume(scanned)
                if scanned:
                    self.show_screens()
            action, self.next_language = self.next_language, None
            if action:
                self.change_language(action)

    def run_scan(self, project):
        if project == "ALL":
            return self.scan()
        self.ecu_scan.clear()
        self.logview.append(_("Scanning CAN") + " -> " + project)
        self.ecu_scan.scan(self.progressstatus, self.infostatus, project)
        self.logview.append(_("Scanning KWP") + " -> " + project)
        self.ecu_scan.scan_kwp(self.progressstatus, self.infostatus, project)
        if options.configuration.get('doip_scan', True):
            self.logview.append(_("Scanning DoIP") + " -> " + project)
            self.ecu_scan.scan_doip(self.progressstatus, self.infostatus, project)

        # Clear previous results, otherwise every new scan appends duplicates
        self.treeview_ecu.clear()
        self.treeview_params.clear()
        self.ecunamemap = {}
        if self.paramview:
            self.paramview.init(None)

        for ecu in self.ecu_scan.ecus.keys():
            self.ecunamemap[ecu] = self.ecu_scan.ecus[ecu].name
            item = widgets.QListWidgetItem(ecu)
            if '.xml' in self.ecu_scan.ecus[ecu].href.lower():
                item.setForeground(gui.QColor(color("yellow")))
            else:
                item.setForeground(gui.QColor(color("green")))
            self.treeview_ecu.addItem(item)

        for ecu in self.ecu_scan.approximate_ecus.keys():
            self.ecunamemap[ecu] = self.ecu_scan.approximate_ecus[ecu].name
            item = widgets.QListWidgetItem(ecu)
            item.setForeground(gui.QColor(color("blue")))
            self.treeview_ecu.addItem(item)

        self.progressstatus.setValue(0)
        
        # Try to restore last opened ECU after scan is complete
        self.restore_last_ecu()
        return True

    def scan(self):
        msgBox = widgets.QMessageBox()
        appIcon = gui.QIcon(ICON_OBD)
        msgBox.setWindowIcon(appIcon)
        msgBox.setWindowTitle(version.__appname__)
        msgBox.setIcon(widgets.QMessageBox.Question)
        msgBox.setText(_('Scan options'))
        scancan = False
        scankwp = False
        scandoip = False

        canbutton = widgets.QPushButton('CAN')
        kwpbutton = widgets.QPushButton('KWP')
        doipbutton = widgets.QPushButton('DoIP')
        cancelbutton = widgets.QPushButton(_('CANCEL'))

        msgBox.addButton(canbutton, widgets.QMessageBox.ActionRole)
        msgBox.addButton(kwpbutton, widgets.QMessageBox.ActionRole)
        # Only add DoIP button if DoIP scan is enabled
        if options.configuration.get('doip_scan', True):
            msgBox.addButton(doipbutton, widgets.QMessageBox.ActionRole)
        msgBox.addButton(cancelbutton, widgets.QMessageBox.NoRole)
        msgBox.exec_()

        if msgBox.clickedButton() == cancelbutton:
            return False

        if msgBox.clickedButton() == canbutton:
            self.logview.append(_("Scanning CAN"))
            scancan = True

        if msgBox.clickedButton() == kwpbutton:
            self.logview.append(_("Scanning KWP"))
            scankwp = True

        if msgBox.clickedButton() == doipbutton:
            self.logview.append(_("Scanning DoIP"))
            scandoip = True

        progressWidget = widgets.QWidget(None)
        progressLayout = widgets.QVBoxLayout()
        progressWidget.setLayout(progressLayout)
        self.progressstatus.setRange(0, self.ecu_scan.getNumAddr())
        self.progressstatus.setValue(0)

        self.ecu_scan.clear()
        if scancan:
            self.ecu_scan.scan(self.progressstatus, self.infostatus, None, self.canlinecombo.currentIndex())
        if scankwp:
            self.ecu_scan.scan_kwp(self.progressstatus, self.infostatus)
        if scandoip and options.configuration.get('doip_scan', True):
            self.ecu_scan.scan_doip(self.progressstatus, self.infostatus)

        self.treeview_ecu.clear()
        self.treeview_params.clear()
        self.ecunamemap = {}
        if self.paramview:
            self.paramview.init(None)

        for ecu in self.ecu_scan.ecus.keys():
            self.ecunamemap[ecu] = self.ecu_scan.ecus[ecu].name
            item = widgets.QListWidgetItem(ecu)
            if '.xml' in self.ecu_scan.ecus[ecu].href.lower():
                item.setForeground(gui.QColor(color("yellow")))
            else:
                item.setForeground(gui.QColor(color("green")))
            self.treeview_ecu.addItem(item)

        for ecu in self.ecu_scan.approximate_ecus.keys():
            self.ecunamemap[ecu] = self.ecu_scan.approximate_ecus[ecu].name
            item = widgets.QListWidgetItem(ecu)
            item.setForeground(gui.QColor(color("blue")))
            self.treeview_ecu.addItem(item)

        self.progressstatus.setValue(0)
        
        # Try to restore last opened ECU after scan is complete
        self.restore_last_ecu()
        return True

    def setConnected(self, on):
        if options.simulation_mode:
            self.connectedstatus.setStyleSheet("background-color : orange; color: black")
            self.connectedstatus.setText(_("EDITION MODE"))
            return
        if on:
            self.connectedstatus.setStyleSheet("background-color : #2ecc40; color: black")
            self.connectedstatus.setText(_("CONNECTED"))
        else:
            self.connectedstatus.setStyleSheet("background-color : #ff6b6b; color: black")
            self.connectedstatus.setText(_("DISCONNECTED"))

    def saveEcus(self):
        Path(get_vehicles_dir()).mkdir(parents=True, exist_ok=True)
        filename_tuple = widgets.QFileDialog.getSaveFileName(self, _("Save vehicule (keep '.ecu' extension)"),
                                                             os.path.join(get_vehicles_dir(), "mycar.ecu"), "*.ecu")

        filename = str(filename_tuple[0])

        if filename == "":
            return

        eculist = []
        numecus = self.treeview_ecu.count()
        for i in range(numecus):
            item = self.treeview_ecu.item(i)
            itemname = item.text()
            if itemname in self.ecunamemap:
                eculist.append((itemname, self.ecunamemap[itemname]))
            else:
                eculist.append((itemname, ""))

        jsonfile = open(filename, "w")
        jsonfile.write(json.dumps(eculist))
        jsonfile.close()

    def newEcu(self):
        filename_tuple = widgets.QFileDialog.getSaveFileName(self, _("Save ECU (keep '.json' extension)"),
                                                             "./json/myecu.json",
                                                             "*.json")

        filename = str(filename_tuple[0])

        if filename == '':
            return

        basename = os.path.basename(filename)
        filename = os.path.join("./json", basename)
        ecufile = EcuFile(None)
        layout = open(filename + ".layout", "w")
        layout.write('{"screens": {}, "categories":{"Category":[]} }')
        layout.close()

        targets = open(filename + ".targets", "w")
        targets.write('[]')
        targets.close()

        layout = open(filename, "w")
        layout.write(ecufile.dumpJson())
        layout.close()

        item = widgets.QListWidgetItem(basename)
        self.treeview_ecu.addItem(item)

    def saveEcu(self):
        if self.paramview:
            self.paramview.saveEcu()
        self.eculistwidget.init()
        self.eculistwidget.filterProject()

    def saveRecord(self):
        if not self.paramview:
            return

        filename_tuple = widgets.QFileDialog.getSaveFileName(self, _("Save record (keep '.txt' extension)"),
                                                             "./record.txt", "*.txt")
        filename = str(filename_tuple[0])

        self.paramview.export_record(filename)

    def openxml(self):
        filename_tuple = widgets.QFileDialog.getOpenFileName(self, _("Open File"), "./",
                                                            _("XML files") + " (*.xml *.XML)")

        filename = str(filename_tuple[0])

        if filename == '':
            return

        self.set_param_file(filename, "", "", True)

    def loadEcu(self, name):
        vehicle_file = os.path.join(get_vehicles_dir(), name + ".ecu")
        jsonfile = open(vehicle_file, "r")
        eculist = json.loads(jsonfile.read())
        
        # Save last opened ECU
        options.set_last_opened_ecu(name)
        jsonfile.close()

        self.treeview_ecu.clear()
        self.treeview_params.clear()
        if self.paramview:
            self.paramview.init(None)

        for ecu in eculist:
            item = widgets.QListWidgetItem(ecu[0])
            self.ecunamemap[ecu[0]] = ecu[1]
            self.treeview_ecu.addItem(item)
        
        # Try to restore last opened ECU after loading ECU file
        self.restore_last_ecu()

    def readDtc(self):
        if self.paramview:
            self.paramview.readDTC()

    def changeAutorefresh(self):
        options.auto_refresh = self.autorefresh.isChecked()
        self.refresh.setEnabled(not options.auto_refresh)

        if options.auto_refresh:
            if self.paramview:
                self.paramview.prepare_recording()
                self.paramview.updateDisplays(True)
        else:
            if self.paramview:
                self.logview.append(_("Recorded ") + str(self.paramview.get_record_size()) + _(" entries"))

    def refreshParams(self):
        if self.paramview:
            self.paramview.updateDisplays(True)

    def changeUserMode(self):
        options.promode = self.expert.isChecked()
        self.sdscombo.setEnabled(options.promode)

    def changeLogMode(self):
        options.log_all = self.log.isChecked()

    def readDTC(self):
        if self.paramview:
            self.paramview.readDTC()

    def changeScreen(self, index):
        item = self.treeview_params.model().itemData(index)

        screen = item[0]

        self.paramview.pagename = screen
        inited = self.paramview.init(screen, self.screenlogfile)

        self.diagaction.setEnabled(inited)
        self.hexinput.setEnabled(inited)
        self.cominput.setEnabled(inited)
        self.expert.setChecked(False)
        options.promode = False
        self.autorefresh.setChecked(False)
        options.auto_refresh = False
        self.refresh.setEnabled(True)

        self.show_screen_in_editor(screen)

        self.paramview.setRefreshTime(self.refreshtimebox.value())
        self.set_can_combo(self.paramview.ecurequestsparser.ecu_protocol)

    def show_screen_in_editor(self, screen):
        if options.simulation_mode and self.paramview.layoutdict:
            if screen in self.paramview.layoutdict['screens']:
                self.buttonEditor.set_layout(self.paramview.layoutdict['screens'][screen])

    def closeEvent(self, event):
        if self.replaced:
            # The next window uses the adapter and the ECU
            super(MainWidget, self).closeEvent(event)
            return
        if self.paramview:
            self.paramview.tester_timer.stop()
        self.snifferview.stopthread()
        super(MainWidget, self).closeEvent(event)
        try:
            del options.elm
        except AttributeError:
            pass
    
    def changeECU(self, index):
        item = self.treeview_ecu.model().itemData(index)

        ecu_name = item[0]

        isxml = True

        ecu = None
        ecu_addr = "0"
        ecu_file = ecu_name
        if ecu_name in self.ecu_scan.ecus:
            ecu = self.ecu_scan.ecus[ecu_name]
        elif ecu_name in self.ecu_scan.approximate_ecus:
            ecu = self.ecu_scan.approximate_ecus[ecu_name]
        elif ecu_name in self.ecunamemap:
            name = self.ecunamemap[ecu_name]
            ecu = self.ecu_scan.ecu_database.getTarget(name)
        else:
            ecu = self.ecu_scan.ecu_database.getTarget(ecu_name)

        if ecu:
            if '.xml' not in ecu.href.lower():
                isxml = False
            ecu_file = options.ecus_dir + ecu.href
            ecu_addr = ecu.addr

        if self.snifferview.set_file(ecu_file):
            self.tabbedview.setCurrentIndex(2)
        else:
            if self.screenlogfile:
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                self.screenlogfile.write("# [%s] ECU : %s\n" % (now, ecu.href if ecu else ecu_name))
                self.screenlogfile.flush()

        if self.paramview:
            if ecu_file == self.paramview.ddtfile:
                return
        self.set_param_file(ecu_file, ecu_addr, ecu_name, isxml)
        
        # Save last opened ECU
        options.set_last_opened_ecu(ecu_name)

    def show_in_editors(self, isxml):
        self.requesteditor.set_ecu(self.paramview.ecurequestsparser)
        self.dataitemeditor.set_ecu(self.paramview.ecurequestsparser)
        self.buttonEditor.set_ecu(self.paramview.ecurequestsparser)
        self.ecuparameditor.set_ecu(self.paramview.ecurequestsparser)
        self.ecuparameditor.set_targets(self.paramview.targetsdata)
        if isxml:
            self.requesteditor.set_read_only(True)
            self.dataitemeditor.set_read_only(True)
            # They only know the contents of the JSON files
            self.buttonEditor.enable_view(False)
            self.ecuparameditor.enable_view(False)
        self.buttonEditor.readonlylabel.setVisible(isxml)
        self.ecuparameditor.readonlylabel.setVisible(isxml)
        self.buttonEditor.readonlylabel.setEnabled(True)
        self.ecuparameditor.readonlylabel.setEnabled(True)

    def set_param_file(self, ecu_file, ecu_addr, ecu_name, isxml):
        self.diagaction.setEnabled(True)
        self.hexinput.setEnabled(True)
        self.cominput.setEnabled(True)
        self.treeview_params.clear()

        uiscale_mem = 12

        if self.paramview:
            uiscale_mem = self.paramview.uiscale
            self.paramview.pause()
            self.paramview.setParent(None)
            self.paramview.close()
            self.paramview.destroy()

        self.paramview = ParamWidget(self.scrollview, ecu_file, ecu_addr, ecu_name, self.logview,
                                                self.protocolstatus, self.canlinecombo.currentIndex())
        self.paramview.infobox = self.infostatus
        if options.simulation_mode:
            self.show_in_editors(isxml)

        self.paramview.uiscale = uiscale_mem
        self.paramview.auto_fit = self.fitbutton.isChecked()

        self.scrollview.setWidget(self.paramview)

        self.show_screens()

    def show_screens(self):
        self.treeview_params.clear()
        screens = self.paramview.categories.keys()
        self.screennames = []
        for screen in screens:
            item = widgets.QTreeWidgetItem(self.treeview_params, [screen])
            for param in self.paramview.categories[screen]:
                param_item = widgets.QTreeWidgetItem(item, [param])
                param_item.setData(0, core.Qt.UserRole, param)
                self.screennames.append(param)
