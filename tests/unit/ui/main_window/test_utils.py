from PyQt5.QtCore import Qt
import pytest

import ddt4all.ui.main_window.utils as utils
from ddt4all.ui.main_window.utils import (
    isWritable,
    get_database_info,
    get_vehicles_warning,
    get_window_title,
    set_socket_timeout,
)

import ddt4all.options as options
_ = options.translator('ddt4all')

@pytest.fixture(autouse=True)
def keep_user_config(monkeypatch):
    """The timeout is saved: do not change the config.json of the developer."""
    monkeypatch.setattr(options, "save_config", lambda: None)
    monkeypatch.setattr(options, "configuration", dict(options.configuration))
    monkeypatch.setattr(options, "dark_mode", options.dark_mode)


class TestIsWritable:
    def test_isWritable_on_writatable_dir(self):
        assert isWritable(".")

    def test_isWritable_on_missing_dir(self):
        assert not isWritable("/missing/directory")

class TestSetSocketTimeout:
    def test_set_stocket_timeout_on(self):
        set_socket_timeout(Qt.Checked)

    def test_set_stocket_timeout_off(self):
        set_socket_timeout(Qt.Unchecked)


class TestWindowTitle:
    def test_database_versions(self, monkeypatch):
        monkeypatch.setattr(utils, "_", lambda text: text)
        assert get_database_info(None, None) == ""
        assert get_database_info("v6", None) == "Database version: ECU v6"
        assert get_database_info(None, "2026-01-27") == "Database version: DDT2000data 2026-01-27"
        assert get_database_info("", "2019-01-31") == "Database version: ECU unknown + DDT2000data 2019-01-31"

    def test_vehicles_of_another_database(self, monkeypatch):
        monkeypatch.setattr(utils, "_", lambda text: text)
        vehicles = {"version": "v6", "date": "2026-01-27", "projects": {}}
        # The same database, zipped or not, or a version that nobody knows
        for versions in (("v6", None), (None, "2026-01-27"), ("v6", "2026-01-27"), ("", None), (None, None)):
            assert get_vehicles_warning(vehicles, *versions) == ""
        assert "v6" in get_vehicles_warning(vehicles, "v5", None)
        assert get_vehicles_warning(vehicles, "v5", None).endswith("is v5")
        assert "unknown" in get_vehicles_warning({"projects": {}}, "v6", None)

    def test_title_shows_the_database(self):
        assert get_window_title("database v6") == get_window_title("") + " - database v6"
