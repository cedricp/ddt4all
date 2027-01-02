"""Common behavior of the editors: read only mode, and sizes which fit the translated texts."""

import PyQt5.QtWidgets as widgets

import ddt4all.options as options

_ = options.translator('ddt4all')

EDIT_TRIGGERS = (widgets.QAbstractItemView.DoubleClicked | widgets.QAbstractItemView.EditKeyPressed
                 | widgets.QAbstractItemView.AnyKeyPressed)


class ReadOnlyLabel(widgets.QLabel):
    """Why the editor is locked, hidden by default."""

    def __init__(self):
        super().__init__(_("The XML database is read only. To edit this ECU, save it as a JSON file (File menu)."))
        self.setStyleSheet("font-weight: bold;")
        self.setWordWrap(True)
        self.hide()


def set_read_only(view, read_only):
    """Lock the inputs and the buttons of a view: its lists can still be used, to see its contents."""
    for table in view.findChildren(widgets.QTableWidget):
        table.setEditTriggers(widgets.QAbstractItemView.NoEditTriggers if read_only else EDIT_TRIGGERS)
    for edit in view.findChildren(widgets.QLineEdit):
        if not isinstance(edit.parent(), (widgets.QAbstractSpinBox, widgets.QComboBox)):
            edit.setReadOnly(read_only)
    for kind in (widgets.QPushButton, widgets.QCheckBox, widgets.QComboBox, widgets.QAbstractSpinBox):
        for child in view.findChildren(kind):
            # Some of them are always disabled
            if read_only and child.isEnabledTo(child.parentWidget()):
                child.setProperty("locked", True)
                child.setEnabled(False)
            elif not read_only and child.property("locked"):
                child.setProperty("locked", False)
                child.setEnabled(True)


def use_available_width(combo):
    """The style sheets limit the width of the combo boxes, which leaves holes in the layouts."""
    combo.setStyleSheet("QComboBox { max-width: 5000px; }")
    combo.setSizeAdjustPolicy(widgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(15)
    combo.setSizePolicy(widgets.QSizePolicy.Expanding, widgets.QSizePolicy.Fixed)


def init_table(table, headers, *stretched):
    """Set the columns of a table, the stretched ones share the available width."""
    table.setRowCount(0)
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.verticalHeader().hide()
    table.setWordWrap(False)
    table.setSelectionBehavior(widgets.QAbstractItemView.SelectRows)
    table.setSelectionMode(widgets.QAbstractItemView.SingleSelection)
    for column in range(len(headers)):
        table.setColumnWidth(column, max(table.columnWidth(column), table.horizontalHeader().sectionSizeHint(column)))
    for column in stretched:
        table.horizontalHeader().setSectionResizeMode(column, widgets.QHeaderView.Stretch)
