import argparse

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
    default = getXmlVersion() or ""
    question = _("New version of the ECU database (current one: %s):") % current + " "
    if default:
        question += "[%s] " % default
    try:
        return input(question).strip() or default
    except EOFError:
        return ""


def cmd_parameters(args: argparse.Namespace) -> int:

    if args.zipconvert:
        dbversion = (getattr(args, "zipversion", None) or "").strip() or ask_zip_version()
        if not dbversion:
            print(_("No version given, the database was not created"))
            return 1
        zipConvertXML(dbversion=dbversion)

    if args.convert:
        convertXML()

    if args.dumpprojects:
        dumpVehicles()