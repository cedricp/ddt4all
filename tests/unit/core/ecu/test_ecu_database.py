import json
import zipfile

import ddt4all.core.elm.elm as elm_module
import ddt4all.options as options
from ddt4all.core.ecu.ecu_database import EcuDatabase
from ddt4all.core.ecu.ecu_file import EcuFile


def test_vehiclemap_keeps_full_project_codes_from_json_targets(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    json_dir = tmp_path / "json"
    json_dir.mkdir()
    (json_dir / "test.json.targets").write_text(
        json.dumps(
            [
                {
                    "diagnostic_version": "01",
                    "supplier_code": "SUPPLIER",
                    "soft_version": "SOFT",
                    "version": "0001",
                    "group": "UCH",
                    "projects": ["X95PH2"],
                    "protocol": "CAN",
                    "address": "26",
                }
            ]
        )
    )

    database = EcuDatabase()

    assert database.vehiclemap == {"X95PH2": [("CAN", "26")]}


def test_vehiclemap_keeps_full_project_codes_from_zip_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dbdict = {
        "test.json": {
            "group": "UCH",
            "protocol": "CAN",
            "projects": ["X95PH2"],
            "address": "26",
            "ecuname": "Test ECU",
            "autoidents": [
                {
                    "diagnostic_version": "01",
                    "supplier_code": "SUPPLIER",
                    "soft_version": "SOFT",
                    "version": "0001",
                }
            ],
        }
    }
    with zipfile.ZipFile("ecu.zip", mode="w") as zf:
        zf.writestr("db.json", json.dumps(dbdict))

    database = EcuDatabase()

    assert database.vehiclemap == {"X95PH2": [("CAN", "26")]}


def test_zip_database_adds_each_identification_once(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ident = {"diagnostic_version": "01", "supplier_code": "SUPPLIER", "soft_version": "SOFT"}
    dbdict = {
        "two_idents.json": {
            "group": "UCH", "protocol": "CAN", "projects": ["X95PH2"], "address": "26",
            "ecuname": "Two idents",
            "autoidents": [dict(ident, version="0001"), dict(ident, version="0002")],
        },
        "no_ident.json": {
            "group": "ABS", "protocol": "CAN", "projects": ["X95PH2"], "address": "28",
            "ecuname": "No ident", "autoidents": [],
        },
    }
    with zipfile.ZipFile("ecu.zip", mode="w") as zf:
        zf.writestr("db.json", json.dumps(dbdict))

    database = EcuDatabase()

    assert database.numecu == 2
    assert [(t.href, t.version) for t in database.targets] == [
        ("two_idents.json", "0001"),
        ("two_idents.json", "0002"),
        ("no_ident.json", ""),
    ]


def test_all_three_sources_are_loaded_and_json_targets_come_first(tmp_path, monkeypatch):
    """./json/*.json.targets, ecu.zip and ecus/eculist.xml loaded together.

    The same identification is present in ./json and in ecu.zip: both entries
    are kept, nothing is overwritten, and the user's ./json file comes first.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(options, "ecus_dir", "ecus/")
    ident = {"diagnostic_version": "01", "supplier_code": "SUPPLIER",
             "soft_version": "SOFT", "version": "0001"}

    # 1. ./json/*.json.targets: the user's own file, same identification as in ecu.zip
    json_dir = tmp_path / "json"
    json_dir.mkdir()
    (json_dir / "user_uch.json.targets").write_text(json.dumps(
        [dict(ident, group="UCH", projects=["X95PH2"], protocol="CAN", address="26")]
    ))

    # 2. ecu.zip: the same identification, plus a file with another one
    dbdict = {
        "zip_uch.json": {
            "group": "UCH", "protocol": "CAN", "projects": ["X95PH2"], "address": "26",
            "ecuname": "Zip UCH", "autoidents": [ident, dict(ident, version="0002")],
        },
    }
    with zipfile.ZipFile("ecu.zip", mode="w") as zf:
        zf.writestr("db.json", json.dumps(dbdict))

    # 3. ecus/eculist.xml: the same identification once more (address 38 = 0x26)
    ecus_dir = tmp_path / "ecus"
    ecus_dir.mkdir()
    (ecus_dir / "eculist.xml").write_text("""\
<ECUlist>
  <Function Address="38">
    <Target group="UCH" href="xml_uch.xml" Name="Xml UCH">
      <Protocol>CAN</Protocol>
      <Projects><X95PH2/></Projects>
      <AutoIdents>
        <AutoIdent DiagVersion="01" Supplier="SUPPLIER" Soft="SOFT" Version="0001"/>
      </AutoIdents>
    </Target>
  </Function>
</ECUlist>
""")

    database = EcuDatabase()

    assert database.numecu == 3
    assert [(t.name, t.version) for t in database.targets] == [
        ("user_uch.json", "0001"),
        ("Zip UCH", "0001"),
        ("Zip UCH", "0002"),
        ("Xml UCH", "0001"),
    ]
    assert len({id(t) for t in database.targets}) == len(database.targets)
    assert database.vehiclemap == {"X95PH2": [("CAN", "26")]}


def test_missing_zip_database_is_nonfatal_and_later_install_is_detected(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(options, "ecus_dir", "ecus/")
    (tmp_path / "ecus").mkdir()

    database = EcuDatabase()

    assert database.numecu == 0

    dbdict = {
        "test.json": {
            "group": "UCH",
            "protocol": "CAN",
            "projects": ["X95PH2"],
            "address": "26",
            "ecuname": "Test ECU",
            "autoidents": [],
        }
    }
    with zipfile.ZipFile(tmp_path / "ecu.zip", mode="w") as archive:
        archive.writestr("db.json", json.dumps(dbdict))

    installed_database = EcuDatabase()

    assert installed_database.numecu > 0
    assert installed_database.vehiclemap == {"X95PH2": [("CAN", "26")]}


def test_vehiclemap_keeps_full_project_codes_from_xml_database(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    ecus_dir = tmp_path / "ecus"
    ecus_dir.mkdir()
    (ecus_dir / "eculist.xml").write_text(
        """\
<ECUlist>
  <Function Address="38">
    <Target group="UCH" href="test.xml" Name="Test ECU">
      <Protocol>CAN</Protocol>
      <Projects>
        <X95PH2/>
      </Projects>
      <AutoIdents>
        <AutoIdent
          DiagVersion="01"
          Supplier="SUPPLIER"
          Soft="SOFT"
          Version="0001"
        />
      </AutoIdents>
    </Target>
  </Function>
</ECUlist>
"""
    )

    database = EcuDatabase()

    assert database.vehiclemap == {"X95PH2": [("CAN", "26")]}


def test_vehiclemap_does_not_truncate_project_codes(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    database = EcuDatabase()
    database.vehiclemap = {}

    database.addVehicleMapEntry("X95PH2", "CAN", "26")

    assert database.vehiclemap == {"X95PH2": [("CAN", "26")]}


def test_connect_to_hardware_sets_brp_for_250k_can_auto(monkeypatch):
    monkeypatch.setattr(options, "simulation_mode", False)
    monkeypatch.setattr(elm_module, "get_can_addr", lambda txa: "01")
    monkeypatch.setattr(elm_module, "get_can_addr_ext", lambda txa: "01")

    captured = {}

    class FakeELM:
        def init_can(self):
            pass

        def set_can_addr(self, addr, ecu_conf, canline):
            captured["addr"] = addr
            captured["ecu_conf"] = ecu_conf
            captured["canline"] = canline

    monkeypatch.setattr(options, "elm", FakeELM())

    ecu = EcuFile.__new__(EcuFile)
    ecu.ecu_protocol = "CAN"
    ecu.ecu_send_id = "7E0"
    ecu.ecu_recv_id = "7E8"
    ecu.ecuname = "Test ECU"
    ecu.baudrate = 250000

    ecu.connect_to_hardware(canline=0)

    assert captured["ecu_conf"]["brp"] == "1"
    assert captured["canline"] == 0

    ecu.baudrate = 500000
    captured.clear()
    ecu.connect_to_hardware(canline=0)

    # brp = "0" is set for 500 kbit/s ECUs (e.g. R-Link 1 / Navigation-UCC-ITM)
    assert captured["ecu_conf"].get("brp") == "0"
