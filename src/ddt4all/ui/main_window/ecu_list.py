import glob
import json
import locale

import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets
from PyQt5.QtWidgets import QCompleter
from PyQt5.QtCore import QSortFilterProxyModel

import ddt4all.core.ecu.ecu_database as ecudb
import ddt4all.core.elm.elm as elm
import ddt4all.options as options
from ddt4all.ui.main_window.icons_paths import ICON_FIND, ICON_FIND_B, ICON_SCAN, ICON_SCAN_B
from ddt4all.ui.theme import notifier

_ = options.translator('ddt4all')

# Optional WebEngine import for enhanced features
try:
    import PyQt5.QtWebEngineWidgets as webkitwidgets
    HAS_WEBENGINE = True
except ImportError:
    print(_("Warning: PyQtWebEngine not available. Some features may be limited."))
    webkitwidgets = None
    HAS_WEBENGINE = False


class EcuList(widgets.QWidget):
    def __init__(self, ecuscan, treeview_ecu, vehicles):
        super(EcuList, self).__init__()
        self.selected = ''
        self.treeview_ecu = treeview_ecu
        self.vehicle_combo = widgets.QComboBox()
        self.ecuscan = ecuscan  # Store reference to ecuscan
        self.ecu_map = {}
        self.vehicles = vehicles
        self.restore_ecu = True  # open the last ECU when the program starts

        # Create a proxy model for search/filter functionality
        self.vehicle_proxy_model = QSortFilterProxyModel(self.vehicle_combo)
        self.vehicle_proxy_model.setFilterCaseSensitivity(core.Qt.CaseInsensitive)
        self.vehicle_proxy_model.setFilterKeyColumn(0)

        self.populateVehicleCombo()

        # Enable search/filter functionality on the vehicle combo box
        self.vehicle_combo.setEditable(True)
        self.vehicle_combo.setInsertPolicy(widgets.QComboBox.NoInsert)

        # Set up completer with proxy model for proper filtering
        completer = self.vehicle_combo.completer()
        completer.setCompletionMode(QCompleter.PopupCompletion)
        completer.setModel(self.vehicle_proxy_model)
        completer.setFilterMode(core.Qt.MatchContains)
        completer.setCaseSensitivity(core.Qt.CaseInsensitive)

        # Connect line edit text changes to update the proxy model filter
        self.vehicle_combo.lineEdit().textChanged.connect(self._on_vehicle_search_text_changed)

        self.vehicle_combo.activated.connect(self.filterProject)

        layout = widgets.QVBoxLayout()
        layouth = widgets.QHBoxLayout()

        # Search button - focuses combo box and shows completer popup
        self.search_button = widgets.QPushButton()
        self.search_button.setToolTip(_("Search vehicle"))
        self.search_button.clicked.connect(self._on_search_clicked)

        self.scan_button = widgets.QPushButton()
        self.scan_button.setToolTip(_("Scan vehicle"))
        for button in (self.search_button, self.scan_button):
            button.setIconSize(core.QSize(20, 20))
        self.update_icons()
        notifier.changed.connect(self.update_icons)
        self.scan_button.clicked.connect(self.scanselvehicle)

        layouth.addWidget(self.search_button)
        layouth.addWidget(self.vehicle_combo, 1)  # Stretch factor 1 to fill available space
        layouth.addWidget(self.scan_button)
        layout.addLayout(layouth)
        self.setLayout(layout)
        self.list = widgets.QTreeWidget(self)
        self.list.setSelectionMode(widgets.QAbstractItemView.SingleSelection)
        layout.addWidget(self.list)
        self.ecuscan = ecuscan  # Store reference to ecuscan
        self.list.doubleClicked.connect(self.ecuSel)
        self.init()
        
        # Schedule auto-filter and auto-select of last ECU after initialization is complete
        core.QTimer.singleShot(100, self.auto_restore_state)

    def update_icons(self):
        self.search_button.setIcon(gui.QIcon(ICON_FIND_B if options.dark_mode else ICON_FIND))
        self.scan_button.setIcon(gui.QIcon(ICON_SCAN_B if options.dark_mode else ICON_SCAN))

    def populateVehicleCombo(self):
        """Populate vehicle combo box based on current sorting mode"""
        self.vehicle_combo.clear()
        
        # Check if vehicles database is available AND has ECUs
        if not self.vehicles or not self.vehicles.get("projects") or self.ecuscan.getNumEcuDb() == 0:
            # No database available - add placeholder item
            self.vehicle_combo.addItem(_("No vehicles available"))
            self.vehicle_combo.setEnabled(False)
            return
        
        # Get current sorting mode from configuration
        sort_mode = options.get_carlist_sort_mode()
        
        if sort_mode == "name":
            # Sort by car name (extract from project key)
            vehicle_items = []
            for project_key in self.vehicles["projects"].keys():
                if project_key == "All":
                    # Keep "All" as is
                    display_name = "All"
                else:
                    # Extract car name from project key
                    # Format: [CODE] - Car Name -> Display: Car Name - [CODE]
                    if " - " in project_key:
                        parts = project_key.split(" - ", 1)
                        code_part = parts[0]  # [CODE]
                        name_part = parts[1]  # Car Name
                        display_name = f"{name_part} - {code_part}"
                    else:
                        display_name = project_key
                
                vehicle_items.append((display_name, project_key))
            
            # Sort by display name
            vehicle_items.sort(key=lambda x: x[0])
            
            # Add to combo box
            for display_name, project_key in vehicle_items:
                self.vehicle_combo.addItem(display_name, project_key)
        else:
            # Sort by project code (default behavior)
            for k in sorted(self.vehicles["projects"].keys()):
                self.vehicle_combo.addItem(k, k)
        
        # Enable combo box only if we have vehicles
        self.vehicle_combo.setEnabled(True)

        # Set the proxy model's source model to the combo box's model
        self.vehicle_proxy_model.setSourceModel(self.vehicle_combo.model())

        # Restore last selected vehicle if available
        last_vehicle = options.get_last_selected_vehicle()
        if last_vehicle:
            index = self.vehicle_combo.findData(last_vehicle)
            if index >= 0:
                self.vehicle_combo.setCurrentIndex(index)
            else:
                # Try to find by text if data not found
                index = self.vehicle_combo.findText(last_vehicle)
                if index >= 0:
                    self.vehicle_combo.setCurrentIndex(index)

    def _on_vehicle_search_text_changed(self, text):
        """Handle search text changes to filter the vehicle list"""
        self.vehicle_proxy_model.setFilterFixedString(text)

    def _on_search_clicked(self):
        """Handle search button click - focus combo box and show completer popup"""
        self.vehicle_combo.setFocus()
        self.vehicle_combo.lineEdit().selectAll()
        # Show completer popup if there's text to filter
        if self.vehicle_combo.lineEdit().text():
            self.vehicle_combo.completer().complete()

    def refreshVehicleList(self):
        """Refresh the vehicle combo box when sorting mode changes"""
        current_selection = self.vehicle_combo.currentText()
        current_data = self.vehicle_combo.currentData()
        
        self.populateVehicleCombo()
        
        # Try to restore previous selection
        if current_data:
            index = self.vehicle_combo.findData(current_data)
            if index >= 0:
                self.vehicle_combo.setCurrentIndex(index)
        elif current_selection:
            index = self.vehicle_combo.findText(current_selection)
            if index >= 0:
                self.vehicle_combo.setCurrentIndex(index)

    def scanselvehicle(self):
        # Check if vehicles database is available AND has ECUs
        if not self.vehicles or not self.vehicles.get("projects") or self.ecuscan.getNumEcuDb() == 0:
            return  # No database available, do nothing
        
        # Get project key (works for both sorting modes)
        project_key = self.vehicle_combo.currentData()
        if project_key is None:
            # Fallback to current text for backward compatibility
            project_key = self.vehicle_combo.currentText()
        
        # Skip if it's placeholder message
        if project_key == _("No vehicles available"):
            return
        
        project = str(self.vehicles["projects"][project_key]["code"])
        ecudb.addressing = self.vehicles["projects"][project_key]["addressing"]
        ecudb.doip_addressing = self.vehicles["projects"][project_key]["DoIP"]
        elm.snat = self.vehicles["projects"][project_key]["snat"]
        elm.snat_ext = self.vehicles["projects"][project_key]["snat_ext"]
        elm.dnat = self.vehicles["projects"][project_key]["dnat"]
        elm.dnat_ext = self.vehicles["projects"][project_key]["dnat_ext"]
        self.parent().parent().scan_project(project)

    def init(self):
        self.list.clear()
        self.list.setSortingEnabled(True)
        self.list.setColumnCount(8)
        self.list.model().setHeaderData(0, core.Qt.Horizontal, _('ECU name'))
        self.list.model().setHeaderData(1, core.Qt.Horizontal, 'ID')
        self.list.model().setHeaderData(2, core.Qt.Horizontal, _('Protocol'))
        self.list.model().setHeaderData(3, core.Qt.Horizontal, _('Supplier'))
        self.list.model().setHeaderData(4, core.Qt.Horizontal, 'Diag')
        self.list.model().setHeaderData(5, core.Qt.Horizontal, 'Soft')
        self.list.model().setHeaderData(6, core.Qt.Horizontal, 'Version')
        self.list.model().setHeaderData(7, core.Qt.Horizontal, _('Projects'))
        self.list.sortByColumn(0, core.Qt.AscendingOrder)
        stored_ecus = {"Custom": []}

        if self.ecuscan.getNumEcuDb() > 0:
            stored_ecus = {}

        custom_files = glob.glob("./json/*.json.targets")

        for cs in custom_files:
            f = open(cs, "r")
            jsoncontent = f.read()
            f.close()

            target = json.loads(jsoncontent)

            if not target:
                grp = "?"
                projects_list = []
                protocol = ''
            else:
                target = target[0]
                protocol = target['protocol']
                projects_list = target['projects']
                if target['address'] not in self.ecu_map:
                    grp = "?"
                else:
                    grp = self.ecu_map[target['address']]

            if grp not in stored_ecus:
                stored_ecus[grp] = []

            name = "/".join(projects_list)

            stored_ecus[grp].append([cs[:-8][7:], name, protocol])

        longgroupnames = {}
        for ecu in self.ecuscan.ecu_database.targets:
            if ecu.addr in self.ecuscan.ecu_database.addr_group_mapping:
                grp = self.ecuscan.ecu_database.addr_group_mapping[ecu.addr]
                if ecu.addr in self.ecuscan.ecu_database.addr_group_mapping_long:
                    # Some short names are used by several addresses, with different full names
                    full = self.ecuscan.ecu_database.addr_group_mapping_long[ecu.addr].strip()
                    if full:
                        longgroupnames.setdefault(grp, set()).add(full)
            else:
                grp = "?"

            if grp not in stored_ecus:
                stored_ecus[grp] = []

            projname = "/".join(ecu.projects)

            soft = ecu.soft
            version = ecu.version
            supplier = ecu.supplier
            diag = ecu.diagversion

            row = [ecu.name, ecu.addr, ecu.protocol, supplier, diag, soft, version, projname]
            found = False
            for r in stored_ecus[grp]:
                if (r[0], r[1]) == (row[0], row[1]):
                    found = True
                    break
            if not found:
                stored_ecus[grp].append(row)

        keys = list(stored_ecus.keys())
        try:
            keys.sort(key=locale.strxfrm)
        except (locale.Error, AttributeError):
            keys.sort()
        for e in keys:
            item = widgets.QTreeWidgetItem(self.list, [e])
            item.setData(0, core.Qt.UserRole, (e, " / ".join(sorted(longgroupnames.get(e, ())))))
            for t in stored_ecus[e]:
                widgets.QTreeWidgetItem(item, t)

        self.update_group_names()

    def update_group_names(self):
        """Short or full names of the groups, the other one is in the tooltip"""
        full_names = options.get_eculist_sort_mode() == "full"
        self.list.setSortingEnabled(False)
        for i in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(i)
            short, full = item.data(0, core.Qt.UserRole)
            if full_names and full and full != short.strip():
                item.setText(0, f"{full} - [{short.strip()}]")
                item.setToolTip(0, short)
            else:
                item.setText(0, short)
                item.setToolTip(0, full)
        self.list.setSortingEnabled(True)
        self.list.resizeColumnToContents(0)
        if self.list.currentItem():
            self.list.scrollToItem(self.list.currentItem())

    def filterProject(self):
        # Check if vehicles database is available AND has ECUs
        if not self.vehicles or not self.vehicles.get("projects") or self.ecuscan.getNumEcuDb() == 0:
            return  # No database available, do nothing
        
        # Get project key (works for both sorting modes)
        project_key = self.vehicle_combo.currentData()
        if project_key is None:
            # Fallback to current text for backward compatibility
            project_key = self.vehicle_combo.currentText()
        
        # Skip if it's placeholder message
        if project_key == _("No vehicles available"):
            return
        
        # Save last selected vehicle
        options.set_last_selected_vehicle(project_key)
        
        project = str(self.vehicles["projects"][project_key]["code"])
        ecudb.addressing = self.vehicles["projects"][project_key]["addressing"]
        ecudb.doip_addressing = self.vehicles["projects"][project_key]["DoIP"]
        elm.snat = self.vehicles["projects"][project_key]["snat"]
        elm.snat_ext = self.vehicles["projects"][project_key]["snat_ext"]
        elm.dnat = self.vehicles["projects"][project_key]["dnat"]
        elm.dnat_ext = self.vehicles["projects"][project_key]["dnat_ext"]

        root = self.list.invisibleRootItem()
        root_items = [root.child(i) for i in range(root.childCount())]

        for root_item in root_items:
            root_hidden = True

            items = [root_item.child(i) for i in range(root_item.childCount())]
            for item in items:
                if (project.upper() in str(item.text(7)).upper().split("/")) or project == "ALL":
                    item.setHidden(False)
                    root_hidden = False
                else:
                    item.setHidden(True)
            root_item.setHidden(root_hidden)

    def ecuSel(self, index):
        if index.parent() == core.QModelIndex():
            return
        item = self.list.model().itemData(self.list.model().index(index.row(), 0, index.parent()))

        selected = item[0]
        target = self.ecuscan.ecu_database.getTarget(selected)
        name = selected
        if target:
            self.ecuscan.addTarget(target)
            if target.addr in self.ecuscan.ecu_database.addr_group_mapping:
                group = self.ecuscan.ecu_database.addr_group_mapping[target.addr]
            else:
                group = "Unknown"
            name = "[ " + group + " ] " + name
        if selected:
            if name not in options.main_window.ecunamemap:
                options.main_window.ecunamemap[name] = selected
                self.treeview_ecu.addItem(name)
                # Try to restore last opened ECU after adding ECU to list
                if options.main_window:
                    options.main_window.restore_last_ecu()
    
    def auto_restore_state(self):
        """Auto-filter and auto-select the last opened ECU after initialization"""
        # Filter the ECU list for the selected vehicle
        last_vehicle = options.get_last_selected_vehicle()
        if last_vehicle:
            try:
                self.filterProject()
            except Exception as e:
                print(_("Error filtering project: %s") % e)
        
        # Auto-select the last opened ECU
        last_ecu = options.get_last_opened_ecu()
        if not last_ecu or not self.restore_ecu:
            return
        
        # Extract ECU name from formatted name like "[ Audio ] ULC_gen4_v1.4"
        ecu_name = last_ecu
        if " ] " in last_ecu:
            ecu_name = last_ecu.split(" ] ", 1)[1]
        
        # Search for the ECU in the ecu list tree
        root = self.list.invisibleRootItem()
        root_items = [root.child(i) for i in range(root.childCount())]
        
        for root_item in root_items:
            items = [root_item.child(i) for i in range(root_item.childCount())]
            for item in items:
                item_text = item.text(0)
                # Check if the ECU name matches
                if item_text == ecu_name or item_text == last_ecu:
                    # Found the ECU, select it
                    index = self.list.indexFromItem(item)
                    self.ecuSel(index)
                    return
