import argparse
import os

from ddt4all.core.ecu.ecu_database import getXmlVersion, getZipVersion
from ddt4all.core.parameters.helpers import (
    zipConvertXML,
    convertXML,
    dumpVehicles
)
import ddt4all.options as options

_ = options.translator('ddt4all')


def ask_zip_version() -> str:
    current = getZipVersion() or _("unknown")
    # Date of the XML database, used if the answer is empty
    default = getXmlVersion() or getZipVersion() or ""
    question = _("New version of the ECU database (current one: %s):") % current + " "
    if default:
        question += "[%s] " % default
    try:
        return input(question).strip() or default
    except EOFError:
        return ""


def ask_projects_version() -> str:
    # The vehicles go with the database in use
    default = getZipVersion() or getXmlVersion() or ""
    question = _("Version of the ECU database of these vehicles:") + " "
    if default:
        question += "[%s] " % default
    try:
        return input(question).strip() or default
    except EOFError:
        return ""


def cmd_parameters(args: argparse.Namespace) -> int:
    dbversion = (getattr(args, "zipversion", None) or "").strip()

    if args.zipconvert:
        dbversion = dbversion or ask_zip_version()
        if not dbversion:
            print(_("No version given, the database was not created"))
            return 1
        folder = options.configuration.get("database_path", "") or os.path.dirname(options.ecus_dir) or "."
        zipConvertXML(dbversion=dbversion, folder=folder)

    if args.convert:
        convertXML()

    if args.dumpprojects:
        dbversion = dbversion or ask_projects_version()
        if not dbversion:
            print(_("No version given, projects.json was not created"))
            return 1
        dumpVehicles(dbversion)
