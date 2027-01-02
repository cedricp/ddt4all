import datetime
import html
import json
import math
import os
import time
import xml.dom.minidom
import zipfile

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

from ddt4all.core.ecu.device_faults import CLEAR_REQUESTS, device_requests, read_device_faults
from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.core.ecu.more_dtc import read_more_dtcs
from ddt4all.core.elm.elm import reconnect_elm
from ddt4all.core.parameters.helpers import dumpXML, getScreens
import ddt4all.options as options
from ddt4all.ui.data_editor.view_helpers import use_available_width
from ddt4all.ui.displaymod.button_request import ButtonRequest
from ddt4all.ui.displaymod.display_widget import DisplayWidget
from ddt4all.ui.displaymod.input_widget import InputWidget
from ddt4all.ui.displaymod.label_widget import LabelWidget
from ddt4all.ui.displaymod.screen_widget import SCREEN_MARGIN, ScreenWidget
from ddt4all.ui.parameters.ecu_command import EcuCommand
from ddt4all.ui.utils import PATH_PNG_ODB, fitted_scale, screen_size
from ddt4all.ui.theme import ThemeTextEdit
import ddt4all.version as version

_ = options.translator('ddt4all')

# Limits of the zoom buttons, in units of the ECU file for each pixel
LARGEST_ZOOM = 4
SMALLEST_ZOOM = 20


