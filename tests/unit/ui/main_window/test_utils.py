from PyQt5.QtCore import Qt
import pytest

from ddt4all.ui.main_window.utils import (
    isWritable,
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

