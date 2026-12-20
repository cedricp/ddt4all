import datetime
import json
import os
import time
import xml.dom.minidom
import zipfile
from collections import defaultdict

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.core.elm.elm import reconnect_elm
from ddt4all.core.parameters.helpers import dumpXML
import ddt4all.options as options
from ddt4all.ui.displaymod.button_request import ButtonRequest
from ddt4all.ui.displaymod.display_widget import DisplayWidget
from ddt4all.ui.displaymod.input_widget import InputWidget
from ddt4all.ui.displaymod.label_widget import LabelWidget
from ddt4all.ui.displaymod.screen_widget import ScreenWidget
from ddt4all.ui.parameters.ecu_command import EcuCommand
from ddt4all.ui.utils import PATH_PNG_ODB
import ddt4all.version as version

_ = options.translator('ddt4all')


class ParamWidget(widgets.QWidget):
    def __init__(self, parent, ddtfile, ecu_addr, ecu_name, logview, prot_status, canline):
        super(ParamWidget, self).__init__(parent)
        self.pagename = ""
        self.logfile = None
        self.updatelog = False
        self.defaultdiagsessioncommand = "10C0"
        self.setFocusPolicy(core.Qt.ClickFocus)
        self.sds = {}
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
        self.devdtc_requests = None

    class MessageBox(widgets.QMessageBox):
        def __init__(self, txt, title=version.__appname__):
            super().__init__()
            appIcon = gui.QIcon(PATH_PNG_ODB)
            self.setWindowIcon(appIcon)
            self.setWindowTitle(_(title))
            self.setText(_(txt))

    def set_soft_fc(self, b):
        if options.elm is not None:
            options.elm.ATCFC0 = b

    def tester_send(self):
        if self.tester_presend_command == "":
            return

        # No need to send "tester_present" command if we're auto updating
        if options.auto_refresh:
            return

        self.sendElm(self.tester_presend_command, True)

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
        posx = cursorpos.x() * self.uiscale
        posy = cursorpos.y() * self.uiscale

        button_dict = {}
        button_dict['text'] = "Newbutton"
        button_dict['uniquename'] = "Newbutton_0"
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
        posx = cursorpos.x() * self.uiscale
        posy = cursorpos.y() * self.uiscale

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
        if self.currentwidget is None:
            return

        if isinstance(self.currentwidget, LabelWidget):
            colordialog = widgets.QColorDialog()
            color = colordialog.getColor()
            if color.isValid():
                self.currentwidget.jsondata['color'] = "rgb(%i,%i,%i)" % (color.red(), color.green(), color.blue())

        self.reinitScreen()

    def renameLabel(self):
        if self.currentwidget is None:
            return

        if isinstance(self.currentwidget, LabelWidget):
            for label in self.layoutdict['screens'][self.current_screen]['labels']:
                txt = label['text']
                if txt == self.currentwidget.text():
                    nln = widgets.QInputDialog.getText(self, 'DDT4All', _('Enter label name'))
                    if not nln[1]:
                        return
                    newlabelname = nln[0]
                    label['text'] = newlabelname
                    break

        self.reinitScreen()

    def removeElement(self):
        if self.currentwidget is None:
            return

        if isinstance(self.currentwidget, LabelWidget):
            count = 0
            for label in self.layoutdict['screens'][self.current_screen]['labels']:
                txt = label['text']
                if txt == self.currentwidget.text():
                    self.layoutdict['screens'][self.current_screen]['labels'].pop(count)
                    break
                count += 1

        if isinstance(self.currentwidget, InputWidget):
            count = 0
            for inp in self.layoutdict['screens'][self.current_screen]['inputs']:
                txt = inp['text']
                if txt == self.currentwidget.qlabel.text():
                    self.layoutdict['screens'][self.current_screen]['inputs'].pop(count)
                    break
                count += 1

        if isinstance(self.currentwidget, DisplayWidget):
            count = 0
            for display in self.layoutdict['screens'][self.current_screen]['displays']:
                txt = display['text']
                if txt == self.currentwidget.qlabel.text():
                    self.layoutdict['screens'][self.current_screen]['displays'].pop(count)
                    break
                count += 1

        if isinstance(self.currentwidget, ButtonRequest):
            count = 0
            for button in self.layoutdict['screens'][self.current_screen]['buttons']:
                txt = button['uniquename']
                if txt == self.currentwidget.uniquename:
                    self.layoutdict['screens'][self.current_screen]['buttons'].pop(count)
                    break
                count += 1

        self.reinitScreen()

    def mousePressEvent(self, event):
        if options.simulation_mode and options.mode_edit:
            self.currentwidget = None
            widget = widgets.QApplication.widgetAt(gui.QCursor.pos())

            found = False
            while widget.parent():
                if "ismovable" in dir(widget):
                    found = True
                    break
                widget = widget.parent()

            if event.button() == core.Qt.RightButton:
                self.currentwidget = widget
                popmenu = widgets.QMenu(self)
                addbuttonaction = widgets.QAction(_("Add button"), popmenu)
                addlabelaction = widgets.QAction(_("Add label"), popmenu)

                popmenu.addAction(addbuttonaction)
                popmenu.addAction(addlabelaction)
                addbuttonaction.triggered.connect(self.addButton)
                addlabelaction.triggered.connect(self.addLabel)

                if isinstance(widget, LabelWidget):
                    renamelabelaction = widgets.QAction(_("Rename label"), popmenu)
                    changecoloraction = widgets.QAction(_("Change color"), popmenu)
                    popmenu.addAction(renamelabelaction)
                    popmenu.addAction(changecoloraction)
                    renamelabelaction.triggered.connect(self.renameLabel)
                    changecoloraction.triggered.connect(self.changeLabelColor)
                if found:
                    removeaction = widgets.QAction(_("Remove element"), popmenu)
                    popmenu.addSeparator()
                    popmenu.addAction(removeaction)
                    removeaction.triggered.connect(self.removeElement)

                popmenu.exec_(gui.QCursor.pos())

            if event.button() == core.Qt.LeftButton:
                if not found or widget == self.panel:
                    for mv in self.movingwidgets:
                        mv.toggle_selected(False)
                    self.movingwidgets = []
                    return

                self.mouseOldX = event.globalX()
                self.mouseOldY = event.globalY()
                if widget not in self.movingwidgets:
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
            if len(self.movingwidgets):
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

    def zoomin_page(self):
        self.uiscale -= 1
        if self.uiscale < 4:
            self.uiscale = 4

        self.allow_parameters_update = False
        self.init(self.current_screen)
        self.allow_parameters_update = True

    def zoomout_page(self):
        self.uiscale += 1
        if self.uiscale > 20:
            self.uiscale = 20

        self.allow_parameters_update = False
        self.init(self.current_screen)
        self.allow_parameters_update = True

    def init(self, screen, logfile=None):
        if logfile is not None:
            self.logfile = logfile
        self.updatelog = True
        if self.panel:
            self.layout.removeWidget(self.panel)
            self.panel.setParent(None)
            self.panel.close()
            self.panel.destroy()

        if not screen:
            return False

        scr_init = self.initScreen(screen)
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
        rqsts = self.ecurequestsparser.requests.keys()
        self.request_editor_sds = {}

        self.diagsession.addItem(u"None")
        self.request_editor_sds[u'None'] = ""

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
        self.dialogbox.show()

    def changeSDS(self, qttext):
        diagsession = self.sds[qttext]
        self.defaultdiagsessioncommand = diagsession
        self.sendElm(diagsession)

    def send_manual_cmd(self):
        diagmode = self.diagsession.currentText()
        if diagmode:
            sds = diagmode
            if sds != u'None':
                rq = self.request_editor_sds[sds]
                self.sendElm(rq)

        command = self.input.text()
        ascii_cmd = str(command).upper().replace(" ", "")
        output = self.sendElm(ascii_cmd)
        self.output.setText(output)

    def setCanLine(self, line):
        self.canline = line
        self.initELM()

    def initELM(self):
        connection_status = self.ecurequestsparser.connect_to_hardware(self.canline)
        if not connection_status:
            if self.ecurequestsparser.ecu_protocol.upper() in ("KWP2000", "ISO8"):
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
            zf = zipfile.ZipFile("ecu.zip", mode='r')
            layoutfile = self.ddtfile[5:] + ".layout"
            jsondata = zf.read(layoutfile)
        if os.path.exists(targetsfile):
            jsfile = open(targetsfile, "r")
            self.targetsdata = json.loads(jsfile.read())
            jsfile.close()
        else:
            # Fallback to main database (if zipped ECU)
            tgt = options.main_window.ecu_scan.ecu_database.getTargetsByHref(self.ddtfile[5:])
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

            categories = self.getChildNodesByName(target, u"Categories")

            for cats in categories:
                xml_cats = self.getChildNodesByName(cats, u"Category")
                for category in xml_cats:
                    category_name = category.getAttribute(u"Name")
                    self.categories[category_name] = []
                    screens_name = self.getChildNodesByName(category, u"Screen")
                    for screen in screens_name:
                        screen_name = screen.getAttribute(u"Name")
                        self.xmlscreen[screen_name] = screen
                        self.categories[category_name].append(screen_name)

        if self.ecurequestsparser.funcaddr == '00':
            self.tester_presend_command = ""
            return

        self.defaultdiagsessioncommand = "10C0"

        options.main_window.sdscombo.addItem("After sales (default) [10C0]")
        self.sds["After sales (default) [10C0]"] = "10C0"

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
        if self.ecurequestsparser.ecu_protocol in ('CAN', 'KWP2000'):
            self.tester_presend_command = '3E'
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
                if reconnect_elm():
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

        self.panel = ScreenWidget(self, self.uiscale)

        if self.parser == 'xml':
            self.panel.initXML(screen)
        else:
            self.panel.initJson(screen)

        self.setContentsMargins(0, 0, 0, 0)
        self.resize(self.panel.screen_width + 50, self.panel.screen_height + 50)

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

                self.button_messages = qbutton.messages

                if 'send' in button:
                    sendlist = button['send']
                    self.button_requests[qbutton.butname] = sendlist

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
                self.MessageBox(message).exec_()

        request_list = self.button_requests[txt]
        for req in request_list:
            request_delay = float(req['Delay'].encode('ascii'))
            request_name = req['RequestName']
            self.logview.append(u'<font color=purple>' + _('Sending request :') + '</font>' + request_name)

            ecu_request = self.ecurequestsparser.get_request(request_name)
            if ecu_request is None:
                self.logview.append(_("Unknown request ") + request_name)
                self.logview.append(_("Command aborted "))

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
                    items_ref = ecu_data.items
                    input_value = hex(int(items_ref[combo_value]))[2:]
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
                self.MessageBox("<center>BLOCKED COMMAND</center>Activate expert mode to unlock",
                    title="For your safety").exec_()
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
                        data.widget.setText(value + ' ' + dd_ecu_data.unit)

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

        if self.ecurequestsparser.ecu_protocol == "CAN":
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

            qlabel.setText(value + ' ' + ecu_data.unit)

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

        msgbox = self.MessageBox(
                "<center>You are about to clear diagnostic trouble codes</center>"
                "<center>Are you sure this is what you want?</center>"
            )
        msgbox.setStandardButtons(widgets.Qself.MessageBox.Yes)
        msgbox.addButton(widgets.Qself.MessageBox.Abort)
        msgbox.setDefaultButton(widgets.Qself.MessageBox.Abort)
        userreply = msgbox.exec_()

        if userreply == widgets.Qself.MessageBox.Abort:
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
            self.MessageBox("There was an error clearing DTC").exec_()
            options.main_window.logview.append("<font color=red>" + _("Clear DTC failed") + "</font>")
        else:
            options.main_window.logview.append("<font color=green>" + _("Clear DTC successfully done") + "</font>")


    class DtcDialog(widgets.QDialog):
        def __init__(self, outer):
            super().__init__(outer)
            self.setModal(True)
            self.outer = outer
            self.setWindowIcon(gui.QIcon(PATH_PNG_ODB))
            self.setWindowTitle(_("Diagnostic Trouble Codes"))
            self.dtc_view = widgets.QTextEdit(None)
            self.dtc_view.setReadOnly(True)
            self.button = widgets.QPushButton(_("Loading DTC.."))
            self.button.setEnabled(False)
            # XXX somebody messed with the stylesheets..
            self.button.setStyleSheet("""
                QPushButton {
                    background-color: #0078d7;
                    color: white;
                }
                QPushButton:disabled {
                    background-color: #cccccc;
                    color: #666666;
                }
            """)
            layout = widgets.QVBoxLayout()
            layout.addWidget(self.button)
            layout.addWidget(self.dtc_view)
            self.setLayout(layout)

            self.dtcs = []
            self.html = f'<h1 style="color:red">{_("ECU trouble codes")}</h1>'
            self.dtc_index = 0

        def set_dtcs(self, dtcs, clearing_enabled=True):
            html = "".join(self.dtc_to_html(idx, dtc_lines) for idx, dtc_lines in enumerate(dtcs))
            self.html += html
            self.dtc_view.setHtml(self.html)
            self.button.setText(_("Clear ALL DTC"))
            if not clearing_enabled:
                self.button.setToolTip(_("Not supported for this ECU"))
            else:
                self.button.setEnabled(True)
                self.button.clicked.connect(self.outer.clearDTC)
            widgets.QApplication.processEvents()

        def dtc_to_html(self, index, lines):
            html = '<table border="1" width="100%" cellspacing="0" cellpadding="4">'
            html += '<tr><th colspan="2" bgcolor="#d0e0f0">' \
                f'<font color="orange">DTC #{index}</font></th></tr>'
            for l in lines:
                html += "<tr>" \
                    f"<td>{l['name']}</td>"
                if 'message' in l:
                    html += f"<td>[{l['value_hex']}] {l['message']}</td>"
                else:
                    html += f"<td>{str(l['value'])} [{hex(l['value'])}]"
                html += "</tr>"
            html += "</table>"
            return html

        def show(self):
            super().show()
            widgets.QApplication.processEvents()

    def get_devdtc_requests(self):
        data_to_request = {}
        for req in self.ecurequestsparser.requests.values():
            if not req.sentbytes:
                continue
            for item_name, dataitem in req.dataitems.items():
                is_read = req.sentbytes.upper().startswith(("21", "22"))
                if item_name not in data_to_request or is_read:
                    data_to_request[item_name] = (req, dataitem)

        devdtc_requests = defaultdict(lambda: {"request": None, "checks": []})
        for dev_idx, (device_name, device) in enumerate(self.ecurequestsparser.devices.items()):
            for data_key, raw_flag in device.devicedata.items():
                if (
                    not isinstance(data_key, str)
                    or data_key not in data_to_request
                    or data_key not in self.ecurequestsparser.data
                ):
                    continue
                try:
                    is_failure_flag = int(str(raw_flag), 0) == 1
                except (ValueError, TypeError):
                    continue

                req, dataitem = data_to_request[data_key]
                devdtc_requests[req.sentbytes]["request"] = req
                devdtc_requests[req.sentbytes]["checks"].append({
                    "dev_idx": dev_idx,
                    "device": device,
                    "data_key": data_key,
                    "dataitem": dataitem,
                    "ecu_data": self.ecurequestsparser.data[data_key],
                    "is_failure_flag": is_failure_flag,
                })
        return devdtc_requests

    def collect_devdtcs(self):
        if not self.devdtc_requests:
            self.devdtc_requests = self.get_devdtc_requests()

        device_eval = {}
        for sentbytes, group in self.devdtc_requests.items():
            req = group["request"]
            cmd = req.sentbytes.upper()
            resp_hex = self.sendElm(cmd)
            if not resp_hex or "ERROR" in resp_hex.upper() or "NO DATA" in resp_hex.upper():
                continue

            for check in group["checks"]:
                ecu_data = check["ecu_data"]
                dataitem = check["dataitem"]
                value_hex = ecu_data.getHexValue(' '.join(resp_hex), dataitem, req.ecu_file.endianness)
                if value_hex is None:
                    continue
                actual_val = int(f'0x{value_hex}', 16)
                if actual_val is None:
                    continue

                label = ecu_data.getDisplayValue(
                    resp_hex, dataitem, req.ecu_file.endianness
                )
                dev_idx = check["dev_idx"]
                if dev_idx not in device_eval:
                    device_eval[dev_idx] = {
                        "device": check["device"],
                        "triggered": False,
                        "failures": {},
                    }

                if check["is_failure_flag"] and actual_val != 0:
                    device_eval[dev_idx]["triggered"] = True
                    device_eval[dev_idx]["failures"][check["data_key"]] = {
                        "value": actual_val,
                        "label": label,
                    }
                elif not check["is_failure_flag"]:
                    device_eval[dev_idx]["failures"][check["data_key"]] = {
                        "value": actual_val,
                        "label": label,
                    }
        return [
            {"device": info["device"], "failures": info["failures"]}
            for info in device_eval.values()
            if info["triggered"]
        ]

    def readDevDTC(self):
        dtc_dialog = self.DtcDialog(self)
        dtc_dialog.show()

        def _populate():
            dtc_faults = self.collect_devdtcs()
            if not dtc_faults:
                dtc_dialog.close()
                self.MessageBox("No DTC").exec_()
                return

            dtc_type_labels = {
                0: "Undefined / Generic",
                1: "ECU / Internal",
                2: "Multiplex / Network",
                3: "Sensor / Input",
                4: "Actuator / Output",
            }

            dtc_list = []
            for idx, entry in enumerate(dtc_faults):
                dev = entry["device"]
                dtcinfo = {
                        'DeviceName': {
                            'label': dev.name,
                            'value': dev.dtc,
                        },
                        'DTCType': {
                            'label': dtc_type_labels.get(dev.dtctype, "Unknown"),
                            'value': dev.dtctype
                        },
                }
                dtc_lines = []
                for data_key, info in (dtcinfo | entry['failures']).items():
                    dtc_lines.append({
                        'name': data_key,
                        'value_hex': f"0x{info['value']:02x}",
                        'message': info['label'],
                    })
                dtc_list.append(dtc_lines)
            dtc_dialog.set_dtcs(dtc_list, clearing_enabled=False)

        core.QTimer.singleShot(50, _populate)  # Updates HTML dynamically when ready

    def readDTC(self):
        if not options.simulation_mode:
            if self.ecurequestsparser.ecu_protocol == "CAN":
                options.elm.start_session_can('10C0')
            elif self.ecurequestsparser.ecu_protocol == "KWP2000":
                options.elm.start_session_iso('10C0')

        if "ReadDTCInformation.ReportDTC" in self.ecurequestsparser.requests:
            request = self.ecurequestsparser.requests["ReadDTCInformation.ReportDTC"]
        elif "ReadDTC" in self.ecurequestsparser.requests:
            request = self.ecurequestsparser.requests["ReadDTC"]
        else:
            if self.ecurequestsparser.devices:
                self.readDevDTC()
            else:
                self.MessageBox("No ReadDTC request for this ECU").exec_()
                self.logview.append("No ReadDTC request for this ECU")
            return


        dtc_dialog = self.DtcDialog(self)
        dtc_dialog.show()

        def _populate():
            shiftbytecount = request.shiftbytescount
            bytestosend = list(map(''.join, zip(*[iter(request.sentbytes)] * 2)))

            dtcread_command = ''.join(bytestosend)
            can_response = self.sendElm(dtcread_command)

            moredtcread_command = None
            if 'MoreDTC' in request.sendbyte_dataitems:
                moredtcfirstbyte = int(request.sendbyte_dataitems['MoreDTC'].firstbyte)
                bytestosend[moredtcfirstbyte - 1] = "FF"
                moredtcread_command = ''.join(str(bytestosend))

            if "RESPONSE" in can_response:
                dtc_dialog.close()
                self.MessageBox("Invalid response for ReadDTC command").exec_()
                return

            can_response = can_response.split(' ')

            # Handle error
            if can_response[0].upper() == "7F":
                dtc_dialog.close()
                self.MessageBox("Read DTC returned an error").exec_()
                return

            # Handle no DTC
            if len(can_response) == 2:
                # No errors
                dtc_dialog.close()
                self.MessageBox("No DTC").exec_()
                return

            # Ask for more DTCs, allow only 50 iterations in case infinite loop
            maxcount = 50
            if moredtcread_command is not None:
                while maxcount > 0:
                    more_can_response = self.sendElm(moredtcread_command)
                    more_can_response = more_can_response.split(' ')

                    if more_can_response[0].upper() == 'WRONG':
                        break
                    # Append result to build one frame
                    can_response += more_can_response[2:]
                    maxcount -= 1

            # Validate that can_response[1] is a valid hexadecimal value
            try:
                # Check if can_response[1] is a valid hex value
                if len(can_response) < 2 or not all(c in '0123456789ABCDEFabcdef' for c in can_response[1]):
                    # Invalid hex response, treat as no DTC - return silently
                    response_data = can_response[1] if len(can_response) > 1 else 'insufficient data'
                    dtc_dialog.close()
                    print(_("Invalid DTC response: ") + response_data)
                    self.MessageBox("Invalid DTC response").exec_()
                    return
                if can_response[0].upper() == "59" and can_response[1] == "02":
                    # UDS ReadDTCInformation / reportDTCByStatusMask: 59 02 <mask> + records
                    numberofdtc = (len(can_response) - 3) // shiftbytecount
                else:
                    numberofdtc = int('0x' + can_response[1], 16)
            except (ValueError, IndexError):
                # Invalid hexadecimal response or malformed data, treat as no DTC - return silently
                dtc_dialog.close()
                print(_("DTC parsing error - response: ") + str(can_response))
                self.MessageBox("DTC parsing error").exec_()
                return

            dtc_list = []
            for dn in range(0, numberofdtc):
                dtc_lines = []
                for k in request.dataitems.keys():
                    # Filter out NDTC, not needed
                    if k == "NDTC":
                        continue
                    ecu_data = self.ecurequestsparser.data[k]
                    dataitem = request.dataitems[k]
                    value_hex = ecu_data.getHexValue(' '.join(can_response), dataitem, request.ecu_file.endianness)

                    if value_hex is None:
                        continue

                    value = int('0x' + value_hex, 16)

                    if len(ecu_data.items) > 0 and value in ecu_data.lists:
                        dtc_lines.append({
                            'name': dataitem.name,
                            'value_hex': str(value_hex),
                            'message': ecu_data.lists[value]
                        })
                    else:
                        dtc_lines.append({
                            'name': dataitem.name,
                            'value': value
                        })
                dtc_list.append(dtc_lines)
                can_response = can_response[shiftbytecount:]

            dtc_dialog.set_dtcs(dtc_list)

        core.QTimer.singleShot(50, _populate)  # Updates HTML dynamically when ready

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
