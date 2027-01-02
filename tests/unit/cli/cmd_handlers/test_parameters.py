import pytest
import argparse
import os

from ddt4all.cli.cli_args_parser import build_parser
from ddt4all.cli.cmd_handlers.parameters import cmd_parameters

import ddt4all.options as options
_ = options.translator('ddt4all')


def test_cmd_parameters_no_flags_calls_nothing(mocker):
    mock_zip = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.zipConvertXML"
    )
    mock_convert = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.convertXML"
    )
    mock_dump = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.dumpVehicles"
    )

    args = argparse.Namespace(
        zipconvert=False,
        convert=False,
        dumpprojects=False,
    )

    result = cmd_parameters(args)

    assert result is None

    mock_zip.assert_not_called()
    mock_convert.assert_not_called()
    mock_dump.assert_not_called()


def test_cmd_parameters_zipconvert_only(mocker):
    mock_zip = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.zipConvertXML"
    )
    mock_convert = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.convertXML"
    )
    mock_dump = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.dumpVehicles"
    )

    args = argparse.Namespace(
        zipconvert=True,
        zipversion="v6",
        convert=False,
        dumpprojects=False,
    )

    cmd_parameters(args)

    expected_folder = options.configuration.get("database_path", "") or os.path.dirname(options.ecus_dir) or "."
    mock_zip.assert_called_once_with(dbversion="v6", folder=expected_folder)
    mock_convert.assert_not_called()
    mock_dump.assert_not_called()


def test_cmd_parameters_convert_only(mocker):
    mock_zip = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.zipConvertXML"
    )
    mock_convert = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.convertXML"
    )
    mock_dump = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.dumpVehicles"
    )

    args = argparse.Namespace(
        zipconvert=False,
        convert=True,
        dumpprojects=False,
    )

    cmd_parameters(args)

    mock_zip.assert_not_called()
    mock_convert.assert_called_once_with()
    mock_dump.assert_not_called()


def test_cmd_parameters_dumpprojects_only(mocker):
    mock_zip = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.zipConvertXML"
    )
    mock_convert = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.convertXML"
    )
    mock_dump = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.dumpVehicles"
    )

    args = argparse.Namespace(
        zipconvert=False,
        convert=False,
        dumpprojects=True,
        zipversion="v6",
    )

    cmd_parameters(args)

    mock_zip.assert_not_called()
    mock_convert.assert_not_called()
    mock_dump.assert_called_once_with("v6")


def test_cmd_parameters_all_flags(mocker):
    mock_zip = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.zipConvertXML"
    )
    mock_convert = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.convertXML"
    )
    mock_dump = mocker.patch(
        "ddt4all.cli.cmd_handlers.parameters.dumpVehicles"
    )

    args = argparse.Namespace(
        zipconvert=True,
        zipversion="v6",
        convert=True,
        dumpprojects=True,
    )

    cmd_parameters(args)

    expected_folder = options.configuration.get("database_path", "") or os.path.dirname(options.ecus_dir) or "."
    mock_zip.assert_called_once_with(dbversion="v6", folder=expected_folder)
    mock_convert.assert_called_once_with()
    mock_dump.assert_called_once_with("v6")


@pytest.mark.parametrize("answer, date, version", [
    (" v6 ", None, "v6"), ("", None, "v6"), (EOFError, None, None),
    ("v6", "2026-01-27", "v6"), ("", "2026-01-27", "2026-01-27"), (EOFError, "2026-01-27", None),
])
def test_cmd_parameters_zipconvert_asks_the_version(mocker, answer, date, version):
    mocker.patch("ddt4all.cli.cmd_handlers.parameters.getXmlVersion", return_value=date)
    mocker.patch("ddt4all.cli.cmd_handlers.parameters.getZipVersion", return_value="v6" if version else None)
    mock_zip = mocker.patch("ddt4all.cli.cmd_handlers.parameters.zipConvertXML")
    mocker.patch("builtins.input", side_effect=[answer])

    result = cmd_parameters(build_parser().parse_args(["parameters", "-z"]))

    if version is None:
        assert result == 1
        mock_zip.assert_not_called()
    else:
        expected_folder = options.configuration.get("database_path", "") or os.path.dirname(options.ecus_dir) or "."
        mock_zip.assert_called_once_with(dbversion=version, folder=expected_folder)


@pytest.mark.parametrize("answer, zipped, date, version", [
    ("", "v6", "2026-01-27", "v6"), ("", None, "2026-01-27", "2026-01-27"), ("v7", "v6", None, "v7"),
    ("", None, None, None), (EOFError, "v6", None, None),
])
def test_vehicles_have_the_version_of_the_database(mocker, answer, zipped, date, version):
    module = "ddt4all.cli.cmd_handlers.parameters."
    mocker.patch(module + "getZipVersion", return_value=zipped)
    mocker.patch(module + "getXmlVersion", return_value=date)
    mock_dump = mocker.patch(module + "dumpVehicles")
    mocker.patch("builtins.input", side_effect=[answer])

    result = cmd_parameters(build_parser().parse_args(["parameters", "-d"]))

    if version is None:
        assert result == 1
        mock_dump.assert_not_called()
    else:
        mock_dump.assert_called_once_with(version)


def test_version_is_asked_once_for_both(mocker):
    module = "ddt4all.cli.cmd_handlers.parameters."
    mock_zip = mocker.patch(module + "zipConvertXML")
    mock_dump = mocker.patch(module + "dumpVehicles")
    asked = mocker.patch("builtins.input", side_effect=["v7"])
    cmd_parameters(build_parser().parse_args(["parameters", "-z", "-d"]))
    assert asked.call_count == 1
    expected_folder = options.configuration.get("database_path", "") or os.path.dirname(options.ecus_dir) or "."
    mock_zip.assert_called_once_with(dbversion="v7", folder=expected_folder)
    mock_dump.assert_called_once_with("v7")
