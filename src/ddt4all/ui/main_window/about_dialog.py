"""The "About" window: version, database and people of the project."""
import PyQt5.QtCore as core
import PyQt5.QtGui as gui
import PyQt5.QtWidgets as widgets

import ddt4all.options as options
import ddt4all.version as version
from ddt4all.ui.main_window.icons_paths import ICON_OBD

_ = options.translator('ddt4all')

GITHUB = "https://github.com/"
COLUMNS = 4
LOGO_SIZE = 72


def github_link(account, text=None):
    return '<a href="%s%s" style="text-decoration: none;">%s</a>' % (GITHUB, account, text or account)


class AboutDialog(widgets.QDialog):
    def __init__(self, database_info="", parent=None):
        super().__init__(parent)
        self.setWindowIcon(gui.QIcon(ICON_OBD))
        self.setWindowTitle(_("About DDT4ALL"))
        self.setWindowFlag(core.Qt.WindowContextHelpButtonHint, False)

        logo = widgets.QLabel()
        logo.setPixmap(gui.QIcon(ICON_OBD).pixmap(LOGO_SIZE, LOGO_SIZE))
        title = self.label("<b>%s</b>" % version.__appname__, "xx-large")
        texts = widgets.QVBoxLayout()
        texts.setSpacing(4)
        texts.addWidget(title)
        text = _(" version:").strip()
        texts.addWidget(self.label(text[:1].upper() + text[1:] + " " + version.__version__))
        if database_info:
            texts.addWidget(self.label(database_info))
        header = widgets.QHBoxLayout()
        header.setSpacing(20)
        header.addWidget(logo, 0, core.Qt.AlignTop)
        header.addLayout(texts, 1)

        layout = widgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)
        layout.addLayout(header)
        layout.addWidget(self.line())

        people = widgets.QGridLayout()
        people.setHorizontalSpacing(12)
        people.addWidget(self.label(_("Created by:")), 0, 0)
        people.addWidget(self.label("<b>%s</b>" % github_link("cedricp", version.__author__)), 0, 1)
        people.addWidget(self.label(_("Collaborator") + ":"), 1, 0)
        people.addWidget(self.label("<b>%s</b>" % ", ".join(map(github_link, self.names("Collaborator")))), 1, 1)
        people.setColumnStretch(1, 1)
        layout.addLayout(people)

        # One grid for all, so that the columns are aligned
        grid = widgets.QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        for text, role in ((_("Contributors"), "Contributor"), (_("Translators"), "Translator")):
            row = grid.rowCount()
            grid.addWidget(self.label("<b>%s</b>" % text, "large"), row, 0, 1, COLUMNS)
            grid.setRowMinimumHeight(row, 30)
            for i, name in enumerate(sorted(self.names(role), key=str.lower)):
                grid.addWidget(self.label(github_link(name)), row + 1 + i // COLUMNS, i % COLUMNS)
        layout.addLayout(grid)

        layout.addStretch(1)
        layout.addWidget(self.line())
        layout.addWidget(self.label("%s - %s" % (version.__copyright__, version.__license__)))

        buttons = widgets.QDialogButtonBox()
        for text, address in (("GitHub", "cedricp/ddt4all"), (_("Web Wiki"), "cedricp/ddt4all/wiki")):
            button = buttons.addButton(text, widgets.QDialogButtonBox.ActionRole)
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked, a=address: gui.QDesktopServices.openUrl(core.QUrl(GITHUB + a)))
        close = buttons.addButton(_("Close"), widgets.QDialogButtonBox.RejectRole)
        close.setDefault(True)
        close.setFocus()
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        layout.setSizeConstraint(widgets.QLayout.SetFixedSize)

    @staticmethod
    def names(role):
        return [name for name, its_role in version.__contributors__.items() if its_role == role]

    @staticmethod
    def label(text, size=None):
        if size:
            text = '<span style="font-size: %s;">%s</span>' % (size, text)
        label = widgets.QLabel(text)
        label.setOpenExternalLinks(True)
        label.setTextInteractionFlags(core.Qt.TextBrowserInteraction)
        label.setFocusPolicy(core.Qt.NoFocus if "<a " not in text else core.Qt.TabFocus)
        return label

    @staticmethod
    def line():
        line = widgets.QFrame()
        line.setFrameShape(widgets.QFrame.HLine)
        line.setFrameShadow(widgets.QFrame.Sunken)
        return line
