"""Tests of the projects.json generator (ddt4all parameters, dumpVehicles)."""

import json

import pytest

import ddt4all.core.parameters.helpers as helpers


def function(address, name, *ids):
    nodes = "".join('<Address Extended="%s" Xid="%s" Rid="%s"/>' % i for i in ids)
    return ('<Function Address="%d" Name="%s"><Name>%s</Name><ProtocolList>'
            '<Protocol Name="DiagOnCAN">%s</Protocol></ProtocolList></Function>'
            % (address, name, name, nodes))


def project(code, protocols=""):
    return ('<project code="%s" name="Car"><addressing>%s/addressing.xml</addressing>'
            '<ProtocolList>%s</ProtocolList></project>' % (code, code, protocols))


def logical(address, name, **protocols):
    nodes = "".join('<Protocol Name="%s"><LogicalAddress>%s</LogicalAddress></Protocol>' % p for p in protocols.items())
    return ('<Function Address="%d" Name="%s"><Name>%s</Name><ProtocolList>%s</ProtocolList></Function>'
            % (address, name, name, nodes))


LOGICAL = (logical(0x58, "Navigation", DiagOnCANFD="1111", DiagOnCAN="1058", DoIP="0058", KWP2000="0002")
           + logical(0x0E, "Sonar", DiagOnCAN="000E") + logical(0x26, "BCM", DiagOnCAN="0026"))
PROJECT_BCM = '<Protocol Name="DiagOnCan"><Fct Name="BCM" Value="0x0026"><LogicalAddress>1126</LogicalAddress></Fct></Protocol>'
ABS = function(0x2D, "ABS", ("0", "740", "760"), ("1", "18DA2DF1", "18DAF12D"))
PRESENT_29 = ('<Protocol Name="%s"><Fct Name="ABS" Value="0x002d">'
              '<Address Present="%s" Extended="0" Xid="740" Rid="760"/>'
              '<Address Present="1" Extended="1" Xid="18DA2DF1" Rid="18DAF12D"/>'
              '</Fct></Protocol>')
CLASSIC_11 = ('<Protocol Name="DiagOnCan"><Fct Name="ABS" Value="0x002d">'
              '<Address Present="1" Extended="0" Xid="740" Rid="760"/></Fct></Protocol>')


@pytest.fixture
def projects(tmp_path, monkeypatch):
    vehicles = tmp_path / "vehicles"
    files = {
        "GenericAddressing.xml": ABS + logical(0x29, "Clim", DiagOnCAN="1029", DoIP="0029") + function(0x7A, "ECM", ("0", "7E0", "7E8")),
        "A/addressing.xml": function(0xD5, "eCALL", ("1", "27C4A31", "18DAF1E5")),
        "B/addressing.xml": LOGICAL + function(0x30, "X", ("1", " 18DA30F2", "18DAF230")),
        "C/addressing.xml": "",
        "D/addressing.xml": "",
        "E/addressing.xml": "",
    }
    for name, content in files.items():
        path = vehicles / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<Functions>%s</Functions>" % content)
    doip = '<Protocol Name="DoIP"><Fct Name="ABS" Value="0x002d"/></Protocol>'
    (vehicles / "projects.xml").write_text(
        "<projects><Manufacturer><name>RENAULT</name>%s</Manufacturer></projects>" % (
            project("A", doip) + project("B", PRESENT_29 % ("DiagOnCan", "0") + PROJECT_BCM)
            + project("C", PRESENT_29 % ("DiagOnCan", "1"))
            + project("D", PRESENT_29 % ("DiagOnCANFD", "0"))
            + project("E", PRESENT_29 % ("DiagOnCANFD", "0") + CLASSIC_11)))
    (tmp_path / "ecus").mkdir()
    (tmp_path / "ecus" / "eculist.xml").write_text("<ecus><Date>2026-01-27T12:38:43</Date></ecus>")
    output = tmp_path / "new folder" / "projects.json"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(helpers, "get_new_projects_path", lambda: output)
    helpers.dumpVehicles("v6")
    data = json.loads(output.read_text(encoding="utf-8"))
    assert (data["version"], data["date"]) == ("v6", "2026-01-27")
    data = data["projects"]
    return {value["code"]: value for value in data.values()}


