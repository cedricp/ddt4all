"""ecu.zip must hold what the DDT2000 XML files hold."""

import json
import zipfile

import pytest

from ddt4all.core.ecu.ecu_database import EcuDatabase, getXmlVersion, getZipVersion
from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.core.parameters.helpers import convertEcuXML, zipConvertXML
import ddt4all.options as options

WIDGET = '<Rectangle Left="1" Top="2" Width="3" Height="4"/><Font Name="Arial" Size="8,5" Bold="1" Italic="0" Color="255"/>'


def screen(name, text):
    return ('<Screen Name="%s" Width="10" Height="20" Color="0" WindowState="2">'
            '<Label Text="%s" Color="1" Alignment="2">%s</Label>'
            '<Display DataName="D" RequestName="R" Color="1" Width="5">%s'
            '<Threshold Value=" 1" Color="255"><Sound Name="beep"/></Threshold></Display></Screen>'
            % (name, text, WIDGET, WIDGET))


XML = """<?xml version="1.0" encoding="utf-8"?>
<DDT xmlns="http://www-diag.renault.com/2002/ECU"><Generator name="lib" version="2"/>
<Target Name="ECU" group="G">
 <Projects>
  <X95/> <XFA/>
 </Projects>
 <AutoIdents><AutoIdent DiagVersion="1" Supplier="S" Soft="2" Version="3" SoftNumber="4"/></AutoIdents>
 <Function Name="F" Address="38" LogicalAddress="4660"/>
 <CAN BaudRate="500000"><SendId><CANId Value="1861" Extended="1"/></SendId>
  <ReceiveId><CANId Value="1893"/></ReceiveId></CAN>
 <Devices><Device Name="DTC1" DTC="17" Type="1" OBD="18"><Mnemonic>M1</Mnemonic>
  <Test Type="28" Severity="0"><Description>short</Description></Test></Device></Devices>
 <Requests Endian="Big"><Request Name="R"><Comment>why</Comment><DossierMaintenabilite/>
  <Sent><SentBytes>2101</SentBytes><VariableLength/></Sent>
  <Received MinBytes="3"><ReplyBytes>610100</ReplyBytes>
   <DataItem Name="D" FirstByte="6" BitOffset="5" Ref="1"/><DataItem Name="D" FirstByte="21" BitOffset="2"/>
  </Received></Request></Requests>
 <Datas>
  <Data Name="Unsigned"><Bits count="8" signed="0"><Scaled/></Bits></Data>
  <Data Name="Signed"><Bits count="8" signed="1"><Scaled/></Bits></Data>
  <Data Name="Default"><Bits count="8"><Scaled/></Bits></Data>
  <Data Name="D"><Mnemonic>DID</Mnemonic><Comment>&lt;b&gt;bold&lt;/b&gt;</Comment>
   <Description>long text</Description><Bits count="8" signed="0"><List><Item Value="192" Text="High"/></List></Bits></Data>
 </Datas>
 <Categories><Category Name="A">""" + screen("S", "one") + screen("S (2)", "other") + """</Category>
  <Category Name="B">""" + screen("S", "two") + """</Category>
  <Category Name="C">""" + screen("S", "one") + """</Category>
  <Category Name="A">""" + screen("T", "last") + """</Category></Categories>
</Target></DDT>"""


@pytest.fixture
def converted(tmp_path):
    path = tmp_path / "ecu.xml"
    path.write_text(XML, encoding="utf-8")
    js, layout, ident = convertEcuXML(str(path))
    return json.loads(js), json.loads(layout), ident


def test_only_signed_1_is_signed(converted):
    data = converted[0]["data"]
    assert "signed" not in data["Unsigned"]
    assert "signed" not in data["Default"]
    assert data["Signed"]["signed"] is True


def test_projects_hold_no_text_node(converted):
    assert converted[2]["projects"] == ["X95", "XFA"]


def test_screens_with_the_same_name_are_all_kept(converted):
    layout = converted[1]
    assert layout["categories"] == {"A": ["S", "S (2)", "T"], "B": ["S (3)"], "C": ["S"]}
    labels = {name: content["labels"][0]["text"] for name, content in layout["screens"].items()}
    assert labels == {"S": "one", "S (2)": "other", "S (3)": "two", "T": "last"}
    assert layout["screens"]["S"]["windowstate"] == "2"
    assert layout["screens"]["S"]["displays"][0]["thresholds"] == [
        {"value": " 1", "color": "rgb(255,0,0)", "sounds": ["beep"]}]


