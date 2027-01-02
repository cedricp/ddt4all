
import os
import re
import xml.dom.minidom
import zipfile

import json

from ddt4all.core.ecu.utils import (
    getChildNodesByName,
    xmlToDict,
)
from ddt4all.core.ecu.ecu_device import EcuDevice
from ddt4all.core.ecu.ecu_request import EcuRequest
from ddt4all.core.ecu.ecu_data import EcuData
from ddt4all.core.ecu.ecu_database import get_logical_address
import ddt4all.core.elm.elm as elm
import ddt4all.options as options

_ = options.translator('ddt4all')

def find_node(node, tag):
    """First node with this tag in a converted header, see EcuFile.header."""
    if node.get("tag") == tag:
        return node
    for child in node.get("children", []):
        found = find_node(child, tag)
        if found:
            return found
    return None


# Parts of the XML file with their own place in the JSON file, all the others go to "header"
CONVERTED_TAGS = ("AutoIdents", "Categories", "Datas", "Devices", "Requests")


class EcuFile:
    def __init__(self, data, isfile=False):
        self.requests = {}
        self.devices = {}
        self.data = {}
        self.endianness = ''
        self.ecu_protocol = ''
        self.ecu_send_id = "00"
        self.ecu_recv_id = "00"
        self.fastinit = False
        self.kw1 = ""
        self.kw2 = ""
        self.funcname = ""
        self.funcaddr = "00"
        self.ecuname = ""
        self.projects = []
        self.autoidents = []
        self.baudrate = 0
        # Everything else of the XML file (versions, K-line timings, DoIP addresses...)
        self.header = {}
        # Why connect_to_hardware() failed, when it is known
        self.connection_error = ""

        if not data:
            return

        if isfile:
            if not os.path.exists(data):
                xmlname = os.path.join(options.ecus_dir, data + ".xml")
                if options.xml_database and os.path.exists(xmlname):
                    data = xmlname

        if isfile and ".xml" not in data[-4:] and ".json" not in data[-5:]:
            xmlname = data + ".xml"
            if os.path.exists(xmlname):
                data = xmlname
            else:
                data += ".json"

        if isfile and '.json' in data:
            data2 = "./json/" + os.path.basename(data)
            jsdata = None
            if os.path.exists(data):
                jsfile = open(data, "r")
                jsdata = jsfile.read()
                jsfile.close()
            elif os.path.exists(data2):
                jsfile = open(data2, "r")
                jsdata = jsfile.read()
                jsfile.close()
            else:
                # Zipped json here
                if os.path.exists(options.zip_file):
                    zf = zipfile.ZipFile(options.zip_file, mode='r')
                    if data in zf.namelist():
                        jsdata = zf.read(data)
                    elif os.path.basename(data) in zf.namelist():
                        jsdata = zf.read(os.path.basename(data))
                    else:
                        print(_("Cannot find file "), data)
                        return

            if jsdata is None:
                return

            ecudict = json.loads(jsdata)

            if "obd" in ecudict:
                self.ecu_protocol = ecudict['obd']['protocol']
                if self.ecu_protocol == "CAN":
                    self.ecu_send_id = ecudict['obd']['send_id']
                    self.ecu_recv_id = ecudict['obd']['recv_id']
                    if 'baudrate' in ecudict['obd']:
                        self.baudrate = int(ecudict['obd']['baudrate'])
                if self.ecu_protocol == "KWP2000":
                    self.fastinit = ecudict['obd']['fastinit']
                self.funcaddr = ecudict['obd']['funcaddr']
                if 'funcname' in ecudict['obd']:
                    self.funcname = ecudict['obd']['funcname']
                if "kw1" in ecudict['obd']:
                    self.kw1 = ecudict['obd']['kw1']
                    self.kw2 = ecudict['obd']['kw2']

            if 'endian' in ecudict:
                self.endianness = ecudict['endian']

            if 'ecuname' in ecudict:
                self.ecuname = ecudict['ecuname']

            self.autoidents = ecudict.get('autoidents', [])
            self.header = ecudict.get('header', {})

            devices = ecudict['devices']
            for device in devices:
                ecu_dev = EcuDevice(device)
                self.devices[ecu_dev.name] = ecu_dev

            requests = ecudict['requests']
            for request in requests:
                ecu_req = EcuRequest(request, self)
                self.requests[ecu_req.name] = ecu_req

            datalist = ecudict['data']
            for k, v in datalist.items():
                self.data[k] = EcuData(v, k)
        else:
            if isfile:
                if not os.path.exists(data):
                    print(_("Cannot load ECU file"), data)
                    return
            # An already parsed document is accepted too
            xdom = data if isinstance(data, xml.dom.minidom.Document) else xml.dom.minidom.parse(data)
            self.xmldoc = xdom.documentElement

            if not self.xmldoc:
                print(_("XML not found"))
                return

            self.header = xmlToDict(self.xmldoc, CONVERTED_TAGS)

            target = getChildNodesByName(self.xmldoc, u"Target")

            if target:
                self.ecuname = target[0].getAttribute("Name")
                autoidents = getChildNodesByName(target[0], u"AutoIdents")
                if autoidents:
                    autoident = getChildNodesByName(autoidents[0], u"AutoIdent")
                    for ai in autoident:
                        autoident_dict = {}

                        autoident_dict['diagversion'] = ai.getAttribute("DiagVersion")
                        autoident_dict['supplier'] = ai.getAttribute("Supplier")
                        autoident_dict['soft'] = ai.getAttribute("Soft")
                        autoident_dict['version'] = ai.getAttribute("Version")
                        if ai.getAttribute("SoftNumber"):
                            autoident_dict['softnumber'] = ai.getAttribute("SoftNumber")
                        self.autoidents.append(autoident_dict)

                projects = getChildNodesByName(target[0], u"Projects")
                if projects:
                    for project in projects[0].childNodes:
                        if project.nodeType == project.ELEMENT_NODE:
                            self.projects.append(project.nodeName)

                functions = getChildNodesByName(target[0], u"Function")
                if functions:
                    self.funcaddr = hex(int(functions[0].getAttribute("Address")))[2:].upper().zfill(2)
                    self.funcname = functions[0].getAttribute("Name")

                can = getChildNodesByName(target[0], u"CAN")
                if can:
                    self.ecu_protocol = "CAN"
                    self.baudrate = int(can[0].getAttribute("BaudRate"))
                    send_ids = getChildNodesByName(can[0], "SendId")
                    if send_ids:
                        send_id = send_ids[0]
                        can_id = getChildNodesByName(send_id, "CANId")
                        if can_id:
                            self.ecu_send_id = hex(int(can_id[0].getAttribute("Value")))[2:].upper()

                    rcv_ids = getChildNodesByName(can[0], "ReceiveId")
                    if rcv_ids:
                        rcv_id = rcv_ids[0]
                        can_id = getChildNodesByName(rcv_id, "CANId")
                        if can_id:
                            self.ecu_recv_id = hex(int(can_id[0].getAttribute("Value")))[2:].upper()

                k = getChildNodesByName(target[0], u"K")
                if k:
                    kwp = getChildNodesByName(k[0], u"KWP")
                    iso8 = getChildNodesByName(k[0], u"ISO8")

                    if kwp:
                        kwp = kwp[0]
                        self.ecu_protocol = u"KWP2000"
                        fastinit = getChildNodesByName(kwp, u"FastInit")
                        if fastinit:
                            self.fastinit = True
                            KW1 = getChildNodesByName(fastinit[0], "KW1")
                            KW2 = getChildNodesByName(fastinit[0], "KW2")
                        else:
                            iso8 = getChildNodesByName(kwp, u"ISO8")
                            KW1 = getChildNodesByName(iso8[0], "KW1")
                            KW2 = getChildNodesByName(iso8[0], "KW2")

                        self.kw1 = hex(int(KW1[0].getAttribute("Value")))[2:].upper()
                        self.kw2 = hex(int(KW2[0].getAttribute("Value")))[2:].upper()

                    elif iso8:
                        self.fastinit = False
                        self.ecu_protocol = "ISO8"

                        self.kw1 = hex(
                            int(getChildNodesByName(iso8[0], "KW1")[0].getAttribute("Value")))[2:].upper()
                        self.kw2 = hex(
                            int(getChildNodesByName(iso8[0], "KW2")[0].getAttribute("Value")))[2:].upper()

            devices = self.xmldoc.getElementsByTagName("Device")
            for d in devices:
                ecu_dev = EcuDevice(d)
                self.devices[ecu_dev.name] = ecu_dev

            requests_tag = self.xmldoc.getElementsByTagName("Requests")

            if requests_tag:
                for request_tag in requests_tag:

                    endian_attr = request_tag.getAttribute("Endian")
                    if endian_attr:
                        self.endianness = endian_attr

                    requests = request_tag.getElementsByTagName("Request")
                    for f in requests:
                        ecu_req = EcuRequest(f, self)
                        self.requests[ecu_req.name] = ecu_req

                    data = self.xmldoc.getElementsByTagName("Data")
                    for f in data:
                        ecu_data = EcuData(f)
                        self.data[ecu_data.name] = ecu_data

        # Neither CAN nor K-line: the database has no protocol for the Ethernet ECUs
        if not self.ecu_protocol and self.funcaddr != "00":
            self.ecu_protocol = "DOIP"

    def database_protocol(self):
        return "" if self.ecu_protocol == "DOIP" else self.ecu_protocol

    def logical_address(self):
        """Address of this ECU over DoIP, None if it has none."""
        function = find_node(self.header, "Function") or {}
        return get_logical_address(
            self.ecu_protocol, self.funcaddr,
            function.get("attributes", {}).get("LogicalAddress"),
        )

    def kline_timing(self):
        """Times of the file, in milliseconds, which an adapter on the K-line must respect."""
        kline = find_node(self.header, "K") or {}
        timing = {}
        for name, tag, attribute in (("byteDelay", "InterByte", "Delay"),
                                     ("requestDelay", "ReplyToRequest", "Delay"),
                                     ("replyTimeout", "RequestToReply", "Timeout")):
            node = find_node(kline, tag) or {}
            try:
                timing[name] = int(node.get("attributes", {})[attribute])
            except (KeyError, ValueError):
                pass
        return timing

    def connect_kline(self, set_addr, ecu_conf):
        ecu_conf.update(self.kline_timing())
        if set_addr(self.funcaddr, ecu_conf):
            return True
        error = getattr(options.elm, "kline_error", "")
        self.connection_error = error if isinstance(error, str) else ""
        return False

    def get_request(self, name):
        if name in self.requests:
            return self.requests[name]
        for k, v in self.requests.items():
            if k.lower() == name.lower():
                return v
        return None

    def connect_to_hardware(self, canline=0):
        # Can
        ecuname = self.ecuname.encode('ascii', errors='ignore')
        short_addr = None
        # print("Connecting to ECU > " + self.ecu_protocol + " > " + ecuname )
        self.connection_error = ""
        doip = getattr(options.elm, "is_doip_device", False) is True
        if self.ecu_protocol.upper() == "DOIP" and not doip:
            if options.simulation_mode:
                return True
            self.connection_error = _("This ECU is on the Ethernet socket of the vehicle: select the DoIP adapter")
            return False
        if doip and self.ecu_protocol.upper() in ("CAN", "DOIP"):
            address = self.logical_address()
            options.elm.set_target_address(address)
            if address is None:
                self.connection_error = _("The selected vehicle has no DoIP address for this ECU")
                return False
            return options.elm.init_can()

        if self.ecu_protocol.upper() == 'CAN':
            if not options.simulation_mode:
                if len(self.ecu_send_id) == 8:
                    short_addr = elm.get_can_addr_ext(self.ecu_send_id)
                else:
                    short_addr = elm.get_can_addr(self.ecu_send_id)
                if short_addr is None:
                    print(
                        _("Cannot retrieve functionnal address of ECU") + " %s @ %s" % (self.ecuname, self.ecu_send_id))
                    return False
            ecu_conf = {'idTx': self.ecu_send_id, 'idRx': self.ecu_recv_id, 'ecuname': str(ecuname), 'protocol': 'CAN'}

            if not options.simulation_mode:
                # Preserve the ECU metadata's CAN baudrate hint so Auto mode can choose
                # the correct 250 kbit/s branch when the target bus is not 500 kbit/s.
                if self.baudrate == 250000:
                    ecu_conf['brp'] = "1"
                elif self.baudrate == 10400:
                    # 10400 is a K-line rate, not a CAN one: the bus speed is unknown here.
                    # Let set_can_addr() probe: 250K only if the ECU answers at 250K,
                    # otherwise 500K (see ELM.detect_can_speed).
                    ecu_conf['brp'] = "01"
                elif self.baudrate == 500000:
                    # R-Link 1 / Navigation-UCC-ITM and similar ECUs require 500 kbit/s.
                    # Setting brp to "0" avoids the 250 kbit/s default and allows the
                    # ELM to select the 500 kbit/s configuration.
                    ecu_conf['brp'] = "0"
                options.elm.init_can()
                options.elm.set_can_addr(short_addr, ecu_conf, canline)

        # KWP 2000 Handling
        elif self.ecu_protocol.upper() == 'KWP2000':
            ecu_conf = {'idTx': '', 'idRx': '', 'ecuname': str(ecuname), 'protocol': 'KWP2000'}
            options.opt_si = not self.fastinit
            if not options.simulation_mode:
                options.elm.init_iso()
                return self.connect_kline(options.elm.set_iso_addr, ecu_conf)

        # # ISO handling
        # elif self.ecu_protocol.upper() == 'ISO':
        #     ecu_conf = {'idTx': '', 'idRx': '', 'ecuname': str(ecuname), 'protocol': 'ISO'}
        #     if not options.simulation_mode:
        #         options.elm.init_iso()
        #         options.elm.set_iso_addr(self.funcaddr, ecu_conf)

        # ISO8 handling
        elif self.ecu_protocol.upper() == 'ISO8':
            ecu_conf = {'idTx': '', 'idRx': '', 'ecuname': str(ecuname), 'protocol': 'ISO8'}
            if not options.simulation_mode:
                options.elm.init_iso()
                return self.connect_kline(options.elm.set_iso8_addr, ecu_conf)

        else:
            return False

        return True

    def is_responding(self):
        """Check that the ECU really answers, after connect_to_hardware().

        On CAN and DoIP, connect_to_hardware() only configures the adapter, so a
        session request is sent here. Any answer, even a negative one, proves that
        the ECU is there. K-line already fails in connect_to_hardware().
        """
        if options.simulation_mode or self.ecu_protocol.upper() not in ('CAN', 'DOIP'):
            return True

        for _attempt in range(2):
            response = (options.elm.cmd("10C0") or "").replace(' ', '').upper()
            # send_can() reports a negative answer as "NR:<code>:<text>"
            if response.startswith(('50', '7F10', 'NR:')):
                return True
        return False

    def dump_idents(self):
        idents = {}
        idents["address"] = self.funcaddr
        idents["group"] = self.funcname
        idents["protocol"] = self.database_protocol()
        idents["projects"] = self.projects
        idents["ecuname"] = self.ecuname
        idents["autoidents"] = []

        for ai in self.autoidents:
            aidict = {"diagnostic_version": ai["diagversion"],
                      "supplier_code": ai["supplier"],
                      "soft_version": ai["soft"],
                      "version": ai["version"]}
            idents["autoidents"].append(aidict)

        return idents

    def dumpJson(self):
        js = {}
        js['autoidents'] = self.autoidents
        js['ecuname'] = self.ecuname
        if self.header:
            js['header'] = self.header
        js['obd'] = {}
        js['obd']['protocol'] = self.database_protocol()
        if self.ecu_protocol.upper() == "CAN":
            js['obd']['send_id'] = self.ecu_send_id
            js['obd']['recv_id'] = self.ecu_recv_id
            js['obd']['baudrate'] = self.baudrate
        if self.ecu_protocol.upper() == "KWP2000":
            js['obd']['fastinit'] = self.fastinit
        js['obd']['funcaddr'] = self.funcaddr
        js['obd']['funcname'] = self.funcname

        js['data'] = {}
        js['requests'] = []
        js['devices'] = []

        if self.kw1:
            js['obd']['kw1'] = self.kw1
        if self.kw2:
            js['obd']['kw2'] = self.kw2

        if self.endianness:
            js['endian'] = self.endianness

        for key, value in self.data.items():
            name, d = value.dump()
            js['data'][name] = d

        for key, value in self.requests.items():
            js['requests'].append(value.dump())

        for key, value in self.devices.items():
            js['devices'].append(value.dump())

        dump = json.dumps(js, indent=1)
        return re.sub('\n +', lambda match: '\n' + '\t' * int(len(match.group().strip('\n')) / 2), dump)
