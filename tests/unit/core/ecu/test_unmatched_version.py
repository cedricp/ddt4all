"""An ECU that answered must always be reported, even if no ECU file can be chosen."""

from types import SimpleNamespace

import pytest

import ddt4all.options as options
from ddt4all.core.ecu.ecu_ident import EcuIdent
from ddt4all.core.ecu.ecu_scanner import EcuScanner


@pytest.fixture
def scan(monkeypatch):
    def run(db_version, version):
        messages = []
        monkeypatch.setattr(options, "main_window", SimpleNamespace(
            logview=SimpleNamespace(append=messages.append)), raising=False)
        scanner = EcuScanner.__new__(EcuScanner)
        target = EcuIdent("8", "VSeA", "SW557", db_version, "OBC", "BCB", "obc.json",
                          "CAN", [], "DE")
        scanner.ecu_database = SimpleNamespace(targets=[target], addr_group_mapping={"DE": "BCB"})
        scanner.ecus, scanner.approximate_ecus, scanner.num_ecu_found = {}, {}, 0
        found = scanner.check_ecu2("8", "VSeA", "SW557", version, None, "DE", "CAN")
        return scanner, found, messages
    return run


def test_text_version_without_match_is_reported(scan):
    scanner, found, messages = scan("2019_JUL_31_08H00", "2021_JAN_01_08H00")
    assert found is True  # the ECU answered: no need to try the old method
    assert not scanner.ecus and not scanner.approximate_ecus
    assert len(messages) == 1
    assert "red" in messages[0] and "2021_JAN_01_08H00" in messages[0]


def test_numeric_version_still_picks_the_closest_file(scan):
    scanner, _, messages = scan("0402", "0403")
    assert list(scanner.approximate_ecus) == ["OBC"]
    assert len(messages) == 1 and "blue" in messages[0]


def test_exact_version_is_reported_once(scan):
    scanner, _, messages = scan("2019_JUL_31_08H00", "2019_JUL_31_08H00")
    assert len(scanner.ecus) == 1
    assert len(messages) == 1 and "green" in messages[0]
