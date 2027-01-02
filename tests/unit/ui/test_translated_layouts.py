import gettext
import re
from pathlib import Path

import pytest

import ddt4all

widgets = pytest.importorskip("PyQt5.QtWidgets")

from ddt4all.ui.utils import ElidedLabel  # noqa: E402

LOCALES = Path(ddt4all.__file__).parent / "generated" / "locales"
LANGUAGES = sorted(p.name for p in LOCALES.iterdir() if p.is_dir())


@pytest.fixture(scope="module")
def app():
    yield widgets.QApplication.instance() or widgets.QApplication([])


@pytest.mark.parametrize("language", LANGUAGES)
def test_table_headers_keep_their_number_of_columns(language):
    catalog = gettext.translation("ddt4all", str(LOCALES), languages=[language])._catalog
    headers = [msgid for msgid in catalog
               if isinstance(msgid, str) and re.fullmatch(r"[^;\n<]+(;[^;\n< ][^;\n<]*)+", msgid)]

    assert "Delay;Request" in headers
    for msgid in headers:
        assert catalog[msgid].count(";") == msgid.count(";"), msgid


@pytest.mark.parametrize("language", LANGUAGES)
def test_byte_orders_are_not_swapped(language):
    translation = gettext.translation("ddt4all", str(LOCALES), languages=[language])

    assert "little-endian" in translation.gettext("Little").lower()
    assert "big-endian" in translation.gettext("Big").lower()
    assert translation.gettext("Little") != translation.gettext("Big")


def test_elided_label_does_not_impose_the_width_of_its_text(app):
    label = ElidedLabel("Frequenza di aggiornamento (ms):")

    assert label.minimumSizeHint().width() <= 60
    assert label.sizeHint().width() > 60

    label.resize(60, 20)
    label.grab()
    assert label.toolTip() == label.text()

    label.resize(label.sizeHint())
    label.grab()
    assert label.toolTip() == ""