def test_details_are_kept(converted):
    js = converted[0]
    assert js["autoidents"][0]["softnumber"] == "4"
    data = js["data"]["D"]
    assert (data["comment"], data["rawcomment"], data["description"], data["mnemonic"]) == (
        "bold", "<b>bold</b>", "long text", "DID")
    request = js["requests"][0]
    assert (request["comment"], request["maintainability"], request["variablelength"]) == ("why", True, True)
    assert request["receivebyte_dataitems"]["D"] == {
        "firstbyte": 21, "bitoffset": 2, "others": [{"firstbyte": 6, "bitoffset": 5, "ref": True}]}
    device = js["devices"][0]
    assert (device["mnemonic"], device["obd"]) == ("M1", "18")
    assert device["tests"] == [{"tag": "Test", "attributes": {"Type": "28", "Severity": "0"},
                                "children": [{"tag": "Description", "text": "short"}]}]
    target = [c for c in js["header"]["children"] if c["tag"] == "Target"][0]
    assert target["attributes"] == {"Name": "ECU", "group": "G"}
    header = {c["tag"]: c for c in target["children"]}
    assert set(header) == {"Projects", "Function", "CAN"}
    assert header["Function"]["attributes"]["LogicalAddress"] == "4660"
    assert header["CAN"]["children"][0]["children"][0]["attributes"] == {"Value": "1861", "Extended": "1"}


def test_rare_spellings_are_understood(tmp_path):
    xml = (XML.replace("Alignment=", "Alignement=").replace("Bold=", "bold=").replace("<Scaled/>", '<Scaled unit="s"/>')
           .replace("<DossierMaintenabilite/>", "<Blob/>").replace("&lt;b&gt;bold&lt;/b&gt;", "&lt;b&gt;")
           .replace("</Screen>", '<Message Text="wait"/><Button Text="B">%s<Message text="sure"/></Button></Screen>' % WIDGET))
    path = tmp_path / "ecu.xml"
    path.write_text(xml, encoding="utf-8")
    js, layout, _ident = convertEcuXML(str(path))
    js = json.loads(js)
    screen_dict = json.loads(layout)["screens"]["S"]
    assert screen_dict["labels"][0]["alignment"] == "2"
    assert screen_dict["labels"][0]["font"]["bold"] == "1"
    assert screen_dict["messages"] == ["wait"]
    assert (screen_dict["buttons"][0]["messages"], screen_dict["buttons"][0]["fontcolor"]) == (["sure"], "rgb(255,0,0)")
    assert js["data"]["Signed"]["unit"] == "s"
    assert js["requests"][0]["blob"] is True
    assert js["data"]["D"]["rawcomment"] == "<b>"
    path = tmp_path / "ecu.json"
    path.write_text(json.dumps(js))
    assert json.loads(EcuFile(str(path), True).dumpJson()) == js


def test_json_is_unchanged_by_a_load_and_save(converted, tmp_path):
    path = tmp_path / "ecu.json"
    path.write_text(json.dumps(converted[0]))
    assert json.loads(EcuFile(str(path), True).dumpJson()) == converted[0]


def test_zip_holds_every_file(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(options, "ecus_dir", "./ecus")
    (tmp_path / "ecus").mkdir()
    (tmp_path / "ecus" / "one.xml").write_text(XML, encoding="utf-8")
    (tmp_path / "ecus" / "broken.xml").write_text("<DDT>", encoding="utf-8")
    zipConvertXML("out.zip")
    assert getZipVersion("out.zip") == ""
    with zipfile.ZipFile("out.zip") as zf:
        assert sorted(zf.namelist()) == ["db.json", "one.json", "one.json.layout"]
        assert list(json.loads(zf.read("db.json"))) == ["one.json"]


def test_zip_version(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(options, "ecus_dir", "./ecus")
    (tmp_path / "ecus").mkdir()
    (tmp_path / "ecus" / "one.xml").write_text(XML, encoding="utf-8")
    assert EcuDatabase().zip_version is None
    zipConvertXML(dbversion="v6")
    database = EcuDatabase()
    assert (database.zip_version, database.numecu) == ("v6", 1)
    # Older versions of DDT4ALL take every key of db.json for an ECU
    with zipfile.ZipFile("ecu.zip") as zf:
        assert list(json.loads(zf.read("db.json"))) == ["one.json"]


def test_version_in_db_json_is_not_an_ecu(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    with zipfile.ZipFile("ecu.zip", "w") as zf:
        zf.writestr("db.json", '{"version": "v7"}')
    database = EcuDatabase()
    assert (database.zip_version, database.numecu) == ("v7", 0)


@pytest.mark.parametrize("date, version", [
    ("<Date>2026-01-27T12:38:43</Date>", "2026-01-27"),
    ("<Date>23.09.2020 12:37:02</Date>", "23.09.2020"),
    ("", ""),
])
def test_version_of_the_xml_database(monkeypatch, tmp_path, date, version):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(options, "ecus_dir", "ecus/")
    assert getXmlVersion() is None
    (tmp_path / "ecus").mkdir()
    (tmp_path / "ecus" / "eculist.xml").write_text("<ecus>" + date + "</ecus>", encoding="utf-8")
    database = EcuDatabase()
    assert (database.zip_version, database.xml_version) == (None, version)
