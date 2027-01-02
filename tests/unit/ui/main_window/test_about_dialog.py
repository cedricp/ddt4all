import re

import PyQt5.QtWidgets as widgets

import ddt4all.version as version
from ddt4all.ui.main_window.about_dialog import COLUMNS, AboutDialog


def texts(dialog):
    return [label.text() for label in dialog.findChildren(widgets.QLabel)]


def test_everybody_has_a_link_once(qapp):
    links = re.findall(r'href="https://github.com/([^"]+)"', "".join(texts(AboutDialog())))

    assert sorted(links) == sorted(["cedricp"] + list(version.__contributors__))


def test_version_of_the_program_and_of_the_database(qapp):
    shown = texts(AboutDialog("Database version: ECU v6"))

    assert any(version.__version__ in text for text in shown)
    assert "Database version: ECU v6" in shown


def test_names_are_aligned_in_columns(qapp):
    dialog = AboutDialog()
    dialog.layout().activate()
    people = [name for name, role in version.__contributors__.items() if role != "Collaborator"]
    labels = [label for label in dialog.findChildren(widgets.QLabel)
              if re.sub("<[^>]+>", "", label.text()) in people]

    assert len(labels) == len(people)
    assert len({label.x() for label in labels}) == COLUMNS
    assert len({label.y() for label in labels}) < len(people) / 2