def test_vehicles_do_not_share_their_addresses(projects):
    assert "D5" in projects["A"]["dnat_ext"]
    assert "D5" not in projects["B"]["dnat_ext"]
    assert "D5" not in projects["B"]["addressing"]
    assert projects["A"]["DoIP"] == {"ABS": 0x2D}
    assert projects["C"]["DoIP"] == {}


def test_generic_addresses_fill_the_gaps(projects):
    assert all(p["dnat"]["7A"] == "7E0" for p in projects.values())


def test_all_gathers_every_vehicle(projects):
    assert {"2D", "30", "D5"} <= set(projects["ALL"]["dnat_ext"])
    assert projects["ALL"]["DoIP"] == {"ABS": 0x2D, "Navigation": 0x58}


def test_wrong_ids_are_fixed(projects):
    assert projects["A"]["dnat_ext"]["D5"] == "18DAE5F1"
    assert projects["A"]["snat_ext"]["D5"] == "18DAF1E5"
    assert projects["B"]["dnat_ext"]["30"] == "18DA30F2"


def test_11_bit_id_is_dropped_only_when_the_vehicle_uses_29_bits(projects):
    # on classic CAN (B), or on CAN FD without any classic CAN ID (D)
    for code in ("B", "D"):
        assert "2D" not in projects[code]["dnat"] and "2D" not in projects[code]["snat"]
        assert projects[code]["dnat_ext"]["2D"] == "18DA2DF1"
    # both present (C), 29 bits on CAN FD but 11 bits on classic CAN (E): unchanged
    for code in ("C", "E"):
        assert projects[code]["dnat"]["2D"] == "740"


def test_all_uses_29_bits_when_a_vehicle_requires_it(projects):
    assert "2D" not in projects["ALL"]["dnat"] and "2D" not in projects["ALL"]["snat"]
    assert projects["ALL"]["dnat_ext"]["2D"] == "18DA2DF1"
    assert projects["ALL"]["dnat"]["7A"] == "7E0"


def test_vehicles_folder_of_the_chosen_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setitem(helpers.options.configuration, "database_path", "")
    assert helpers.find_vehicles_folder() == "vehicles"

    database = tmp_path / "ddt2000"
    database.mkdir()
    monkeypatch.setitem(helpers.options.configuration, "database_path", str(database))
    (tmp_path / "vehicles").mkdir()  # Only with the lists of the user
    assert helpers.find_vehicles_folder() == str(database / "vehicles")

    (tmp_path / "vehicles" / "projects.xml").write_text("")
    assert helpers.find_vehicles_folder() == "vehicles"


def test_logical_addresses_are_the_ones_of_the_vehicle(projects):
    # 0E: the file only repeats the address. 26: projects.xml knows better than the file
    assert projects["B"]["logical_can"] == {"58": 0x1058, "0E": 0x100E, "26": 0x1126}
    assert projects["B"]["logical_doip"] == {"58": 0x58}
    assert projects["B"]["DoIP"] == {"Navigation": 0x58}  # not in projects.xml


def test_generic_addresses_give_no_doip_to_a_vehicle(projects):
    for code in "ACDE":
        assert projects[code]["logical_can"] == projects[code]["logical_doip"] == {}
    assert projects["ALL"]["logical_doip"] == {"58": 0x58}
    assert projects["ALL"]["logical_can"] == {"29": 0x1029, "58": 0x1058, "0E": 0x100E, "26": 0x1126}


def test_projects_file_of_the_program():
    """Only the vehicles that have DoIP in the DDT2000 files have it."""
    from ddt4all.file_manager import BASE_DIR
    data = json.loads((BASE_DIR / "resources" / "projects.json").read_text(encoding="utf-8"))
    assert data["version"] and data["date"]
    vehicles = {vehicle["code"]: vehicle for vehicle in data["projects"].values()}
    assert set(vehicles["XCBPH2"]["logical_doip"]) == {"58", "6F", "77", "D4", "EB"}
    assert vehicles["X06"]["logical_doip"] == {}
    for vehicle in vehicles.values():
        assert {"%02X" % address for address in vehicle["DoIP"].values()} >= set(vehicle["logical_doip"])
