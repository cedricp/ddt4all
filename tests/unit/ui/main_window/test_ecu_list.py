"""Names and order of the groups in the ECU list."""

from types import SimpleNamespace

import PyQt5.QtWidgets as widgets
import pytest

import ddt4all.options as options
from ddt4all.ui.main_window.ecu_list import EcuList


@pytest.fixture
def ecu_list(qapp, mocker, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    mocker.patch.object(options, "save_config")
    monkeypatch.setitem(options.configuration, "eculist_sort_mode", "short")
    monkeypatch.setitem(options.configuration, "last_selected_vehicle", None)
    monkeypatch.setitem(options.configuration, "last_opened_ecu", None)
    groups = {"01": ("4WD", "4 wheels Drive"), "02": ("TDB", "Meter Cluster"), "03": ("ABS", "ABS"),
              "04": ("ODS", "Occupant Detection"), "05": ("ODS", "ODS Module"), "06": ("EPS", "")}
    targets = [SimpleNamespace(name="ecu" + addr, addr=addr, protocol="CAN", supplier="", diagversion="", soft="",
                               version="", projects=["X95"]) for addr in groups]
    database = SimpleNamespace(targets=targets, addr_group_mapping={k: v[0] for k, v in groups.items()},
                               addr_group_mapping_long={k: v[1] for k, v in groups.items()})
    return EcuList(SimpleNamespace(ecu_database=database, getNumEcuDb=lambda: len(targets)),
                   widgets.QListWidget(), {"projects": {}})


def names(ecu_list):
    items = [ecu_list.list.topLevelItem(i) for i in range(ecu_list.list.topLevelItemCount())]
    return [(item.text(0), item.toolTip(0)) for item in items]


def test_short_and_full_names_of_the_groups(ecu_list):
    short = [("4WD", "4 wheels Drive"), ("ABS", "ABS"), ("EPS", ""), ("ODS", "ODS Module / Occupant Detection"),
             ("TDB", "Meter Cluster")]
    assert names(ecu_list) == short

    meter = ecu_list.list.topLevelItem(4)
    meter.setExpanded(True)
    meter.child(0).setHidden(True)
    options.set_eculist_sort_mode("full")
    ecu_list.update_group_names()
    assert names(ecu_list) == [
        ("4 wheels Drive - [4WD]", "4WD"), ("ABS", "ABS"), ("EPS", ""), ("Meter Cluster - [TDB]", "TDB"),
        ("ODS Module / Occupant Detection - [ODS]", "ODS")]
    # The chosen vehicle and the open groups stay
    assert meter.isExpanded() and meter.child(0).isHidden() and meter.child(0).text(0) == "ecu02"

    options.set_eculist_sort_mode("short")
    ecu_list.update_group_names()
    assert names(ecu_list) == short


def test_names_are_the_default_only_without_configuration(tmp_path, monkeypatch):
    monkeypatch.setattr(options, "configuration", dict(options.configuration))
    monkeypatch.setattr(options, "get_config_dir", lambda: tmp_path)
    monkeypatch.setenv("LANG", "en_US")
    options.load_configuration()
    for _start in range(2):  # created, then read again
        assert (options.get_carlist_sort_mode(), options.get_eculist_sort_mode()) == ("name", "full")
        options.load_configuration()

    (tmp_path / "config.json").write_text('{"lang": "en_US"}', encoding="utf-8")
    options.load_configuration()
    assert (options.get_carlist_sort_mode(), options.get_eculist_sort_mode()) == ("code", "short")


def test_all_the_vehicles_stay_first(ecu_list, monkeypatch):
    ecu_list.vehicles = {"projects": {"[X95] - Megane": {}, "All": {}, "[AS1] - Alpine A110": {}}}
    for mode, second in (("name", "Alpine A110 - [AS1]"), ("code", "[AS1] - Alpine A110")):
        monkeypatch.setitem(options.configuration, "carlist_sort_mode", mode)
        ecu_list.populateVehicleCombo()
        assert [ecu_list.vehicle_combo.itemText(i) for i in range(2)] == ["All", second]
