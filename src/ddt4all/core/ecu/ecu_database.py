import glob
import os
import re
import xml.dom.minidom
import zipfile

import json

from ddt4all.core.ecu.ecu_ident import EcuIdent
import ddt4all.options as options

_ = options.translator('ddt4all')
addressing = {}
doip_addressing = {}
# Logical addresses (numbers) of the ECUs of the vehicle, by address, see get_logical_address()
logical_addressing = {"CAN": {}, "DOIP": {}}


def set_vehicle_addressing(vehicle):
    """Use the addresses of this vehicle of projects.json."""
    global addressing, doip_addressing
    addressing = vehicle["addressing"]
    doip_addressing = vehicle["DoIP"]
    # Not in the projects.json of the previous versions
    logical_addressing["CAN"] = vehicle.get("logical_can", {})
    logical_addressing["DOIP"] = vehicle.get("logical_doip", {})


def get_logical_address(protocol, address, file_address=None):
    """Address of an ECU over DoIP, None if it cannot be reached.

    `address` is the hexadecimal one of the database. An ECU on CAN is reached through the
    gateway of the vehicle, which only knows the address of the vehicle file. The ECU file
    often only repeats the one of the database: `file_address` is for the Ethernet ECUs, when
    the vehicle does not tell.
    """
    protocol = protocol.upper()
    logical = logical_addressing.get(protocol, {}).get(str(address).upper())
    if logical is None and protocol == "DOIP":
        try:
            logical = int(file_address or address, 16)
        except ValueError:
            return None
    return logical


ZIP_VERSION_FILE = "version.json"


def findDatabase(path):
    """Path for options.set_database_path() of a zip file or folder chosen by the user, None if it has no database."""
    if os.path.isdir(path):
        path = os.path.abspath(path)
        # DDT2000 also has an EcuList.xml, without any ECU, next to the "ecus" folder
        if os.path.exists(os.path.join(path, "ecus", "eculist.xml")):
            return path
        if os.path.basename(path).lower() == "ecus" and os.path.exists(os.path.join(path, "eculist.xml")):
            return os.path.dirname(path)
        path = os.path.join(path, "ecu.zip")
    try:
        with zipfile.ZipFile(path) as zf:
            zf.getinfo("db.json")
    except (KeyError, OSError, zipfile.BadZipFile):
        return None
    return os.path.abspath(path) if path.lower().endswith(".zip") else None


def getZipVersion(filename=None):
    """Version of a zipped database: None without a zip file, "" if it has no version.

    It has its own file in the archive: the released versions of DDT4ALL and EcuTweaker
    take every key of db.json for an ECU, and cannot open a db.json with a "version".
    """
    if filename is None:
        filename = options.zip_file
    if not os.path.exists(filename):
        return None
    try:
        with zipfile.ZipFile(filename, mode='r') as zf:
            return str(json.loads(zf.read(ZIP_VERSION_FILE))["version"])
    except (KeyError, TypeError, ValueError, OSError, zipfile.BadZipFile):
        return ""


def getXmlVersion(folder=None):
    """Version of the original XML database, the date of its eculist.xml (without the time).

    None without an eculist.xml, "" if it has no date.
    """
    if not folder and not options.xml_database:
        return None
    try:
        with open(os.path.join(folder or options.ecus_dir, "eculist.xml"), "rb") as f:
            # It is at the beginning, and the file is big
            header = f.read(4096)
    except OSError:
        return None
    date = re.search(rb"<Date>\s*([^<T\s]+)", header)
    return date.group(1).decode("utf-8", "replace") if date else ""


