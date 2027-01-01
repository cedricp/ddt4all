"""The database can be anywhere: a zip file, or a folder with the DDT2000 files."""

import json
import zipfile

import pytest

from ddt4all.core.ecu.ecu_database import EcuDatabase, findDatabase, getXmlVersion, getZipVersion
from ddt4all.core.ecu.ecu_file import EcuFile
from ddt4all.core.parameters.helpers import zipConvertXML
import ddt4all.options as options

ECU = '<Target Name="%s"><Target/><Function Address="38"/></Target>'
ECULIST = """<EcuList><Date>%s</Date><Function Address="38"><Target href="%s.xml" Name="%s" group="UCH">
<Protocol>DiagOnCAN</Protocol><AutoIdents/><Projects><X95/></Projects></Target></Function></EcuList>"""


@pytest.fixture(autouse=True)
def folders(monkeypatch, tmp_path):
    """A database of each kind, and others in the current directory which must not be used."""
    for name in ("zip_file", "xml_database", "ecus_dir", "graphics_dir"):
        monkeypatch.setattr(options, name, getattr(options, name))
    monkeypatch.setattr(options, "configuration", dict(options.configuration))
    for folder, name in (("current", "current"), ("my ddt2000 [x]", "chosen")):
        ecus = tmp_path / folder / "ecus"
        ecus.mkdir(parents=True)
        (ecus / "eculist.xml").write_text(ECULIST % (name, name, name), encoding="utf-8")
        (ecus / (name + ".xml")).write_text(ECU % name, encoding="utf-8")
        (tmp_path / folder / "graphics").mkdir()
        (tmp_path / folder / "graphics" / "a.gif").write_bytes(b"gif")
    # As in DDT2000
    (tmp_path / "my ddt2000 [x]" / "EcuList.xml").write_text("<EcuList/>", encoding="utf-8")
    for path, version in ((tmp_path / "current" / "ecu.zip", "v1"), (tmp_path / "other.zip", "v2")):
        with zipfile.ZipFile(path, "w") as zf:
            entry = {"group": "UCH", "protocol": "CAN", "projects": [], "address": "26", "ecuname": version, "autoidents": []}
            zf.writestr("db.json", json.dumps({version + ".json": entry}))
            zf.writestr("version.json", json.dumps({"version": version}))
            zf.writestr(version + ".json", json.dumps({"ecuname": version, "devices": [], "requests": [], "data": {}}))
    monkeypatch.chdir(tmp_path / "current")
    return tmp_path


def names():
    return sorted(target.name for target in EcuDatabase().targets)


def test_default_database(folders):
    options.set_database_path("")
    assert names() == ["current", "v1"]
    assert (getZipVersion(), getXmlVersion()) == ("v1", "current")


def test_zip_file(folders):
    options.set_database_path(findDatabase(str(folders / "other.zip")))
    assert names() == ["v2"]
    assert (getZipVersion(), getXmlVersion()) == ("v2", None)
    # As it is opened by the list of ECUs, and by a plugin
    assert EcuFile(options.ecus_dir + "v2.json", True).ecuname == "v2"
    assert EcuFile("v2", True).ecuname == "v2"


@pytest.mark.parametrize("chosen", ["", "ecus"])
def test_folder(folders, chosen):
    path = findDatabase(str(folders / "my ddt2000 [x]" / chosen))
    assert path == str(folders / "my ddt2000 [x]")
    options.set_database_path(path)
    assert names() == ["chosen"]
    assert (getZipVersion(), getXmlVersion()) == (None, "chosen")
    assert (folders / "my ddt2000 [x]" / "graphics" / "a.gif").samefile(options.graphics_dir + "a.gif")


def test_folder_with_a_zip_file(folders):
    (folders / "zip").mkdir()
    (folders / "other.zip").rename(folders / "zip" / "ecu.zip")
    assert findDatabase(str(folders / "zip")) == str(folders / "zip" / "ecu.zip")


def test_path_without_database(folders):
    (folders / "empty").mkdir()
    (folders / "text.zip").write_text("text")
    with zipfile.ZipFile(folders / "photos.zip", "w") as zf:
        zf.writestr("photo.jpg", "")
    for name in ("empty", "text.zip", "photos.zip", "missing", "missing.zip"):
        assert findDatabase(str(folders / name)) is None


def test_missing_database_is_not_replaced_by_another_one(folders):
    for name in ("missing", "missing.zip"):
        options.set_database_path(str(folders / name))
        assert names() == []


def test_zip_a_folder(folders, mocker):
    convert = mocker.patch("ddt4all.core.parameters.helpers.convertEcuXML", return_value=("{}", "{}", {}))
    zipConvertXML(str(folders / "new.zip"), "v3", str(folders / "my ddt2000 [x]"))
    assert convert.call_count == 1
    with zipfile.ZipFile(folders / "new.zip") as zf:
        assert sorted(zf.namelist()) == [
            "chosen.json", "chosen.json.layout", "db.json", "graphics/a.gif", "version.json"]


@pytest.mark.parametrize("running", [False, True])
def test_choice_in_the_options(folders, qapp, mocker, monkeypatch, running):
    import ddt4all.ui.main_window.main_window_options as dialogs
    monkeypatch.setattr(options, "main_window", object() if running else None)
    save = mocker.patch.object(options, "save_config")
    box = mocker.patch.object(dialogs.widgets, "QMessageBox")
    mocker.patch.object(dialogs.MainWindowOptions, "rescan_ports")
    options.configuration["database_path"] = ""
    options.set_database_path("")
    dialog = dialogs.MainWindowOptions(qapp)
    dialog.timer.stop()
    assert "v1" in dialog.windowTitle()

    dialog.set_database(str(folders / "missing.zip"))
    box.warning.assert_called_once()
    save.assert_not_called()

    path = str(folders / "other.zip")
    dialog.set_database(path)
    assert (options.configuration["database_path"], dialog.databaseinput.text()) == (path, path)
    save.assert_called_once()
    # A database which is already loaded is used until the next start
    assert box.information.called is running
    assert ("v2" in dialog.windowTitle()) is not running
    assert options.zip_file == ("ecu.zip" if running else path)
    dialog.set_database("")
    assert options.configuration["database_path"] == ""
