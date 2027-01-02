"""Addresses, scan and connection of the ECUs over DoIP."""
import json
from types import SimpleNamespace

import pytest

from ddt4all.core.ecu import ecu_database, ecu_scanner
from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.core.ecu.ecu_ident import EcuIdent
import ddt4all.options as options

NAVIGATION = {"protocol": "", "funcaddr": "58", "funcname": "Navigation"}


@pytest.fixture(autouse=True)
def vehicle(monkeypatch):
    for name in ("addressing", "doip_addressing"):
        monkeypatch.setattr(ecu_database, name, {})
    monkeypatch.setattr(ecu_database, "logical_addressing", {})
    monkeypatch.setattr(options, "simulation_mode", False)
    monkeypatch.setattr(options, "main_window", SimpleNamespace(logview=[]))
    monkeypatch.setitem(options.configuration, "doip_scan", True)
    ecu_database.set_vehicle_addressing({
        "addressing": {}, "DoIP": {"Navigation": 0x58},
        "logical_can": {"26": 0x1026, "D4": 0x10D4},
        "logical_doip": {"D4": 0xD4, "2B": 0x102B},
    })


class Vehicle:
    """A DoIPDevice with one ECU: the navigation, at the logical address 0058."""
    is_doip_device = True
    vehicle_info = []
    answers = {
        "1003": "50 03", "1001": "50 01", "22F1A0": "62 F1 A0 C2", "22F18A": "62 F1 8A 4C 47 45",
        "22F194": "62 F1 94 53 4F 46 54", "22F195": "62 F1 95 56 45 52",
    }

    def __init__(self):
        self.target_address = None
        self.asked = []

    def connectionStat(self):
        return True

    def init_can(self):
        return True

    def set_target_address(self, address):
        assert address is None or isinstance(address, int)
        self.target_address = address
        self.asked.append(address)

    def cmd(self, request):
        return self.answers[request] if self.target_address == 0x58 else "WRONG RESPONSE"

    def start_session_can(self, request):
        return self.cmd(request).startswith("50")

    def request(self, req, positive="", cache=True):
        return self.cmd(req)


def ecu_file(obd, logical=None):
    function = {"tag": "Function", "attributes": {"LogicalAddress": logical} if logical else {}}
    header = {"tag": "xml", "children": [{"tag": "Target", "children": [function]}]}
    ecu = EcuFile(None)
    ecu.ecu_protocol, ecu.funcaddr, ecu.header = obd["protocol"] or "DOIP", obd["funcaddr"], header
    return ecu


def test_addresses_of_the_database_are_hexadecimal():
    address = ecu_database.get_logical_address
    assert address("DOIP", "58") == 0x58
    assert address("DOIP", "2B") == 0x102B  # the vehicle file wins
    assert address("DOIP", "EF", "10EF") == 0x10EF  # then the ECU file
    # Security Gateway 4: one address in the database, on both networks
    assert (address("DOIP", "D4"), address("CAN", "D4")) == (0xD4, 0x10D4)
    # The gateway only knows the addresses of the vehicle file
    assert address("CAN", "7A", "007A") is None


@pytest.mark.parametrize("project", ["XCBPH2", None])
def test_scan_asks_the_ethernet_ecus_at_their_address(monkeypatch, project):
    target = EcuIdent("194", "LGE", "SOFT", "VER", "AIVI2", "Navigation", "aivi2.json", "DOIP", [], "58")
    scanner = ecu_scanner.EcuScanner.__new__(ecu_scanner.EcuScanner)
    scanner.qapp = None
    scanner.ecu_database = SimpleNamespace(
        targets=[target], addr_group_mapping={}, addr_group_mapping_long={},
        vehiclemap={"XCBPH2": [("CAN", "26"), ("DOIP", "D4")]}, available_addr_doip=["D4"])
    scanner.clear()
    device = Vehicle()
    monkeypatch.setattr(options, "elm", device, raising=False)

    scanner.scan_doip(vehiclefilter=project)

    assert device.asked == [0x58, 0xD4]
    assert list(scanner.ecus.values()) == [target]
    assert target.addr == "58"


def test_database_gives_the_ethernet_ecus(monkeypatch, tmp_path):
    import zipfile
    target = {"group": "Navigation", "protocol": "", "projects": ["xCBPh2"], "address": "58",
              "ecuname": "AIVI2", "autoidents": []}
    with zipfile.ZipFile(tmp_path / "ecu.zip", "w") as archive:
        archive.writestr("db.json", json.dumps({"aivi2.json": target}))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(options, "zip_file", str(tmp_path / "ecu.zip"))
    monkeypatch.setattr(options, "xml_database", False)

    database = ecu_database.EcuDatabase()

    assert database.available_addr_doip == ["58"]
    assert database.vehiclemap == {"XCBPH2": [("DOIP", "58")]}
    assert database.targets[0].protocol == "DOIP"
    assert database.addr_group_mapping["58"] == "Navigation"


def test_ecu_file_without_protocol_is_on_ethernet_and_saved_as_it_was(tmp_path):
    path = tmp_path / "aivi2.json"
    path.write_text(json.dumps({"obd": NAVIGATION, "devices": [], "requests": [], "data": {}}))
    ecu = EcuFile(str(path), True)
    assert ecu.ecu_protocol == "DOIP"
    assert json.loads(ecu.dumpJson())["obd"] == NAVIGATION
    assert ecu.dump_idents()["protocol"] == ""


@pytest.mark.parametrize("protocol, address, logical", [
    ("", "58", 0x58), ("", "2B", 0x102B), ("CAN", "26", 0x1026), ("CAN", "D4", 0x10D4)])
def test_each_ecu_is_connected_at_its_own_address(monkeypatch, protocol, address, logical):
    device = Vehicle()
    device.target_address = 0x77  # the previous ECU
    monkeypatch.setattr(options, "elm", device, raising=False)
    assert ecu_file({"protocol": protocol, "funcaddr": address}).connect_to_hardware() is True
    assert device.target_address == logical


def test_reason_when_an_ecu_cannot_be_reached(monkeypatch):
    device = Vehicle()
    monkeypatch.setattr(options, "elm", device, raising=False)
    on_can = ecu_file({"protocol": "CAN", "funcaddr": "7A"}, "007A")
    assert on_can.connect_to_hardware() is False
    assert device.target_address is None
    assert on_can.connection_error

    monkeypatch.setattr(options, "elm", SimpleNamespace(is_doip_device=False))
    navigation = ecu_file(NAVIGATION)
    assert navigation.connect_to_hardware() is False
    assert "DoIP" in navigation.connection_error
    monkeypatch.setattr(options, "simulation_mode", True)
    assert navigation.connect_to_hardware() is True


@pytest.mark.parametrize("protocol, address, there", [("CAN", "26", False), ("", "58", True)])
def test_is_responding_asks_the_ecu(monkeypatch, protocol, address, there):
    device = Vehicle()
    device.answers = {"10C0": "NR:12:SubFunction Not Supported"}
    monkeypatch.setattr(options, "elm", device, raising=False)
    ecu = ecu_file({"protocol": protocol, "funcaddr": address})
    assert ecu.connect_to_hardware() is True
    assert ecu.is_responding() is there