class EcuDatabase:

    def __init__(self, forceXML=False):
        global ecu_ident, protocol
        self.targets = []
        self.vehiclemap = {}
        self.numecu = 0
        # None if there is no ecu.zip, "" if it has no version
        self.zip_version = None
        # The same for eculist.xml, which is used along with ecu.zip if both are there
        self.xml_version = getXmlVersion()
        self.available_addr_kwp = []
        self.available_addr_can = []
        self.available_addr_doip = []
        self.addr_group_mapping_long = {}
        self.addr_group_mapping = {}

        for k, v in doip_addressing.items():
            # Unlike `addressing`, it gives the address (a number) of each name
            self.addr_group_mapping["%02X" % v] = k
            self.addr_group_mapping_long["%02X" % v] = k

        for k, v in addressing.items():
            self.addr_group_mapping[k] = v[0]
            self.addr_group_mapping_long[k] = v[1]

        xmlfile = options.ecus_dir + "/eculist.xml"

        jsonecu_files = glob.glob("./json/*.json.targets")
        for jsonecu_file in jsonecu_files:
            self.numecu += 1
            json_file = open(jsonecu_file)
            json_data = json_file.read()
            json_file.close()
            ecus_dict = json.loads(json_data)
            for ecu_dict in ecus_dict:
                href = jsonecu_file.replace(".targets", "")
                name = os.path.basename(href)
                jprotocol = ecu_dict['protocol'] or "DOIP"  # empty in the database
                # Fix typo bug
                diagversion = ""
                if 'diagnostic_version' in ecu_dict:
                    diagversion = ecu_dict['diagnostic_version']
                else:
                    diagversion = ecu_dict['diagnotic_version']

                addr = ecu_dict['address']

                if 'KWP' in jprotocol:
                    if addr not in self.available_addr_kwp:
                        self.available_addr_kwp.append(str(addr))
                elif 'CAN' in jprotocol:
                    if addr not in self.available_addr_can:
                        self.available_addr_can.append(str(addr))
                elif jprotocol == "DOIP" and str(addr) not in self.available_addr_doip:
                    self.available_addr_doip.append(str(addr))

                if str(addr) not in self.addr_group_mapping:
                    print(_("Adding group "), addr, ecu_dict['group'])
                    self.addr_group_mapping[str(addr)] = ecu_dict['group']

                ecu_ident = EcuIdent(
                    diagversion, ecu_dict['supplier_code'],
                    ecu_dict['soft_version'], ecu_dict['version'],
                    name, ecu_dict['group'], href, jprotocol,
                    ecu_dict['projects'], addr,
                )

                for proj in ecu_dict['projects']:
                    self.addVehicleMapEntry(proj, jprotocol, addr)

                self.targets.append(ecu_ident)

        if os.path.exists(options.zip_file) and not forceXML:
            zf = zipfile.ZipFile(options.zip_file, mode='r')
            try:
                jsdb = zf.read("db.json")
            except:
                print(_("Malformed ecu.zip file."))
                return

            dbdict = json.loads(jsdb)
            self.zip_version = getZipVersion() or str(dbdict.get("version", ""))
            for href, targetv in dbdict.items():
                if not isinstance(targetv, dict):
                    # Not an ECU
                    continue
                self.numecu += 1
                ecugroup = targetv['group']
                ecuprotocol = targetv['protocol'] or "DOIP"  # empty in the database
                ecuprojects = targetv['projects']
                ecuaddress = targetv['address']
                ecuname = targetv['ecuname']

                if 'KWP' in ecuprotocol:
                    if ecuaddress not in self.available_addr_kwp:
                        self.available_addr_kwp.append(str(ecuaddress))
                elif 'CAN' in ecuprotocol:
                    if ecuaddress not in self.available_addr_can:
                        self.available_addr_can.append(str(ecuaddress))
                elif ecuprotocol == "DOIP" and str(ecuaddress) not in self.available_addr_doip:
                    self.available_addr_doip.append(str(ecuaddress))

                if str(ecuaddress) not in self.addr_group_mapping:
                    self.addr_group_mapping[ecuaddress] = targetv['group']

                if len(targetv['autoidents']) == 0:
                    ecu_ident = EcuIdent(
                        "", "", "", "", ecuname, ecugroup, href, ecuprotocol,
                        ecuprojects, ecuaddress, True,
                    )
                    self.targets.append(ecu_ident)
                else:
                    for target in targetv['autoidents']:
                        ecu_ident = EcuIdent(
                            target['diagnostic_version'], target['supplier_code'],
                            target['soft_version'], target['version'],
                            ecuname, ecugroup, href, ecuprotocol,
                            ecuprojects, ecuaddress, True,
                        )

                        self.targets.append(ecu_ident)

                for proj in ecuprojects:
                    self.addVehicleMapEntry(proj, ecuprotocol, ecuaddress)

        if options.xml_database and os.path.exists(xmlfile):
            xdom = xml.dom.minidom.parse(xmlfile)
            self.xmldoc = xdom.documentElement

            if not self.xmldoc:
                print(_("Unable to find eculist"))
                return

            functions = self.xmldoc.getElementsByTagName("Function")
            for function in functions:
                targets = function.getElementsByTagName("Target")
                address = function.getAttribute("Address")
                address = hex(int(address))[2:].zfill(2).upper()

                for target in targets:
                    self.numecu += 1
                    # The original eculist.xml only gives the name of the function
                    group = target.getAttribute("group") or function.getAttribute("Name")
                    href = target.getAttribute("href")
                    name = target.getAttribute("Name")
                    protnode = target.getElementsByTagName("Protocol")
                    if protnode:
                        protocol = protnode[0].firstChild.nodeValue

                    if len(group) and (str(address) not in self.addr_group_mapping):
                        self.addr_group_mapping[str(address)] = group

                    if 'CAN' in protocol.upper():
                        if address not in self.available_addr_can:
                            self.available_addr_can.append(str(address))
                    elif 'KWP' in protocol.upper():
                        if address not in self.available_addr_kwp:
                            self.available_addr_kwp.append(str(address))
                    elif 'UNKNOWN' in protocol.upper():  # DoIP, see EcuIdent
                        if address not in self.available_addr_doip:
                            self.available_addr_doip.append(str(address))

                    autoidents = target.getElementsByTagName("AutoIdents")
                    projectselems = target.getElementsByTagName("Projects")
                    projects = []
                    if projectselems:
                        for c in projectselems[0].childNodes:
                            if c.nodeType == c.ELEMENT_NODE:
                                projects.append(c.nodeName)
                    for autoident in autoidents:
                        if len(autoident.getElementsByTagName("AutoIdent")) == 0:
                            ecu_ident = EcuIdent(
                                "00", "??????", "0000", "0000", name, group,
                                href, protocol, projects, address,
                            )
                            self.targets.append(ecu_ident)
                        for ai in autoident.getElementsByTagName("AutoIdent"):
                            diagversion = ai.getAttribute("DiagVersion")
                            supplier = ai.getAttribute("Supplier")
                            soft = ai.getAttribute("Soft")
                            version = ai.getAttribute("Version")
                            ecu_ident = EcuIdent(
                                diagversion, supplier, soft, version, name,
                                group, href, protocol, projects, address,
                            )
                            self.targets.append(ecu_ident)

                    if projectselems:
                        for project in projectselems[0].childNodes:
                            if project.nodeType == project.ELEMENT_NODE:
                                self.addVehicleMapEntry(
                                    project.nodeName, ecu_ident.protocol, address
                                )

    def addVehicleMapEntry(self, project, protocol, addr):
        project = str(project).upper()
        if not project:
            return

        entry = (protocol, addr)
        if project not in self.vehiclemap:
            self.vehiclemap[project] = []
        if entry not in self.vehiclemap[project]:
            self.vehiclemap[project].append(entry)

    def getTarget(self, name):
        for t in self.targets:
            if t.name == name:
                return t
        return None

    def getTargets(self, name):
        tgt = []
        for t in self.targets:
            if t.name == name:
                tgt.append(t)
        return tgt

    def getTargetsByHref(self, href):
        tgt = []
        for t in self.targets:
            if t.href == href:
                tgt.append(t)
        return tgt

    def dump(self):
        js = []
        for t in self.targets:
            if t.protocol == 'CAN' or t.protocol == 'KWP2000' or 'ISO8' == t.protocol:
                js.append(t.dump())
        return json.dumps(js, indent=1)