class ParamWidget(widgets.QWidget):
    def __init__(self, parent, ddtfile, ecu_addr, ecu_name, logview, prot_status, canline):
        super(ParamWidget, self).__init__(parent)
        self.pagename = ""
        self.logfile = None
        self.updatelog = False
        self.defaultdiagsessioncommand = "10C0"
        self.setFocusPolicy(core.Qt.ClickFocus)
        self.sds = {}
        self.default_session = ""
        self.canline = canline
        self.currentsession = ""
        self.layoutdict = None
        self.targetsdata = None
        self.main_protocol_status = prot_status
        self.scrollarea = parent
        self.refreshtime = 100
        self.layout = widgets.QHBoxLayout(self)
        self.logview = logview
        self.ddtfile = ddtfile
        self.ecurequestsparser = None
        self.panel = None
        self.uiscale = 8
        # Follow the width of the window, until the user chooses a zoom
        self.auto_fit = True
        self.fit_timer = self.create_fit_timer()
        self.reconnecting = False
        self.ecu_name = ecu_name
        self.button_requests = {}
        self.button_messages = {}
        self.displaydict = {}
        self.inputdict = {}
        self.presend = []
        self.currentwidget = None
        self.timer = core.QTimer()
        self.timer.setSingleShot(True)
        self.tester_timer = core.QTimer()
        self.tester_timer.setSingleShot(False)
        self.tester_timer.setInterval(1500)
        self.tester_timer.timeout.connect(self.tester_send)
        self.tester_timer.start()
        self.tester_presend_command = ""
        self.tester_refused = []
        self.initXML()
        self.sliding = False
        self.mouseOldX = 0
        self.mouseOldY = 0
        self.current_screen = ''
        self.movingwidgets = []
        self.allow_parameters_update = True
        self.record_values = []
        self.record_keys = {}
        self.record_time = time.time()
        self.infobox = None

    def create_fit_timer(self):
        """The screen is drawn again once the user stops resizing the window."""
        timer = core.QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(150)
        timer.timeout.connect(self.fit_screen)
        return timer

    def move_to(self, window):
        """Show this ECU in another main window, as it is: nothing is sent to the car."""
        self.scrollarea = window.scrollview
        self.logview = window.logview
        self.main_protocol_status = window.protocolstatus
        self.infobox = window.infostatus
        # Name of the default session in the language of the window
        old_name = self.default_session
        self.default_session = _("After sales (default)") + " [%s]" % self.sds.get(old_name, "10C0")
        self.sds = {self.default_session if name == old_name else name: request
                    for name, request in self.sds.items()}
        window.scrollview.setWidget(self)

    def set_soft_fc(self, b):
        if options.elm is not None:
            options.elm.ATCFC0 = b

    def tester_send(self):
        if self.tester_presend_command == "":
            return

        # No need to send "tester_present" command if we're auto updating
        if options.auto_refresh:
            return

        response = self.sendElm(self.tester_presend_command, True)
        # Some ECUs refuse the one of their own file ("3E" on Sim32): try the other ones
        # ELM.request() gives a refusal without its first letters: ":12:NR: SubFunction Not Supported"
        refused = (response or "").replace(" ", "").upper()
        if refused.startswith(("7F3E12", "7F3E13", "NR:12", "NR:13", ":12:", ":13:")):
            if len(self.tester_refused) < 4:
                self.tester_refused.append(self.tester_presend_command.replace(" ", "").upper())
            self.tester_presend_command = next((command for command in ("3E01", "3E00", "3E")
                                                if command not in self.tester_refused), self.tester_refused[0])

    def pause(self):
        """Send nothing by itself: the adapter is used for other ECUs."""
        self.refresh_paused = self.timer.isActive()
        self.timer.stop()
        self.tester_timer.stop()

    def resume(self, adapter_used):
        """Continue after pause(), and connect again to this ECU if the adapter was used for other ones."""
        if not adapter_used:
            if self.refresh_paused:
                self.timer.start(options.refreshrate)
        elif not options.simulation_mode:
            self.initELM()
        self.tester_timer.start()

    def saveEcu(self, name=None):
        if not name:
            filename_tuple = widgets.QFileDialog.getSaveFileName(self, _("Save ECU (keep '.json' extension)"),
                                                                 "./json/myecu.json", "*.json")

            filename = str(filename_tuple[0])

            if filename == "":
                return
        else:
            filename = name

        if self.parser == 'xml':
            layoutjs = dumpXML(self.ddtfile)
            js = self.ecurequestsparser.dumpJson()
            jsfile = open(filename, "w")
            jsfile.write(js)
            jsfile.close()
            jsfile = open(filename + ".layout", "w")
            jsfile.write(layoutjs)
            jsfile.close()
        elif self.parser == 'json':
            js = self.ecurequestsparser.dumpJson()
            jsfile = open(filename, "w")
            jsfile.write(js)
            jsfile.close()
            jsfile = open(filename + ".layout", "w")
            jsfile.write(json.dumps(self.layoutdict))
            jsfile.close()

        target_name = filename + ".targets"
        if self.targetsdata:
            js = json.dumps(self.targetsdata, indent=1)
            jsfile = open(target_name, "w")
            jsfile.write(js)
            jsfile.close()
        else:
            ecu_idents = options.ecu_scanner.ecu_database.getTargetsByHref(os.path.basename(self.ddtfile))
            if len(ecu_idents):
                js_targets = []
                for ecui in ecu_idents:
                    js_targets.append(ecui.dump())

                js = json.dumps(js_targets, indent=1)
                jsfile = open(target_name, "w")
                jsfile.write(js)
                jsfile.close()

    def renameCategory(self, oldname, newname):
        if oldname not in self.categories:
            print(_("Err, cannot rename "), oldname)
            return

        self.categories[newname] = self.categories.pop(oldname)

    def renameScreen(self, oldname, newname):
        if oldname not in self.xmlscreen:
            print(_("Err, cannot rename "), oldname)
            return

        self.xmlscreen[newname] = self.xmlscreen.pop(oldname)
        for key, cat in self.categories.items():
            if oldname in cat:
                cat.remove(oldname)
                cat.append(newname)
                break

    def createCategory(self, name):
        self.categories[name] = []

    def createScreen(self, name, category):
        self.categories[category].append(name)
        self.xmlscreen[name] = {}
        self.xmlscreen[name]['inputs'] = []
        self.xmlscreen[name]['buttons'] = []
        self.xmlscreen[name]['displays'] = []
        self.xmlscreen[name]['labels'] = []
        self.xmlscreen[name]['width'] = 8000
        self.xmlscreen[name]['height'] = 8000
        self.xmlscreen[name]['color'] = "rgb(0,0,30)"
        self.xmlscreen[name]['presend'] = []

    def addParameter(self, requestname, issend, screenname, item):
        if self.parser != "json":
            self.logview.append(
                "<font color=red>" + _("To be able to edit your screen, first export it in JSON format") + "</font>")
            return

        self.init(screenname)
        if issend:
            input_dict = {}
            input_dict['text'] = item
            input_dict['request'] = requestname
            input_dict['color'] = "rgb(200,200,200)"
            input_dict['fontcolor'] = "rgb(10,10,10)"
            input_dict['width'] = 3000
            input_dict['rect'] = {'width': 4000, 'height': 400, 'top': 100, 'left': 100}
            input_dict['font'] = {'name': "Arial", 'size': 12, 'bold': False, 'italic': False}
            self.layoutdict['screens'][screenname]['inputs'].append(input_dict)
        else:
            display_dict = {}
            display_dict['text'] = item
            display_dict['request'] = requestname
            display_dict['color'] = "rgb(200,200,200)"
            display_dict['width'] = 3000
            display_dict['rect'] = {'width': 4000, 'height': 400, 'top': 100, 'left': 100}
            display_dict['font'] = {'name': "Arial", 'size': 12, 'bold': False, 'italic': False}
            display_dict['fontcolor'] = "rgb(10,10,10)"
            self.layoutdict['screens'][screenname]['displays'].append(display_dict)
        self.init(screenname)

    def addButton(self):
        if self.parser != "json":
            self.logview.append(
                "<font color=red>" + _("To be able to edit your screen, first export it in JSON format") + "</font>")
            return

        cursorpos = self.panel.mapFromGlobal(gui.QCursor.pos())
        posx = round(cursorpos.x() * self.uiscale)
        posy = round(cursorpos.y() * self.uiscale)

        button_dict = {}
        button_dict['text'] = "Newbutton"
        names = [button['uniquename'] for button in self.layoutdict['screens'][self.current_screen]['buttons']]
        number = 0
        while "Newbutton_%i" % number in names:
            number += 1
        button_dict['uniquename'] = "Newbutton_%i" % number
        button_dict['color'] = "rgb(200,200,200)"
        button_dict['width'] = 3000
        button_dict['rect'] = {'width': 4000, 'height': 400, 'top': posy, 'left': posx}
        button_dict['font'] = {'name': "Arial", 'size': 12, 'bold': False, 'italic': False}
        button_dict['messages'] = []
        button_dict['send'] = []

        self.layoutdict['screens'][self.current_screen]['buttons'].append(button_dict)

        self.reinitScreen()

    def addLabel(self):
        if self.parser != "json":
            self.logview.append(
                "<font color=red>" + _("To be able to edit your screen, first export it in JSON format") + "</font>")
            return

        cursorpos = self.panel.mapFromGlobal(gui.QCursor.pos())
        posx = round(cursorpos.x() * self.uiscale)
        posy = round(cursorpos.y() * self.uiscale)

        label_dict = {}
        label_dict['text'] = "NewLabel"
        label_dict['color'] = "rgb(200,150,200)"
        label_dict['bbox'] = {'width': 4000, 'height': 400, 'top': posy, 'left': posx}
        label_dict['font'] = {'name': "Arial", 'size': 12, 'bold': False, 'italic': False}
        label_dict['fontcolor'] = "rgb(0,0,0)"
        label_dict['alignment'] = '2'

        self.layoutdict['screens'][self.current_screen]['labels'].append(label_dict)

        self.reinitScreen()

    def changeLabelColor(self):
        if not isinstance(self.currentwidget, LabelWidget) or not self.currentwidget.jsondata:
            return

        label = self.currentwidget.jsondata
        color = widgets.QColorDialog.getColor(self.currentwidget.palette().color(gui.QPalette.Window), self)
        if color.isValid():
            label['color'] = "rgb(%i,%i,%i)" % (color.red(), color.green(), color.blue())
            self.reinitScreen()

    def renameLabel(self):
        if not isinstance(self.currentwidget, LabelWidget) or not self.currentwidget.jsondata:
            return

        label = self.currentwidget.jsondata
        name, accepted = widgets.QInputDialog.getText(self, 'DDT4All', _('Enter label name'), text=label['text'])
        if accepted:
            label['text'] = name
            self.reinitScreen()

    def removeElement(self):
        element = getattr(self.currentwidget, 'jsondata', None)
        if not element:
            return

        screen = self.layoutdict['screens'][self.current_screen]
        for section in ('labels', 'inputs', 'displays', 'buttons'):
            # This one, and not another one with the same text
            screen[section][:] = [other for other in screen[section] if other is not element]

        self.reinitScreen()

    def mousePressEvent(self, event):
        if options.simulation_mode and options.mode_edit:
            self.currentwidget = None
            widget = widgets.QApplication.widgetAt(gui.QCursor.pos())
            # The element of the screen which holds this widget
            while widget is not None and not getattr(widget, 'ismovable', False):
                widget = widget.parent()

            if event.button() == core.Qt.RightButton:
                self.currentwidget = widget
                popmenu = widgets.QMenu(self)
                commands = {popmenu.addAction(_("Add button")): self.addButton,
                            popmenu.addAction(_("Add label")): self.addLabel}

                if self.parser == 'json':
                    if isinstance(widget, LabelWidget):
                        commands[popmenu.addAction(_("Rename label"))] = self.renameLabel
                        commands[popmenu.addAction(_("Change color"))] = self.changeLabelColor
                    if widget is not None:
                        popmenu.addSeparator()
                        commands[popmenu.addAction(_("Remove element"))] = self.removeElement

                command = commands.get(popmenu.exec_(gui.QCursor.pos()))
                popmenu.deleteLater()
                if command:
                    # Once this event is finished: the screen which receives it is drawn again
                    core.QTimer.singleShot(0, command)

            if event.button() == core.Qt.LeftButton:
                self.mouseOldX = event.globalX()
                self.mouseOldY = event.globalY()
                if widget not in self.movingwidgets:
                    # Ctrl to select several elements
                    if widget is None or not event.modifiers() & core.Qt.ControlModifier:
                        for mv in self.movingwidgets:
                            mv.toggle_selected(False)
                        self.movingwidgets = []
                    if widget is not None:
                        self.movingwidgets.append(widget)
                        widget.toggle_selected(True)
        else:
            if event.button() == core.Qt.LeftButton:
                self.sliding = True
                self.mouseOldX = event.globalX()
                self.mouseOldY = event.globalY()
                return

    def mouseReleaseEvent(self, event):
        if options.simulation_mode:
            if event.button() == core.Qt.RightButton:
                self.movingwidgets = []

        if event.button() == core.Qt.LeftButton:
            self.sliding = False

    def mouseMoveEvent(self, event):
        if options.simulation_mode and options.mode_edit:
            # Some widgets also receive the moves without any button pressed
            if len(self.movingwidgets) and event.buttons() & core.Qt.LeftButton:
                sizemodifier = widgets.QApplication.keyboardModifiers() == core.Qt.ControlModifier
                ratiomodifier = widgets.QApplication.keyboardModifiers() == core.Qt.ShiftModifier
                mouseX = event.globalX() - self.mouseOldX
                mouseY = event.globalY() - self.mouseOldY
                self.mouseOldX = event.globalX()
                self.mouseOldY = event.globalY()
                for mw in self.movingwidgets:
                    if sizemodifier:
                        mw.resize(mw.width() + mouseX, mw.height() + mouseY)
                    elif ratiomodifier and 'change_ratio' in dir(mw):
                        mw.change_ratio(mouseX)
                    else:
                        mw.move(mw.pos().x() + mouseX, mw.pos().y() + mouseY)
            return

        if self.sliding:
            mouseX = event.globalX() - self.mouseOldX
            mouseY = event.globalY() - self.mouseOldY
            self.mouseOldX = event.globalX()
            self.mouseOldY = event.globalY()
            self.scrollarea.verticalScrollBar().setValue(self.scrollarea.verticalScrollBar().value() - mouseY)
            self.scrollarea.horizontalScrollBar().setValue(self.scrollarea.horizontalScrollBar().value() - mouseX)

    def setRefreshTime(self, value):
        self.refreshtime = value

    def keyPressEvent(self, event):
        if event.key() == core.Qt.Key_Plus:
            self.zoomin_page()
        elif event.key() == core.Qt.Key_Minus:
            self.zoomout_page()
        else:
            event.ignore()
            return

        event.accept()

    def stop_auto_fit(self):
        self.auto_fit = False
        # The zoom can also come from the keyboard
        button = getattr(options.main_window, 'fitbutton', None)
        if button:
            button.setChecked(False)

    def zoomin_page(self):
        self.stop_auto_fit()
        self.rescale(max(math.ceil(self.uiscale) - 1, LARGEST_ZOOM))

    def zoomout_page(self):
        self.stop_auto_fit()
        self.rescale(min(math.floor(self.uiscale) + 1, SMALLEST_ZOOM))

    def set_auto_fit(self, enabled):
        self.auto_fit = enabled
        self.fit_screen()

    def fit_screen(self):
        """Draw the screen again if its size does not match the one of the window."""
        if self.reconnecting:
            # The elements of the screen wait for a response
            self.fit_timer.start()
        elif self.panel and self.auto_fit:
            self.rescale(self.get_fitted_scale())

    def get_fitted_scale(self):
        width, height = screen_size(self.xmlscreen[self.current_screen])
        available = self.scrollarea.maximumViewportSize()
        return fitted_scale(width, height, available.width() - SCREEN_MARGIN, available.height() - SCREEN_MARGIN,
                            self.scrollarea.verticalScrollBar().sizeHint().width())

    def rescale(self, scale):
        """Change the size of the screen only: nothing is sent, the values and what the user typed are kept."""
        if scale == self.uiscale:
            return
        self.uiscale = scale
        if not self.panel:
            return

        sections = ("displaydict", "inputdict")
        contents = [[self.get_content(data) for request in getattr(self, section).values() for data in request.data]
                    for section in sections]
        refreshing = self.timer.isActive()
        updatelog = self.updatelog
        bars = (self.scrollarea.verticalScrollBar(), self.scrollarea.horizontalScrollBar())
        positions = [bar.value() / max(bar.maximum(), 1) for bar in bars]

        self.allow_parameters_update = False
        try:
            self.init(self.current_screen)
        finally:
            self.allow_parameters_update = True
        self.updatelog = updatelog

        # The elements are always created in the same order
        for section, saved in zip(sections, contents):
            new = [data for request in getattr(self, section).values() for data in request.data]
            for data, content in zip(new, saved):
                self.set_content(data, content)
        for bar, position in zip(bars, positions):
            bar.setValue(round(position * bar.maximum()))
        if refreshing:
            self.timer.start(options.refreshrate)

    @staticmethod
    def get_content(data):
        text = data.widget.currentIndex() if data.is_combo else data.widget.text()
        return text, data.widget.styleSheet()

    @staticmethod
    def set_content(data, content):
        text, style = content
        if data.is_combo:
            data.widget.setCurrentIndex(text)
        else:
            data.widget.setText(text)
        data.widget.setStyleSheet(style)

    def init(self, screen, logfile=None):
        if logfile is not None:
            self.logfile = logfile
        self.updatelog = True
        if self.panel:
            self.layout.removeWidget(self.panel)
            self.panel.hide()
            # Not now: one of its elements can be receiving the event which changes the screen
            self.panel.deleteLater()
            self.panel = None
        self.movingwidgets = []
        self.currentwidget = None

        if not screen:
            return False

        scr_init = self.initScreen(screen)
        if self.panel:
            self.layout.addWidget(self.panel)
        return scr_init

    def command_editor(self):
        editor = EcuCommand(self, self.ecurequestsparser, self.sds)
        editor.exec_()

    def hexeditor(self):
        self.dialogbox = widgets.QWidget()
        wlayout = widgets.QVBoxLayout()   
        appIcon = gui.QIcon(PATH_PNG_ODB)
        self.dialogbox.setWindowIcon(appIcon)
        self.dialogbox.setWindowTitle(version.__appname__)
        diaglabel = widgets.QLabel(_("Diagnotic session"))
        inputlabel = widgets.QLabel(_("Input"))
        outputlabel = widgets.QLabel(_("Output"))

        diaglabel.setAlignment(core.Qt.AlignCenter)
        inputlabel.setAlignment(core.Qt.AlignCenter)
        outputlabel.setAlignment(core.Qt.AlignCenter)

        self.diagsession = widgets.QComboBox()
        use_available_width(self.diagsession)
        rqsts = self.ecurequestsparser.requests.keys()
        self.request_editor_sds = {}

        self.diagsession.addItem(_("None"))
        self.request_editor_sds[_("None")] = ""

        for diag in rqsts:
            if "start" in diag.lower() and "session" in diag.lower() and 'diag' in diag.lower():

                sds = self.ecurequestsparser.requests[diag]

                if u'Session Name' in sds.sendbyte_dataitems:
                    session_names = self.ecurequestsparser.data[u'Session Name']
                    for name in session_names.items.keys():
                        sds_stream = " ".join(sds.build_data_stream({u'Session Name': name}))
                        name = name + "[" + sds_stream + "]"
                        self.request_editor_sds[name] = sds_stream
                        self.diagsession.addItem(name)
                    print(sds.sendbyte_dataitems[u'Session Name'])

        if len(self.request_editor_sds) == 1:
            for k, v in self.sds.items():
                self.diagsession.addItem(k)
                self.request_editor_sds[k] = v

        self.input = widgets.QLineEdit()
        self.input.returnPressed.connect(self.send_manual_cmd)
        self.output = widgets.QLineEdit()
        self.output.setReadOnly(True)
        hexvalidaor = core.QRegExp("^[\\s0-9a-fA-F]+")
        rev = gui.QRegExpValidator(hexvalidaor, self)
        self.input.setValidator(rev)
        wlayout.addWidget(diaglabel)
        wlayout.addWidget(self.diagsession)
        wlayout.addWidget(inputlabel)
        wlayout.addWidget(self.input)
        wlayout.addWidget(outputlabel)
        wlayout.addWidget(self.output)
        self.dialogbox.setLayout(wlayout)
        self.dialogbox.setMinimumWidth(420)
        self.dialogbox.show()

    def changeSDS(self, qttext):
        diagsession = self.sds[qttext]
        self.defaultdiagsessioncommand = diagsession
        self.sendElm(diagsession)

    def send_manual_cmd(self):
        diagmode = self.diagsession.currentText()
        if diagmode:
            rq = self.request_editor_sds[diagmode]
            if rq:
                self.sendElm(rq)

        command = self.input.text()
        ascii_cmd = str(command).upper().replace(" ", "")
        output = self.sendElm(ascii_cmd)
        self.output.setText(output)

    def setCanLine(self, line):
        self.canline = line
        self.initELM()

    def initELM(self):
        # The ECU can have left its session since the last connection: open it again
        self.currentsession = ""
        connection_status = self.ecurequestsparser.connect_to_hardware(self.canline)
        if not connection_status:
            if self.ecurequestsparser.connection_error:
                message = self.ecurequestsparser.connection_error
            elif self.ecurequestsparser.ecu_protocol.upper() in ("KWP2000", "ISO8"):
                message = _("Cannot connect to ECU")
            else:
                message = _("Protocol not supported")
            self.logview.append("<font color='red'>" + message + "</font>")
            if self.main_protocol_status:
                self.main_protocol_status.setText("")
            return

        if self.main_protocol_status:
            if getattr(options.elm, "is_doip_device", False) is True:
                self.startDiagnosticSession()
                address = options.elm.target_address
                self.main_protocol_status.setText("DoIP @ 0x%04X" % address)
            elif self.ecurequestsparser.ecu_protocol.upper() == "CAN":
                self.startDiagnosticSession()
                txrx = "(Tx0x%s/Rx0x%s)@%iK" % (self.ecurequestsparser.ecu_send_id,
                                                self.ecurequestsparser.ecu_recv_id,
                                                self.ecurequestsparser.baudrate / 1000)
                self.main_protocol_status.setText("CAN " + txrx)
            elif self.ecurequestsparser.ecu_protocol.upper() == "KWP2000":
                self.startDiagnosticSession()
                self.main_protocol_status.setText("KWP @ " + self.ecurequestsparser.funcaddr)
            elif self.ecurequestsparser.ecu_protocol.upper() == "ISO8":
                self.main_protocol_status.setText("ISO8 @ " + self.ecurequestsparser.funcaddr)
            elif self.ecurequestsparser.ecu_protocol.upper() == "DOIP":
                self.startDiagnosticSession()
                self.main_protocol_status.setText("DoIP @ " + self.ecurequestsparser.funcaddr)
            else:
                self.main_protocol_status.setText("??? @ " + self.ecurequestsparser.funcaddr)
                print(_("Protocol not supported: ") + self.ecurequestsparser.ecu_protocol)

    def initJSON(self):
        self.layoutdict = None
        layoutfile = "./json/" + os.path.basename(self.ddtfile) + ".layout"
        targetsfile = "./json/" + os.path.basename(self.ddtfile) + ".targets"
        if os.path.exists(layoutfile):
            jsfile = open(layoutfile, "r")
            jsondata = jsfile.read()
            jsfile.close()
        else:
            zf = zipfile.ZipFile(options.zip_file, mode='r')
            layoutfile = os.path.basename(self.ddtfile) + ".layout"
            jsondata = zf.read(layoutfile)
        if os.path.exists(targetsfile):
            jsfile = open(targetsfile, "r")
            self.targetsdata = json.loads(jsfile.read())
            jsfile.close()
        else:
            # Fallback to main database (if zipped ECU)
            tgt = options.main_window.ecu_scan.ecu_database.getTargetsByHref(os.path.basename(self.ddtfile))
            if tgt:
                self.targetsdata = []
                for t in tgt:
                    self.targetsdata.append(t.dump())
            else:
                self.targetsdata = None

        self.layoutdict = json.loads(jsondata)

        if self.layoutdict is None:
            return

        self.categories = self.layoutdict['categories']
        self.xmlscreen = self.layoutdict['screens']

    def clearAll(self):
        self.categories = {}
        self.xmlscreen = {}
        self.parser = ''
        self.tester_presend_command = ""
        self.movingwidgets = []
        self.sliding = False
        self.sds = {}
        options.main_window.sdsready = False
        options.main_window.sdscombo.clear()

    def initXML(self):
        self.clearAll()

        if '.json' in self.ddtfile:
            self.parser = 'json'
            self.ecurequestsparser = EcuFile(self.ddtfile, True)
            self.initJSON()
        else:
            self.parser = 'xml'
            xdom = xml.dom.minidom.parse(self.ddtfile)
            xdoc = xdom.documentElement

            if not xdoc:
                print(_("XML file not found : ") + self.ddtfile)
                return

            self.ecurequestsparser = EcuFile(self.ddtfile, True)

            target = self.getChildNodesByName(xdoc, u"Target")[0]
            if not target:
                self.logview.append(_("Invalid DDT file"))
                return

            self.categories, screens = getScreens(target)
            self.xmlscreen = {name: node for name, (node, _js_screen) in screens.items()}

        if self.ecurequestsparser.funcaddr == '00':
            self.tester_presend_command = ""
            return

        # The ECUs on Ethernet only speak UDS
        self.defaultdiagsessioncommand = "1003" if self.ecurequestsparser.ecu_protocol == "DOIP" else "10C0"

        self.default_session = _("After sales (default)") + " [%s]" % self.defaultdiagsessioncommand
        options.main_window.sdscombo.addItem(self.default_session)
        self.sds[self.default_session] = self.defaultdiagsessioncommand

        # Init startDiagnosticSession combo
        for reqname, request in self.ecurequestsparser.requests.items():
            uppername = reqname.upper()
            if "START" in uppername and "DIAG" in uppername and "SESSION" in uppername:
                sessionnamefound = False
                for di in request.sendbyte_dataitems.keys():
                    dataitemnameupper = di.upper()
                    if u"SESSION" in dataitemnameupper and u"NAME" in dataitemnameupper:
                        ecu_data = self.ecurequestsparser.data[di]
                        for dataname, dataitem in ecu_data.items.items():
                            datastream = request.build_data_stream({di: dataname})
                            sdsrequest = ''.join(datastream)
                            dataname += u" [" + sdsrequest + u"]"
                            options.main_window.sdscombo.addItem(dataname)
                            self.sds[dataname] = sdsrequest
                            sessionnamefound = True

                if len(request.sendbyte_dataitems) == 0 or not sessionnamefound:
                    sdsrequest = "".join(request.build_data_stream({}))
                    dataname = reqname + u" [" + sdsrequest + u"]"
                    options.main_window.sdscombo.addItem(dataname)
                    self.sds[dataname] = sdsrequest

        for i in range(0, options.main_window.sdscombo.count()):
            itemname = options.main_window.sdscombo.itemText(i)
            if u'EXTENDED' in itemname.upper():
                options.main_window.sdscombo.setCurrentIndex(i)
                self.defaultdiagsessioncommand = self.sds[itemname]
                break

        options.main_window.sdsready = True
        self.initELM()

        reqk = self.ecurequestsparser.requests.keys()
        # KWP2000 (K-line) sessions time out after ~5 s idle too, so keep them alive as well
        if self.ecurequestsparser.ecu_protocol in ('CAN', 'KWP2000', 'DOIP'):
            self.tester_presend_command = {'CAN': '3E01', 'DOIP': '3E00'}.get(
                self.ecurequestsparser.ecu_protocol, '3E')
            for k in reqk:
                if "tester" in k.lower() and "present" in k.lower():
                    self.tester_presend_command = self.ecurequestsparser.requests[k].sentbytes
                    break

    def sendElm(self, command, auto=False, force=False):
        if isinstance(command, bytes):
            command = command.decode("utf-8")
        elif not isinstance(command, str):
            command = str(command)

        elm_response = '00 ' * 70
        if not options.simulation_mode:
            if not options.elm.connectionStat():
                options.main_window.setConnected(False)
                self.logview.append(_("Connection to ELM lost, trying to reconnect..."))
                # The window still receives its events during this time
                self.reconnecting = True
                try:
                    reconnected = reconnect_elm()
                finally:
                    self.reconnecting = False
                if reconnected:
                    if not options.elm.connectionStatus:
                        self.logview.append(_("Cannot reconnect..."))
                        return
                    # Must reinit ELM
                    self.initELM()
                    options.main_window.setConnected(True)

            if command.startswith('10'):
                self.logview.append('<font color=blue>' + _(
                    'Switching to session mode') + '</font> <font color=orange>%s</font>' % command)
                options.elm.request(command, cache=False)
                return

            if not force and not options.promode:
                # Allow read only modes
                if command[0:2] in options.safe_commands:
                    elm_response = options.elm.request(command, cache=False)
                    txt = '<font color=blue>' + _('Sending ELM request :') + '</font>'
                else:
                    txt = '<font color=green>' + _('Blocked ELM request :') + '</font>'
                    elm_response = "BLOCKED"
            else:
                # Pro mode *Watch out*
                elm_response = options.elm.request(command, cache=False)
                txt = '<font color=red>' + _('Sending ELM request:') + '</font>'
        else:
            if (
                self.ecurequestsparser.ecuname.upper().startswith("DDCR")
                and self.ecurequestsparser.ecu_protocol.upper() == "KWP2000"
                and self.ecurequestsparser.funcaddr.upper() == "7A"
                and command.replace(" ", "").upper() in ("21A1", "21A2", "21A7", "21C9")
            ):
                command = command.replace(" ", "").upper()
                if command == "21A1":
                    elm_response = "61 A1 00 00 80 0C 00 00 00 00 8F 0B" + " 00" * 16
                elif command == "21A2":
                    elm_response = (
                        "61 A2 00 00 70 0B 72 0B 72 0B D9 03 E8 03 "
                        "28 23 00 00 B8 5E 00 60 00 00 00 00 B8 0B"
                    )
                elif command == "21A7":
                    elm_response = "61 A7 80 0C" + " 00" * 24
                elif command == "21C9":
                    elm_response = (
                        "61 C9" + " 00" * 21 + " 10 01 DF 00 01 00"
                    )
            elif "1902" in command:
                elm_response = "59 40 FF 01 00 28 40 01 00 28 40 02 25 12 40 02 25 14 40 02 56 44 02 12 01 24 02 12 01 44 02 12 06 44 02 29 93 14 02 29 99 74 00 30 16 64 00 30 26 64 00 30 36 64 00 30 46 64 00 30 06 64 02 42 51 24 02 42 51 14 02 42 51 34 02 42 54 94 00 48 71 24 00 48 71 14 00 48 71 34 00 48 87 34 00 48 87 24 00 54 41 55 02 08 0F 15 02 08 0F 15 00 34 03 14 00 34 03 84 00 33 53 14 00 33 53 84 00 01 63 84 02 26 92 45 00 38 02 F4 00 38 03 16 80 38 00 94 00 67 11 24 00 67 10 94 00 67 21 24 00 67 20 94 00 67 31 24 00 67 30 94 00 67 41 24 00 67 40 94 01 20 51 24 02 42 AF 15 02 42 AF 04 02 14 61 14 02 14 64 94 00 62"
            # Only test data
            if self.ecurequestsparser.ecu_send_id == "745":
                if "2144" in command:
                    elm_response = "61 44 0A 00 24 14 0F 14 14 12 01 06 08 0A 0C 16 01 0E 10 14 32 14 0A FF FF FF FF"
                if "210B" in command:
                    elm_response = "61 0B 02 00 6C 10 80 00 02 01 02 01 02 00 00 05 FF FF FF FF"
                if "2147" in command:
                    elm_response = "61 47 00 30 50 50 20 1E 0A 20 FF FF FF"
                if "2126" in command:
                    elm_response = "61 26 14 0F 1C 28 64 5A 50 46 3C 32 28 1E 14 0A 00 5A 0A FF"
                if "2125" in command:
                    elm_response = "61 25 1E 0A 4C 87 14 40 14 06 0F FF FF"
                if "216B" in command:
                    elm_response = "61 6B 10 00"
            if '210A' in command:
                elm_response = "61 0A 16 32 32 02 58 00 B4 3C 3C 1E 3C 0A 0A 0A 0A 01 2C 5C 61 67 B5 BB C1 0A 5C"
            elif "17FF00" in command:
                # Test for ACU4
                elm_response = "57 06 90 07 41 90 08 41 90 42 52 90 08 42 90 07 42 90 7C 40"
                elm_response = "57 01 56 07 4D 00 00"
                # Test for EDC16
                # elm_response = "57 02 05 34 68 06 70 4F 09 A4 09 A4 17"
            elif "17FFFF" in command:
                elm_response = "7F 57 12"
            txt = '<font color=green>' + _('Sending simulated ELM request :') + '</font>'

            if not force and not options.promode:
                # Allow read only modes
                if command[0:2] not in options.safe_commands:
                    elm_response = "BLOCKED"

        if not auto or options.log_all:
            self.logview.append(txt + command)

        if elm_response.startswith('WRONG') and (not auto or options.log_all):
            self.logview.append("<font color=red>" + _('Bad ELM response :') + "</font> " + elm_response)

        if not auto or options.log_all:
            self.logview.append(_('ELM response : ') + elm_response)

        return elm_response

    def getChildNodesByName(self, parent, name):
        nodes = []
        for node in parent.childNodes:
            if node.nodeType == node.ELEMENT_NODE and node.localName == name:
                nodes.append(node)
        return nodes

    def reinitScreen(self):
        self.init(self.current_screen)

    def fit_width(self):
        """Use the full width of the window, or the one of the screen if it is larger."""
        if not self.panel:
            return
        if self.auto_fit and self.get_fitted_scale() != self.uiscale:
            self.fit_timer.start()
        available = self.scrollarea.maximumViewportSize()
        width = available.width()
        if self.height() > available.height():
            width -= self.scrollarea.verticalScrollBar().sizeHint().width()
        # The layout resizes the panel, without changing the width kept in the ECU file
        self.resize(max(width, self.panel.content_width + SCREEN_MARGIN), self.height())

    def initScreen(self, screen_name):
        self.movingwidgets = []
        self.sliding = False
        self.current_screen = screen_name
        self.presend = []
        self.timer.stop()

        try:
            self.timer.timeout.disconnect()
        except Exception:
            pass

        if screen_name not in self.xmlscreen.keys():
            self.current_screen = ''
            return False

        screen = self.xmlscreen[screen_name]
        if self.auto_fit:
            self.uiscale = self.get_fitted_scale()

        self.panel = ScreenWidget(self, self.uiscale)

        if self.parser == 'xml':
            self.panel.initXML(screen)
        else:
            self.panel.initJson(screen)

        self.setContentsMargins(0, 0, 0, 0)
        self.resize(self.panel.content_width + SCREEN_MARGIN, self.panel.screen_height + SCREEN_MARGIN)
        self.fit_width()

        self.drawLabels(screen)
        self.drawDisplays(screen)
        self.drawInputs(screen)
        self.drawButtons(screen)
        self.updateDisplays(True)
        self.timer.timeout.connect(self.updateDisplays)
        return True

    def drawDisplays(self, screen):
        self.displaydict = {}
        if self.parser == 'xml':
            displays = self.getChildNodesByName(screen, "Display")

            for disp in displays:
                displaywidget = DisplayWidget(self.panel, self.uiscale, self.ecurequestsparser)
                displaywidget.initXML(disp, self.displaydict)
        else:
            displays = screen['displays']
            for disp in displays:
                displaywidget = DisplayWidget(self.panel, self.uiscale, self.ecurequestsparser)
                displaywidget.initJson(disp, self.displaydict)

    def drawButtons(self, screen):
        global smap
        self.button_requests = {}
        self.button_messages = {}
        if self.parser == 'xml':
            buttons = self.getChildNodesByName(screen, "Button")
            button_count = 0

            for button in buttons:
                qbutton = ButtonRequest(self.panel, self.uiscale, self.ecurequestsparser, button_count)
                qbutton.initXML(button)
                button_count += 1

                # Get messages
                for message in qbutton.messages:
                    messagetext = message.getAttribute("Text")
                    if not messagetext:
                        continue
                    if qbutton.butname not in self.button_messages:
                        self.button_messages[qbutton.butname] = []
                    self.button_messages[qbutton.butname].append(messagetext)

                # Get requests to send
                send = self.getChildNodesByName(button, "Send")
                if send:
                    sendlist = []
                    for snd in send:
                        smap = {}
                        delay = snd.getAttribute("Delay")
                        reqname = snd.getAttribute("RequestName")
                        smap['Delay'] = delay
                        smap['RequestName'] = reqname
                        sendlist.append(smap)
                    self.button_requests[qbutton.butname] = sendlist
                    tooltiptext = ''
                    for k in smap.keys():
                        tooltiptext += smap[k] + '\n'
                    tooltiptext = tooltiptext[0:-1]
                    qbutton.setToolTip(tooltiptext)

                qbutton.clicked.connect(lambda state, btn=qbutton.butname: self.buttonClicked(btn))
        else:
            button_count = 0
            for button in screen['buttons']:
                qbutton = ButtonRequest(self.panel, self.uiscale, self.ecurequestsparser, button_count)
                qbutton.initJson(button)
                button_count += 1

                # Empty in most of the converted databases
                messages = [message for message in qbutton.messages if message]
                if messages:
                    self.button_messages[qbutton.uniquename] = messages

                if 'send' in button:
                    sendlist = button['send']
                    self.button_requests[qbutton.uniquename] = sendlist

                qbutton.clicked.connect(lambda state, btn=qbutton.uniquename: self.buttonClicked(btn))

    def drawLabels(self, screen):
        labeldict = {}
        if self.parser == 'xml':
            labels = self.getChildNodesByName(screen, "Label")
            for label in labels:
                qlabel = LabelWidget(self.panel, self.uiscale)
                qlabel.initXML(label)
                labeldict[qlabel] = qlabel.area
        else:
            for label in screen['labels']:
                qlabel = LabelWidget(self.panel, self.uiscale)
                qlabel.initJson(label)
                labeldict[qlabel] = qlabel.area

        # Raise the small labels so they're not hidden by bigger ones
        for key, value in [(k, labeldict[k]) for k in sorted(labeldict, key=labeldict.get, reverse=True)]:
            key.setParent(self.panel)
            key.raise_()

    def drawInputs(self, screen):
        self.inputdict = {}
        if self.parser == 'xml':
            inputs = self.getChildNodesByName(screen, "Input")
            for inp in inputs:
                inputwidget = InputWidget(self.panel, self.uiscale, self.ecurequestsparser)
                inputwidget.initXML(inp, self.inputdict)
        else:
            for inp in screen['inputs']:
                inputwidget = InputWidget(self.panel, self.uiscale, self.ecurequestsparser)
                inputwidget.initJson(inp, self.inputdict)

    def buttonClicked(self, txt):
        if txt not in self.button_requests:
            self.logview.append(u"<font color=red>" + _("Button request not found : ") + txt + u"</font>")
            return

        if txt in self.button_messages:
            messages = self.button_messages[txt]
            for message in messages:
                msgbox = widgets.QMessageBox()
                appIcon = gui.QIcon(PATH_PNG_ODB)
                msgbox.setWindowIcon(appIcon)
                msgbox.setWindowTitle(version.__appname__)
                msgbox.setIcon(widgets.QMessageBox.Information)
                msgbox.setText(message)
                msgbox.exec_()

        # Some files have a send without request nor delay: DDT2000 skips it
        request_list = [req for req in self.button_requests[txt] if req['RequestName']]
        for req in request_list:
            # Look at all of them first: send nothing rather than a part of the commands
            if self.ecurequestsparser.get_request(req['RequestName']) is None:
                self.logview.append(_("Unknown request ") + req['RequestName'])
                self.logview.append(_("Command aborted "))
                return

        for req in request_list:
            request_delay = float(req['Delay'].encode('ascii'))
            request_name = req['RequestName']
            self.logview.append(u'<font color=purple>' + _('Sending request :') + '</font>' + request_name)

            ecu_request = self.ecurequestsparser.get_request(request_name)
            sendbytes_data_items = ecu_request.sendbyte_dataitems
            rcvbytes_data_items = ecu_request.dataitems

            elm_data_stream = ecu_request.get_formatted_sentbytes()

            logdict = {}
            for k in sendbytes_data_items.keys():
                dataitem = sendbytes_data_items[k]

                if request_name not in self.inputdict:
                    # Simple command with no user parameters
                    continue

                inputdict = self.inputdict[request_name]
                data = inputdict.getDataByName(k)

                if data is None:
                    # Keep values provided by sentbytes
                    # Confirmed with S3000 ECU request "ReadMemoryByAddress" value "MEMSIZE"
                    continue

                widget = data.widget
                ecu_data = data.data
                is_combo_widget = data.is_combo

                newval = ""
                if not is_combo_widget:
                    # Get input string from user line edit
                    input_value = widget.text()
                    newval = input_value
                else:
                    # Get value from user input combo box
                    combo_value = widget.currentText()
                    newval = combo_value
                    input_value = ecu_data.getItemValue(combo_value)
                try:
                    elm_data_stream = ecu_data.setValue(input_value, elm_data_stream, dataitem,
                                                    ecu_request.ecu_file.endianness)
                except Exception:
                    error = _("Value error of this stuff need a bypass gateway maybe.")
                    options.main_window.logview.append("<font color='red'>" + error + "</font>")
                    return

                logdict[dataitem.name] = newval

                if not elm_data_stream:
                    widget.setStyleSheet("background-color: red;color: black")
                    self.logview.append(_("Request aborted (look at red paramters entries): ") + str(input_value))
                    return

                widget.setStyleSheet("background-color: white;color: black")

            # Manage delay
            blocked = False
            self.logview.append(_("Delay") + " %d ms" % request_delay)
            time.sleep(request_delay / 1000.0)
            # Then show received values
            elm_response = self.sendElm(' '.join(elm_data_stream))
            if elm_response == "BLOCKED":
                msgbox = widgets.QMessageBox()
                appIcon = gui.QIcon(PATH_PNG_ODB)
                msgbox.setWindowIcon(appIcon)
                msgbox.setWindowTitle(_("For your safety"))
                msgbox.setIcon(widgets.QMessageBox.Warning)
                msgbox.setText(_("<center>BLOCKED COMMAND</center>\nActivate expert mode to unlock"))
                msgbox.exec_()
                blocked = True

            if self.logfile is not None and len(logdict) > 0:
                self.logfile.write("\t@ " + datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3] + "\n")
                if not blocked:
                    self.logfile.write("\t%s: \n\t\t" % _("Writing parameter"))
                else:
                    self.logfile.write("\t%s: \n\t\t" % _("Blocked writing parameter"))
                self.logfile.write(json.dumps(logdict))
                self.logfile.write("\n")
                self.logfile.flush()

            if blocked:
                return

            for key in rcvbytes_data_items.keys():
                if request_name in self.displaydict:
                    data_item = rcvbytes_data_items[key]
                    dd_ecu_data = self.ecurequestsparser.data[key]
                    value = dd_ecu_data.getDisplayValue(elm_response, data_item, self.ecurequestsparser.endianness)
                    dd_request_data = self.displaydict[request_name]
                    data = dd_request_data.getDataByName(key)

                    if value is None:
                        if data:
                            data.widget.setStyleSheet("background-color: red;color: black")
                        value = _("Invalid")
                    else:
                        if data:
                            data.widget.setStyleSheet("background-color: white;color: black")

                    if data:
                        data.widget.setText(value.replace('\0', '') + ' ' + dd_ecu_data.unit)

        # Give some time to ECU to refresh parameters
        time.sleep(0.1)
        # Want to show result in log
        self.updatelog = True
        self.updateDisplays()

    def startDiagnosticSession(self, sds=""):
        if sds == "":
            sds = self.defaultdiagsessioncommand

        if self.currentsession == sds:
            return

        self.logview.append('<font color=blue>' + _('ECU uses SDS ') + '</font> <font color=orange>%s</font>' % sds)

        if self.ecurequestsparser.ecu_protocol in ("CAN", "DOIP"):
            if not options.simulation_mode:
                options.elm.start_session_can(sds)
            self.currentsession = sds
        elif self.ecurequestsparser.ecu_protocol == "KWP2000":
            if not options.simulation_mode:
                options.elm.start_session_iso(sds)
            self.currentsession = sds

    def getRequest(self, requests, reqname):
        if reqname in requests:
            return requests[reqname]
        for req in requests:
            if req.upper() == reqname.upper():
                return requests[req]
        return None

    def prepare_recording(self):
        self.record_values = []
        self.record_keys = []
        units = {}
        self.record_time = time.time()

        for request_name in self.displaydict.keys():
            request_data = self.displaydict[request_name]
            request = request_data.request
            if request.manualsend:
                continue

            for data_struct in request_data.data:
                ecu_data = data_struct.data
                data_item = request.dataitems[ecu_data.name]
                self.record_keys.append(data_item.name)
                units[data_item.name] = ecu_data.unit

        first_entry = []
        first_entry.append("Time (ms)")
        for key in self.record_keys:
            first_entry.append(key + "(" + units[key] + ")")

        self.record_values.append(first_entry)

    def get_record_size(self):
        return len(self.record_values)

    def export_record(self, filename):
        f = open(filename, "w")
        for line in self.record_values:
            f.write(';'.join(line))
            f.write("\n")

    def updateDisplays(self, update_inputs=False):
        if not self.panel:
            return

        if not self.allow_parameters_update:
            return
        start_time = time.time()
        # <Screen> <Send/> <Screen/> tag management
        # Manage pre send commands

        self.startDiagnosticSession()

        if not options.auto_refresh:
            for sendcom in self.panel.presend:
                delay = float(sendcom['Delay'])
                req_name = sendcom['RequestName']

                time.sleep(delay / 1000.)
                request = self.getRequest(self.ecurequestsparser.requests, req_name)
                if not request:
                    self.logview.append(_("Cannot call request ") + req_name)
                    continue
                self.sendElm(request.sentbytes, True)

        self.recorddict = {}
        for request_name in self.displaydict.keys():
            self.updateDisplay(request_name, update_inputs)

        if options.auto_refresh:
            elapsed_time = time.time() - self.record_time
            current_time = '{:.3f}'.format(elapsed_time * 1000.0)
            lst = []
            lst.append(current_time)
            for key in self.record_keys:
                if key in self.recorddict.keys():
                    if key in self.recorddict:
                        lst.append(self.recorddict[key])
                    else:
                        lst.append("N/A")
            self.record_values.append(lst)

        elapsed_time = time.time() - start_time
        if self.infobox:
            text = _("Update time")
            self.infobox.setText(f'{text} {elapsed_time * 1000.0:.3f} ms')
        # Stop log
        self.updatelog = False
        if options.auto_refresh:
            self.timer.start(options.refreshrate)

    def updateDisplay(self, request_name, update_inputs=False):
        request_data = self.displaydict[request_name]
        request = request_data.request

        if request.manualsend:
            return

        ecu_bytes_to_send = request.sentbytes.encode('ascii')
        elm_response = self.sendElm(ecu_bytes_to_send, True)

        # Test data for offline test, below is UCT_X84 (roof) parameter misc timings and values
        # elm_response = "61 0A 16 32 32 02 58 00 B4 3C 3C 1E 3C 0A 0A 0A 0A 01 2C 5C 61 67 B5 BB C1 0A 5C"
        # Test data for DAE_X84
        # elm_response = "61 01 0E 0E FF FF 70 00 00 00 00 01 11 64 00 00 EC 00 00 00"
        # elm_response = "61 08 F3 0C 48 00 00 00 00 F3 0C 48 00 00 00 00 00 00 00 00 00 00 00 FF 48 FF FF"
        logdict = {}
        for data_struct in request_data.data:
            qlabel = data_struct.widget
            ecu_data = data_struct.data
            data_item = request.dataitems[ecu_data.name]
            value = ecu_data.getDisplayValue(elm_response, data_item, request.ecu_file.endianness)

            if value is None:
                qlabel.setStyleSheet("background-color: red;color: black")
                value = "NO DATA"
            else:
                qlabel.resetDefaultStyle()

            out_value = "N/A"
            if value is not None:
                out_value = value

            logdict[data_item.name] = out_value

            if options.auto_refresh:
                self.recorddict[data_item.name] = out_value.replace(".", ",")

            # Linux draws a box for each null character. The fields keep them: they are sent to the ECU
            qlabel.setText(value.replace('\0', '') + ' ' + ecu_data.unit)

            if update_inputs:
                for inputkey in self.inputdict:
                    input = self.inputdict[inputkey]
                    if ecu_data.name in input.datadict:
                        data = input.datadict[ecu_data.name]
                        if not data.is_combo:
                            data.widget.setText(value)
                        else:
                            combovalueindex = -1
                            for i in range(data.widget.count()):
                                itemname = data.widget.itemText(i)
                                if itemname == value:
                                    combovalueindex = i
                                    break

                            if combovalueindex != -1:
                                data.widget.setCurrentIndex(combovalueindex)

        if self.updatelog and self.logfile is not None:
            self.logfile.write("\t@ " + datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3] + "\n")
            self.logfile.write("\tScreen : " + self.pagename + "\tRequest : " + request_name + "\n")
            string = json.dumps(logdict)
            self.logfile.write(u"\t\t" + string)
            self.logfile.write("\n")
            self.logfile.flush()

    def setCanTimeout(self):
        if not options.simulation_mode:
            options.elm.set_can_timeout(options.cantimeout)

    def clearDTC(self):
        self.logview.append(_("Clearing DTC information"))

        if "ClearDiagnosticInformation.All" in self.ecurequestsparser.requests:
            req = self.ecurequestsparser.requests["ClearDiagnosticInformation.All"]
            request = req.sentbytes
        elif "ClearDTC" in self.ecurequestsparser.requests:
            req = self.ecurequestsparser.requests["ClearDTC"]
            request = req.sentbytes
        elif "Clear Diagnostic Information" in self.ecurequestsparser.requests:
            req = self.ecurequestsparser.requests["Clear Diagnostic Information"]
            request = req.sentbytes
        else:
            self.logview.append(_("No ClearDTC request for that ECU, will send default 14FF00"))
            request = "14FF00"

        msgbox = widgets.QMessageBox()
        appIcon = gui.QIcon(PATH_PNG_ODB)
        msgbox.setWindowIcon(appIcon)
        msgbox.setWindowTitle(version.__appname__)
        msgbox.setIcon(widgets.QMessageBox.Warning)
        msgbox.setText(_("<center>You are about to clear diagnostic troubles codes</center>") +
                       _("<center>Ae you sure this is what you want.</center>"))

        msgbox.setStandardButtons(widgets.QMessageBox.Yes)
        msgbox.addButton(widgets.QMessageBox.Abort)
        msgbox.setDefaultButton(widgets.QMessageBox.Abort)
        userreply = msgbox.exec_()

        if userreply == widgets.QMessageBox.Abort:
            return

        self.startDiagnosticSession()

        # Extend timeout to not miss response
        if options.elm is not None:
            options.elm.set_can_timeout(1500)
        # Add a little delay
        time.sleep(.5)

        response = self.sendElm(request)
        if options.elm is not None:
            options.elm.set_can_timeout(options.cantimeout)

        self.dtcdialog.close()

        if 'WRONG' in response:
            msgbox = widgets.QMessageBox()
            appIcon = gui.QIcon(PATH_PNG_ODB)
            msgbox.setWindowIcon(appIcon)
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Critical)
            msgbox.setText(_("There was an error clearing DTC"))
            msgbox.exec_()
            options.main_window.logview.append("<font color=red>" + _("Clear DTC failed") + "</font>")
        else:
            options.main_window.logview.append("<font color=green>" + _("Clear DTC successfully done") + "</font>")

    def readDTC(self):
        if not options.simulation_mode:
            if self.ecurequestsparser.ecu_protocol == "CAN":
                options.elm.start_session_can('10C0')
            elif self.ecurequestsparser.ecu_protocol == "DOIP":
                options.elm.start_session_can(self.defaultdiagsessioncommand)
            elif self.ecurequestsparser.ecu_protocol == "KWP2000":
                options.elm.start_session_iso('10C0')

        if "ReadDTCInformation.ReportDTC" in self.ecurequestsparser.requests:
            request = self.ecurequestsparser.requests["ReadDTCInformation.ReportDTC"]
        elif "ReadDTC" in self.ecurequestsparser.requests:
            request = self.ecurequestsparser.requests["ReadDTC"]
        elif device_requests(self.ecurequestsparser):
            self.read_device_dtc()
            return
        else:
            self.logview.append(_("No ReadDTC request for that ECU"))
            return

        shiftbytecount = request.shiftbytescount
        can_response = self.sendElm(request.sentbytes)

        if "RESPONSE" in can_response:
            msgbox = widgets.QMessageBox()
            appIcon = gui.QIcon(PATH_PNG_ODB)
            msgbox.setWindowIcon(appIcon)
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Critical)
            msgbox.setText(_("Invalid response for ReadDTC command"))
            msgbox.exec_()
            return

        can_response = can_response.split(' ')

        # Handle error
        if can_response[0].upper() == "7F":
            msgbox = widgets.QMessageBox()
            appIcon = gui.QIcon(PATH_PNG_ODB)
            msgbox.setWindowIcon(appIcon)
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Critical)
            msgbox.setText(_("Read DTC returned an error"))
            msgbox.exec_()
            return

        # Handle no DTC
        if len(can_response) == 2:
            # No errors
            msgbox = widgets.QMessageBox()
            appIcon = gui.QIcon(PATH_PNG_ODB)
            msgbox.setWindowIcon(appIcon)
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Information)
            msgbox.setText(_("No DTC"))
            msgbox.exec_()
            return

        # Validate that can_response[1] is a valid hexadecimal value
        try:
            # Check if can_response[1] is a valid hex value
            if len(can_response) < 2 or not all(c in '0123456789ABCDEFabcdef' for c in can_response[1]):
                # Invalid hex response, treat as no DTC - return silently
                response_data = can_response[1] if len(can_response) > 1 else _("insufficient data")
                print(_("Invalid DTC response: ") + response_data)
                return
            if can_response[0].upper() == "59" and can_response[1] == "02":
                # UDS ReadDTCInformation / reportDTCByStatusMask: 59 02 <mask> + records
                numberofdtc = (len(can_response) - 3) // shiftbytecount
            else:
                numberofdtc = int('0x' + can_response[1], 16)
        except (ValueError, IndexError):
            # Invalid hexadecimal response or malformed data, treat as no DTC - return silently
            print(_("DTC parsing error - response: ") + str(can_response))
            return
        # Each reply has its own number of DTCs
        replies = [(can_response, numberofdtc)]
        replies += [(reply, int(reply[1], 16)) for reply in read_more_dtcs(request, can_response, self.sendElm)]
        content = '<h1 style="color:red">' + _('ECU trouble codes') + '</h1>'

        records = [reply[shiftbytecount * index:] for reply, number in replies for index in range(number)]
        for dn, can_response in enumerate(records):
            content += '<h2 style="color:orange">DTC #%i' % dn + "</h2>"
            content += "<p>"
            for k in request.dataitems.keys():
                # Filter out NDTC, not needed
                if k == "NDTC" or k not in self.ecurequestsparser.data:
                    continue
                ecu_data = self.ecurequestsparser.data[k]
                dataitem = request.dataitems[k]
                value_hex = ecu_data.getHexValue(' '.join(can_response), dataitem, request.ecu_file.endianness)

                if value_hex is None:
                    continue

                value = int('0x' + value_hex, 16)

                if len(ecu_data.items) > 0 and value in ecu_data.lists:
                    content += "<u>" + dataitem.name + "</u> : [" + str(value_hex) + "] " + ecu_data.lists[value] + "<br>"
                else:
                    content += "<u>" + dataitem.name + "</u> : " + str(value) + " [" + hex(value) + "]<br>"
            content += "</p>"

        self.show_dtc(content)

    def read_device_dtc(self):
        """ECU without a request for the DTCs: the devices of its file tell which data are faults"""
        faults, complete = read_device_faults(self.ecurequestsparser, self.sendElm)
        if not faults:
            # Never tell that there is no fault if the ECU did not reply
            msgbox = widgets.QMessageBox()
            msgbox.setWindowIcon(gui.QIcon(PATH_PNG_ODB))
            msgbox.setWindowTitle(version.__appname__)
            msgbox.setIcon(widgets.QMessageBox.Information if complete else widgets.QMessageBox.Critical)
            msgbox.setText(_("No DTC") if complete else _("Invalid response for ReadDTC command"))
            msgbox.exec_()
            return

        content = '<h1 style="color:red">' + _('ECU trouble codes') + '</h1>'
        for device, lines in faults:
            content += '<h2 style="color:orange">' + html.escape(device.name)
            if device.dtc:
                content += " - DTC %i [%s]" % (device.dtc, hex(device.dtc))
            content += "</h2><p>"
            for name, text in lines:
                content += "<u>" + html.escape(name) + "</u> : " + html.escape(text) + "<br>"
            content += "</p>"
        self.show_dtc(content, any(name in self.ecurequestsparser.requests for name in CLEAR_REQUESTS))

    def show_dtc(self, content, can_clear=True):
        self.dtcdialog = widgets.QDialog(None)
        # Set window icon and title
        appIcon = gui.QIcon(PATH_PNG_ODB)
        self.dtcdialog.setWindowIcon(appIcon)
        self.dtcdialog.setWindowTitle(_("Diagnostic Trouble Codes"))
        dtc_view = ThemeTextEdit()
        dtc_view.setReadOnly(True)
        layout = widgets.QVBoxLayout()
        self.dtcdialog.setLayout(layout)
        if can_clear:
            clearbutton = widgets.QPushButton(_("Clear ALL DTC"))
            layout.addWidget(clearbutton)
            clearbutton.clicked.connect(self.clearDTC)
        layout.addWidget(dtc_view)

        dtc_view.setHtml(content)
        self.dtcdialog.resize(640, 480)
        self.dtcdialog.exec_()

    def requestNameChanged(self, oldname, newname):
        for screen_k, screen_data in self.layoutdict['screens'].items():
            print(_("Parsing screen "), screen_k)
            for input_data in screen_data['inputs']:
                if oldname == input_data['request']:
                    print(_("found request in input "), screen_k)
                    input_data['request'] = newname

            for display_data in screen_data['displays']:
                if oldname == display_data['request']:
                    print(_("found in display "), screen_k)
                    display_data['request'] = newname

            for button_data in screen_data['buttons']:
                if 'send' in button_data.keys():
                    for send in button_data['send']:
                        if send['RequestName'] == oldname:
                            print(_("found in button "), screen_k)
                            send['RequestName'] = newname

            for presend_data in screen_data['presend']:
                if 'RequestName' in presend_data:
                    if presend_data['RequestName'] == oldname:
                        print(_("found in presend "), screen_k)
                        presend_data['RequestName'] = newname

        self.reinitScreen()

    def dataNameChanged(self, oldname, newname):
        for screen_k, screen_data in self.layoutdict['screens'].items():
            print(_("Parsing screen "), screen_k)
            for input_data in screen_data['inputs']:
                if oldname == input_data['text']:
                    print(_("found data in input "), screen_k)
                    input_data['text'] = newname

            for display_data in screen_data['displays']:
                if oldname == display_data['text']:
                    print(_("found data in display "), screen_k)
                    display_data['text'] = newname

        self.reinitScreen()
