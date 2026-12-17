from ddt4all.core.ecu.ecu_database import (
    EcuDatabase,
    doip_addressing
)
from ddt4all.core.ecu.ecu_ident import EcuIdent
from ddt4all.core.doip.doip_devices import DoIPDevice
from ddt4all.core.doip.doip_protocol_error import DoIPProtocolError
import ddt4all.core.elm.elm as elm
import ddt4all.options as options

_ = options.translator('ddt4all')

class EcuScanner:
    def __init__(self):
        self.totalecu = 0
        self.ecus = {}
        self.approximate_ecus = {}
        self.ecu_database = EcuDatabase()
        self.num_ecu_found = 0
        self.report_data = []
        self.qapp = None

    def getNumEcuDb(self):
        return self.ecu_database.numecu

    def getNumAddr(self):
        count = []
        for k in elm.dnat:
            if k not in count:
                count.append(k)
        for k in elm.dnat_ext:
            if k not in count:
                count.append(k)
        return len(count)

    def addTarget(self, target):
        self.ecus[target.name] = target

    def clear(self):
        self.totalecu = 0
        self.ecus = {}
        self.approximate_ecus = {}
        self.num_ecu_found = 0
        self.report_data = []

    def identify_old(self, addr, label, force=False):
        if not options.simulation_mode:
            if not options.elm.start_session_can('10C0'):
                return

        if options.simulation_mode and not force:
            # Give scanner something to eat...
            if addr == "04":
                can_response = "61 80 30 36 32 36 52 35 37 31 31 35 32 31 36 52 01 99 00 00 00 00 02 00 00 88"
            if addr == "51":
                can_response = "61 80 82 00 45 15 05 08 32 31 33 21 11 31 39 09 00 09 06 02 05 01 0D 8D 39 00"
            elif addr == "7A":
                # Test approximate case
                can_response = "61 80 82 00 44 66 27 44 32 31 33 82 00 38 71 38 00 A7 75 00 56 05 02 01 00 00"
            else:
                can_response = "7F 80"
        else:
            can_response = options.elm.request(req='2180', positive='61', cache=False)

        self.check_ecu(can_response, label, addr, "CAN")

        # Return ECU to default session so it stops broadcasting and doesn't
        # corrupt the next diagnostic connection (e.g. opening a screen after scan).
        if not options.simulation_mode:
            try:
                options.elm.cmd('1081')
            except Exception:
                pass

    def identify_from_frame(self, addr, can_response):
        self.check_ecu(can_response, None, addr, "CAN")

    def check_ecu2(self, diagversion, supplier, soft, version, label, addr, protocol):
        global tgt
        approximate_ecu = []
        found_exact = False
        found_approximate = False
        if addr in self.ecu_database.addr_group_mapping:
            ecu_type = self.ecu_database.addr_group_mapping[addr]
        else:
            ecu_type = "UNKNOWN"

        # Exact casing first, then ignoring case: the vehicle and the database do
        # not always agree on casing ("LEAR" / "lear"), but some entries pointing
        # to different files differ only by casing, so exact casing must win.
        for ignore_case in (False, True):
            # Approximate matches with the exact casing win over the others
            collect_approximate = not found_approximate
            exact_target = None
            exact_num = 0
            for targetNum, target in enumerate(self.ecu_database.targets):
                target_protocol = target.protocol.upper()
                if protocol.upper() == "DOIP":
                    if target_protocol not in ("CAN", "DOIP"):
                        continue
                else:
                    if target_protocol == "CAN" and protocol != "CAN":
                        continue
                    if target_protocol.startswith("KWP") and protocol != "KWP":
                        continue

                if target.checkWith(diagversion, supplier, soft, version, addr, ignore_case):
                    # The same identifiers can be shared by ECUs at different
                    # addresses (UDM / UDM_29b): prefer the scanned address, and
                    # only fall back on the first match found elsewhere.
                    same_addr = target.hasAddress(addr)
                    if exact_target is None or same_addr:
                        exact_target = target
                        exact_num = targetNum
                    if same_addr:
                        break
                elif collect_approximate and target.checkApproximate(
                        diagversion, supplier, soft, addr, ignore_case,
                        check_addr=protocol.upper() != "DOIP"):
                    approximate_ecu.append(target)
                    found_approximate = True

            if exact_target is not None:
                found_exact = True
                exact_target.addr = addr
                ecuname = "[ " + exact_target.group + " ] " + exact_target.name

                self.ecus[ecuname] = exact_target
                self.num_ecu_found += 1
                if label is not None:
                    label.setText(_("Found: ") + " %i ECU" % self.num_ecu_found)
                line = "<font color='green'>" + _("Identified ECU") + " [%s]@%s : %s DIAGVERSION [%s]" \
                                                                      "SUPPLIER [%s] SOFT [%s] VERSION [%s] {%i}</font>" \
                       % (ecu_type, addr, exact_target.href, diagversion, supplier, soft, version, exact_num)

                options.main_window.logview.append(line)
                break

        # Try to find the closest possible version of an ECU
        kept_ecu = None
        if not found_exact and found_approximate:
            min_delta_version = 0xFFFFFF
            for tgt in approximate_ecu:
                if protocol.upper() == "DOIP":
                    if tgt.protocol.upper() not in ("CAN", "DOIP"):
                        continue
                    ecu_protocol = protocol
                else:
                    ecu_protocol = 'CAN'
                    if tgt.protocol.startswith("KWP"):
                        ecu_protocol = "KWP"
                    # Shouldn't happen, but...
                    if tgt.protocol.startswith("ISO8"):
                        ecu_protocol = "KWP"
                if ecu_protocol != protocol:
                    continue

                # If version contains ASCII characters, I can do nothing for you...
                try:
                    int_version = int('0x' + version, 16)
                    int_tgt_version = int('0x' + tgt.version, 16)
                except ValueError:
                    continue

                delta = abs(int_tgt_version - int_version)
                if delta < min_delta_version:
                    min_delta_version = delta
                    kept_ecu = tgt

            if kept_ecu:
                kept_ecu.addr = addr
                self.approximate_ecus[kept_ecu.name] = kept_ecu
                self.num_ecu_found += 1
                if label is not None:
                    label.setText(_("Found: ") + " %i ECU" % self.num_ecu_found)

                text = _("Found ECU")
                text1 = _("(not perfect match)")
                # accessbbitity blue color for reason in window bad reader
                line = f"<font color='blue'>{text} {ecu_type} {text1} :" \
                       "%s DIAGVERSION [%s] SUPPLIER [%s] SOFT [%s] VERSION ECU [%s] approximate ECU file [%s]</font>" \
                       % (kept_ecu.name, diagversion, supplier, soft, version, kept_ecu.version)

                options.main_window.logview.append(line)

        # Also when the versions can't be compared (text): never hide an ECU that answered
        if not found_exact and kept_ecu is None:
            text = _("Found ECU")
            text1 = _("(no relevant ECU file found)")
            line = f"<font color='red'>{text} {ecu_type} {text1} :" \
                   "DIAGVERSION [%s] SUPPLIER [%s] SOFT [%s] VERSION [%s]</font>" \
                   % (diagversion, supplier, soft, version)

            options.main_window.logview.append(line)
        return found_exact or found_approximate

    def _close_uds_session(self):
        """Send ECU back to default session after scanning (prevents broadcast bleed)."""
        try:
            options.elm.cmd('1001')
        except Exception:
            pass

    def identify_new(self, addr, label):
        diagversion = ""
        supplier = ""
        soft_version = ''
        soft = ""
        can_response = ""

        # Check diag version
        if not options.simulation_mode:
            if not options.elm.start_session_can('1003'):
                # Bad response of SDS, no need check old method (10C0)
                return False
            # From here the ECU has a 1003 session open; close it before returning.

        if options.simulation_mode:
            # Give scanner something to eat...
            if addr == '26':
                can_response = "62 F1 A0 08"
            elif addr == '13':
                can_response = "62 F1 A0 0D"
            elif addr == '26':
                can_response = "62 F1 A0 08"
            elif addr == '62':
                can_response = "62 F1 A0 04"
            elif addr == '01':
                can_response = "62 F1 A0 04"
            elif addr == '04':
                can_response = "62 F1 A0 04"
        else:
            can_response = options.elm.request(req='22F1A0', positive='', cache=False)
            if 'WRONG' in can_response:
                self._close_uds_session()
                return False

        # Check diagversion
        value_diag = can_response.replace(' ', '')[6:8]
        
        try:
            diagversion = str(int(value_diag, 16))
        except ValueError:
            # 22F1A0 refused ("NR: ...") or empty: this ECU may only answer the old method (2180)
            self._close_uds_session()
            return False

        # Check supplier ident
        if options.simulation_mode:
            # Give scanner something to eat...
            if addr == '26':
                can_response = "62 F1 8A 43 4F 4E 54 49 4E 45 4E 54 41 4C 20 41 55 54 4F 4D 4F 54 49 56 45 20 20 20 20 " \
                               "20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 " \
                               "20 20 20 20 20 20 20 20 20"
            elif addr == '13':
                can_response = "62 F1 8A 43 41 50"
            elif addr == '26':
                can_response = "62 F1 8A 43 4F 4E 54 49 4E 45 4E 54 41 4C 20 41 55 54 4F 4D 4F 54 49 56 45 20 20 20 20" \
                               "20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20" \
                               "20 20 20 20 20 20 20 20 20 FF FF"
            elif addr == '62':
                can_response = "62 F1 8A 41 46 4B"
            elif addr == '01':
                can_response = "62 F1 8A 43 41 53"
            elif addr == '04':
                can_response = "62 F1 8A 56 69 73 74 65 6F 6E 5F 4E 61 6D 65 73 74 6F 76 6F 5F 30 39 36 20 20 20 20" \
                               "20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20" \
                               "20 20 20 20 20 20 20 20 20 20 20 20 20"
        else:
            can_response = options.elm.request(req='22F18A', positive='', cache=False)      
            if not can_response:
                self._close_uds_session()
                return False
            resp = can_response.upper().replace(" ", "")
            if 'WRONG' in can_response.upper() or resp.startswith("7F"):
                self._close_uds_session()
                return False
            clean = "".join(ch for ch in resp if ch in "0123456789ABCDEF")
            if len(clean) < 12:
                self._close_uds_session()
                return False
        try:
            # Whole field (64 bytes), one character per byte as in the database: some
            # suppliers contain or are padded with DE / FF bytes, which are not valid UTF-8
            supplier = bytes.fromhex(can_response.replace(' ', '')[6:]).decode("latin-1")
        except ValueError:
            self._close_uds_session()
            return False

        # Check soft number
        if options.simulation_mode:
            # Give scanner something to eat...
            if addr == '26':
                can_response = "62 F1 94 31 34 32 36 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 " \
                               "20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 " \
                               "20 20 20 20 20 20 20 20 20"
            elif addr == '13':
                can_response = "62 F1 94 32 32"
            elif addr == '26':
                can_response = "62 F1 94 31 34 32 36 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 " \
                               "20 20 20 20 20 FF FF FF FF FF FF"
            elif addr == '62':
                can_response = "62 F1 94 31 30 30 30 30 30 30 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 " \
                               "20 20 20 20 20 FF FF FF FF FF FF"
            elif addr == '01':
                can_response = "62 F1 94 4E 33 32 52 41 46 30 30 30 31 31 00 00 00 00 00 00"
            elif addr == '04':
                can_response = "62 F1 94 56 30 36 30 32 F1 94 56 30 36"
        else:
            can_response = options.elm.request(req='22F194', positive='', cache=False)
            if 'WRONG' in can_response:
                self._close_uds_session()
                return False

        try:
            soft = bytes.fromhex(can_response.replace(' ', '')[6:]).rstrip(b'\x00\xff ').decode("utf8", "ignore")
        except ValueError:
            # Negative response ("NR: ...") or corrupted frame
            self._close_uds_session()
            return False
        # Check soft version
        if options.simulation_mode:
            # Give scanner something to eat...
            if addr == '26':
                can_response = "62 F1 95 31 30 30 30 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 " \
                               "20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 20 " \
                               "20 20 20 20 20 20 20 20 20"
            elif addr == '13':
                can_response = "62 F1 95 31 38 35 39 30 FF FF FF FF FF"
            elif addr == '26':
                can_response = "62 F1 95 46 30 37 2F 34 6F 00 00 00 03"
            elif addr == '62':
                can_response = "62 F1 95 30 35 30 31 30 30 30 32 31 37 30 30 FF FF FF FF FF"
            elif addr == '01':
                can_response = "62 F1 95 46 30 37 2F 34 6F 00 00 00 03"
            elif addr == '04':
                can_response = "62 F1 95 56 30 36 30 32 F1 95 56 30 36"
        else:
            can_response = options.elm.request(req='22F195', positive='', cache=False)
            if 'WRONG' in can_response:
                self._close_uds_session()
                return False

        # Keep the whole version (it can exceed 16 characters), without its 00/FF/space padding
        try:
            soft_version = bytes.fromhex(can_response.replace(' ', '')[6:]).rstrip(b'\x00\xff ').decode("utf8", "ignore")
        except ValueError:
            # Negative response ("NR: ...") or corrupted frame
            self._close_uds_session()
            return False
        self.check_ecu2(diagversion, supplier, soft, soft_version, label, addr, "CAN")
        # Close the 1003 session before moving to the next ECU
        self._close_uds_session()
        return True

    def scan(self, progress=None, label=None, vehiclefilter=None, canline=0):
        i = 0
        if not options.simulation_mode:
            # Use integrated DeviceManager for enhanced features
            if hasattr(options, 'elm') and options.elm:
                # Initialize device with enhanced features using selected adapter type
                device_type = options.elm.adapter_type
                elm.DeviceManager.initialize_device(options.elm, device_type)

            options.elm.init_can()

        project_can_addresses = []
        if vehiclefilter:
            if vehiclefilter in self.ecu_database.vehiclemap:
                for proto, addr in self.ecu_database.vehiclemap[vehiclefilter]:
                    if proto == u"CAN" and addr not in project_can_addresses:
                        project_can_addresses.append(addr)
        else:
            project_can_addresses = self.ecu_database.available_addr_can

        if len(project_can_addresses) == 0:
            return

        if progress:
            progress.setRange(0, len(project_can_addresses))
            progress.setValue(0)

        # Only scan available ecu addresses
        for addr in list(set(project_can_addresses)):
            i += 1
            if progress:
                progress.setValue(i)
                self.qapp.processEvents()

            # Don't want to scan NON ISO-TP
            if addr == '00' or addr == 'FF':
                continue

            if not elm.addr_exist(addr):
                print(_("Warning, address") + " " + addr + " " + _("is not mapped"))
                continue

            text = _("Scanning address: ")
            try:
                # Try long name first
                print(("%(text)s%(addr)s ECU: %(name)s") % {"text": text, "addr": addr.ljust(35), "name": self.ecu_database.addr_group_mapping_long[addr]})
            except KeyError:
                # If not, short name
                print(("%(text)s%(addr)s ECU: %(name)s") % {"text": text, "addr": addr.ljust(35), "name": self.ecu_database.addr_group_mapping[addr]})

            if not options.simulation_mode:
                options.elm.init_can()
                options.elm.set_can_addr(addr, {'ecuname': 'SCAN'}, canline)

            # Avoid to waste time, try new method : not working -> try old
            if not self.identify_new(addr, label):
                self.identify_old(addr, label)

        if not options.simulation_mode:
            options.elm.close_protocol()

    def scan_kwp(self, progress=None, label=None, vehiclefilter=None):
        if options.simulation_mode:
            # Test data..
            # diagversion, supplier, soft, version, name, group, href, protocol, projects, address):
            self.ecus["S2000_Atmo__SoftA3"] = EcuIdent("004", "213", "00A5", "8300", "UCH", "GRP",
                                                        "S2000_Atmo___SoftA3.json",
                                                        "KWP2000 FastInit MonoPoint", [], "7A")
        else:
            # Use integrated DeviceManager for enhanced features
            if hasattr(options, 'elm') and options.elm:
                # Initialize device with enhanced features using selected adapter type
                device_type = options.elm.adapter_type
                elm.DeviceManager.initialize_device(options.elm, device_type)

            options.elm.init_iso()

        project_kwp_addresses = []
        if vehiclefilter:
            if vehiclefilter in self.ecu_database.vehiclemap:
                for proto, addr in self.ecu_database.vehiclemap[vehiclefilter]:
                    if proto == u"KWP2000" and addr not in project_kwp_addresses:
                        project_kwp_addresses.append(addr)
        else:
            project_kwp_addresses = self.ecu_database.available_addr_kwp

        if len(project_kwp_addresses) == 0:
            return

        i = 0
        if progress:
            progress.setRange(0, len(project_kwp_addresses))
            progress.setValue(0)

        for addr in project_kwp_addresses:
            i += 1
            if progress:
                progress.setValue(i)
                self.qapp.processEvents()

            text = _("Scanning address: ")
            try:
                # Try long name first
                print(("%(text)s%(addr)s ECU: %(name)s") % {"text": text, "addr": addr.ljust(35), "name": self.ecu_database.addr_group_mapping_long[addr]})
            except KeyError:
                # If not, short name
                print(("%(text)s%(addr)s ECU: %(name)s") % {"text": text, "addr": addr.ljust(35), "name": self.ecu_database.addr_group_mapping[addr]})

            if not options.simulation_mode:
                options.opt_si = True
                if not options.elm.set_iso_addr(addr,
                                                {'idTx': '', 'idRx': '',
                                                 'ecuname': 'SCAN',
                                                 'protocol': "KWP2000"}):
                    continue
                options.elm.start_session_iso('10C0')
                can_response = options.elm.request(req='2180', positive='61', cache=False)
            else:
                # Send some data collected during my tests
                if addr == "02":
                    can_response = "61 80 77 00 31 38 31 04 41 42 45 E3 17 03 00 38 00 07 00 00 00 00 09 11 12 00"
                elif addr == "7A":
                    can_response = "61 80 82 00 23 66 18 14 30 33 37 82 00 08 53 86 00 CB A4 00 70 06 3C 02 B1 A4"
                elif addr == "26":
                    can_response = "61 80 82 00 03 27 76 00 32 31 33 11 01 10 30 08 00 66 00 00 00 41 06 01 F1 38"
                else:
                    continue

            self.check_ecu(can_response, label, addr, "KWP")
        if not options.simulation_mode:
            options.elm.close_protocol()

    def check_ecu(self, can_response, label, addr, protocol):
        if not can_response:
            print(_("# check_ecu: empty response for addr %(addr)s protocol %(protocol)s" % {"addr": addr, "protocol": protocol}))
            return

        try:
            # check response before uses...
            raw_response = str(can_response).strip()
            if not raw_response:
                # print(_("# check_ecu: empty response for addr %(addr)s protocol %(protocol)s" % {"addr": addr, "protocol": protocol}))
                return
            err_responses = ("ERROR", "UNABLE TO CONNECT", "NO DATA", "STOPPED", "?")
            if any(err in raw_response for err in err_responses):
                # print(_("# check_ecu: ELM communication error for addr %(addr)s protocol %(protocol)s: %(response)s" % {"addr": addr, "protocol": protocol,"response": raw_response}))
                return
            response = bytes.fromhex(str(can_response).replace(" ", ""))
        except ValueError as err:
            print(_("# check_ecu: invalid hex response for addr %(addr)s protocol %(protocol)s: %(err)s" % {"addr": addr, "protocol": protocol, "err": err}))
            return

        if len(response) < 15:
            if not options.simulation_mode:
                print(_("# check_ecu: response too short (%(bytes)d bytes) for addr %(addr)s protocol %(protocol)s" % {"bytes": len(response), "addr": addr, "protocol": protocol}))
            return

        if len(response) >= 20:
            diagversion = str(response[7])
            supplier = response[8:12].decode("utf-8", errors="ignore")
            soft = response[16:18].hex().upper()
            version = response[18:20].hex().upper()
        else:  # len(response) >= 15
            diagversion = str(response[2])
            supplier = response[3:7].decode("utf-8", errors="ignore")
            soft = response[7:11].hex().upper()
            version = response[11:15].hex().upper()

        self.check_ecu2(diagversion, supplier, soft, version, label, addr, protocol)

    def scan_doip(self, progress=None, label=None, vehiclefilter=None):
        """Discover DoIP entities and identify their ECU logical addresses."""
        if not options.configuration.get('doip_scan', False):
            return

        project_doip_addresses = []
        if vehiclefilter:
            for proto, addr in self.ecu_database.vehiclemap.get(vehiclefilter.upper(), []):
                if proto.upper() == "DOIP":
                    project_doip_addresses.append(str(addr))
            if not project_doip_addresses:
                project_doip_addresses.extend(str(addr) for addr in doip_addressing)
        project_doip_addresses.extend(
            str(addr) for addr in self.ecu_database.available_addr_doip
        )
        if not vehiclefilter:
            project_doip_addresses.extend(str(addr) for addr in doip_addressing)
        project_doip_addresses = list(dict.fromkeys(project_doip_addresses))

        if not project_doip_addresses:
            print(_("No DoIP addresses available for scanning"))
            return

        doip_device = None
        owns_doip_device = False
        if not options.simulation_mode:
            active_device = options.elm
            if (
                getattr(active_device, "is_doip_device", False) is True
                and active_device.connectionStat()
            ):
                doip_device = active_device
            else:
                target_ip = options.configuration.get(
                    "doip_target_ip", getattr(options, "doip_target_ip", "192.168.0.12")
                )
                target_port = options.configuration.get(
                    "doip_target_port", getattr(options, "doip_target_port", 13400)
                )
                timeout = options.configuration.get(
                    "doip_timeout", getattr(options, "doip_timeout", 5)
                )
                doip_device = DoIPDevice(target_ip, target_port)
                doip_device.timeout = float(timeout)
                owns_doip_device = True
            self.current_doip_device = doip_device
            if owns_doip_device:
                print(_("Initializing DoIP connection to %(ip)s:%(port)s") % {
                    "ip": target_ip, "port": target_port
                })
                if not doip_device.connect():
                    print(_("DoIP connection failed: %s") % doip_device.last_error)
                    self.current_doip_device = None
                    return
                print(_("DoIP connection established: %(ip)s:%(port)s") % {
                    "ip": target_ip, "port": target_port
                })
            for vehicle in doip_device.vehicle_info:
                print(_("DoIP vehicle discovered: VIN=%(vin)s address=%(addr)04X") % {
                    "vin": vehicle["vin"],
                    "addr": vehicle["logical_address"],
                })

        if progress:
            progress.setRange(0, len(project_doip_addresses))
            progress.setValue(0)

        try:
            for index, addr in enumerate(project_doip_addresses, 1):
                if progress:
                    progress.setValue(index)
                    if self.qapp:
                        self.qapp.processEvents()

                if (
                    not options.simulation_mode
                    and not doip_device.connectionStat()
                ):
                    if not doip_device.connect():
                        print(_("DoIP reconnection failed: %s") % doip_device.last_error)
                        break

                ecu_name = self.ecu_database.addr_group_mapping_long.get(
                    addr,
                    self.ecu_database.addr_group_mapping.get(
                        addr, doip_addressing.get(addr, _("unmapped ECU"))
                    ),
                )
                print(_("Scanning DoIP address %(addr)s ECU: %(name)s") % {
                    "addr": addr, "name": ecu_name
                })

                if options.simulation_mode:
                    print(_("Simulation mode: DoIP address %s was not queried") % addr)
                    continue

                try:
                    doip_device.set_target_address(addr)
                except DoIPProtocolError as exc:
                    print(_("Skipping invalid DoIP address %(addr)s: %(error)s") % {
                        "addr": addr, "error": exc
                    })
                    continue

                try:
                    self._identify_doip_ecu(doip_device, addr, label)
                except (DoIPProtocolError, OSError) as exc:
                    print(_("DoIP scan failed at %(addr)s: %(error)s") % {
                        "addr": addr, "error": exc
                    })
        finally:
            if doip_device is not None and owns_doip_device:
                doip_device.disconnect()
            self.current_doip_device = None

    def _identify_doip_ecu(self, doip_device, addr, label):
        """Use ECU-reported identifiers, first UDS DIDs then the legacy 0x2180 record."""
        try:
            uds_session_open = doip_device.start_session_can("1003")
        except (DoIPProtocolError, OSError) as exc:
            print(_("Could not start DoIP UDS session at %(addr)s: %(error)s") % {
                "addr": addr, "error": exc
            })
            return

        if uds_session_open:
            try:
                diagnostic = self._read_doip_did(doip_device, "F1A0")
                supplier_data = self._read_doip_did(doip_device, "F18A")
                soft_data = self._read_doip_did(doip_device, "F194")
                version_data = self._read_doip_did(doip_device, "F195")
                if diagnostic and supplier_data and soft_data and version_data:
                    supplier = supplier_data.rstrip(b"\x00\xFF ").decode(
                        "utf-8", errors="ignore"
                    )
                    soft = soft_data.rstrip(b"\x00\xFF ").decode(
                        "utf-8", errors="ignore"
                    )
                    version = version_data.rstrip(b"\x00\xFF ").decode(
                        "utf-8", errors="ignore"
                    )
                    if supplier and soft and version:
                        identified = self.check_ecu2(
                            str(diagnostic[0]), supplier, soft, version,
                            label, str(addr), "DoIP"
                        )
                        if identified:
                            return
            except (DoIPProtocolError, OSError, ValueError) as exc:
                print(_("DoIP UDS identification failed at %(addr)s: %(error)s") % {
                    "addr": addr, "error": exc
                })
            finally:
                try:
                    doip_device.request("1001", cache=False)
                except (DoIPProtocolError, OSError) as exc:
                    print(_("Could not close DoIP diagnostic session at %(addr)s: %(error)s") % {
                        "addr": addr, "error": exc
                    })

        if not doip_device.connectionStat():
            return
        try:
            legacy_session_open = doip_device.start_session_can("10C0")
        except (DoIPProtocolError, OSError) as exc:
            print(_("Could not start DoIP legacy session at %(addr)s: %(error)s") % {
                "addr": addr, "error": exc
            })
            return
        if not legacy_session_open:
            return
        try:
            response = doip_device.request("2180", cache=False)
            if response:
                self.check_ecu(response, label, str(addr), "DoIP")
        except (DoIPProtocolError, OSError, ValueError) as exc:
            print(_("DoIP legacy identification failed at %(addr)s: %(error)s") % {
                "addr": addr, "error": exc
            })
        finally:
            try:
                doip_device.request("1081", cache=False)
            except (DoIPProtocolError, OSError) as exc:
                print(_("Could not close DoIP legacy session at %(addr)s: %(error)s") % {
                    "addr": addr, "error": exc
                })

    @staticmethod
    def _read_doip_did(doip_device, did):
        response = doip_device.request("22" + did, cache=False)
        try:
            response_data = bytes.fromhex(response)
        except ValueError:
            return b""
        if (
            len(response_data) < 3
            or response_data[0] != 0x62
            or response_data[1:3] != bytes.fromhex(did)
        ):
            return b""
        return response_data[3:]
