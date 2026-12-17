# Protocols:
# KWP2000 FastInit MonoPoint            ?ATSP 5?
# KWP2000 FastInit MultiPoint           ?ATSP 5?
# KWP2000 Init 5 Baud Type I and II     ?ATSP 4?
# DiagOnCAN                             ATSP 6
# CAN Messaging (125 kbps CAN)          ?ATSP B?
# ISO8                                  ?ATSP 3?

def _normalize(value, ignore_case=False):
    """Strip surrounding whitespace and, if asked, fold letter casing."""
    value = value.strip()
    return value.casefold() if ignore_case else value


class EcuIdent:
    def __init__(self, diagversion, supplier, soft, version, name, group, href, protocol, projects, address,
                 zipped=False):
        self.diagversion = diagversion
        self.supplier = supplier
        self.soft = soft
        self.version = version
        self.name = name
        self.group = group
        self.projects = projects
        self.href = href
        self.addr = address
        # Address from the database: addr is overwritten once the ECU is identified
        self.db_addr = address
        if "CAN" in protocol.upper():
            self.protocol = 'CAN'
        elif "KWP" in protocol.upper():
            self.protocol = 'KWP2000'
        elif "ISO8" in protocol.upper():
            self.protocol = 'ISO8'
        # DOIP not have protocol
        elif "UNKNOWN" in protocol.upper():
            self.protocol = 'DOIP'
        else:
            # debug
            print("protocol: " + protocol + " not supported, ecu: " + name)
            self.protocol = 'UNKNOWN'
        self.hash = diagversion + supplier + soft + version
        self.zipped = zipped

    def hasAddress(self, addr):
        return str(self.db_addr).upper() == str(addr).upper()

    # ignore_case is opt-in: some database entries pointing to different files
    # differ only by casing, so callers must try the exact casing first.
    def checkWith(self, diagversion, supplier, soft, version, addr, ignore_case=False):
        if self.diagversion == "":
            return
        supplier_strip = _normalize(self.supplier, ignore_case)
        soft_strip = _normalize(self.soft, ignore_case)
        version_strip = _normalize(self.version, ignore_case)
        if int("0x" + self.diagversion, 16) != int("0x" + diagversion, 16):
            return False
        if supplier_strip != _normalize(supplier, ignore_case)[:len(supplier_strip)]:
            return False
        if soft_strip != _normalize(soft, ignore_case)[:len(soft_strip)]:
            return False
        if version_strip != _normalize(version, ignore_case)[:len(version_strip)]:
            return False

        return True

    # Everything must match but the version. check_addr=False is meant for DoIP,
    # whose logical addresses are not comparable with the database ones.
    def checkApproximate(self, diagversion, supplier, soft, addr, ignore_case=False, check_addr=True):
        if self.diagversion == "":
            return
        if check_addr and not self.hasAddress(addr):
            return False
        if int("0x" + self.diagversion, 16) != int("0x" + diagversion, 16):
            return False
        # FF bytes at the end are padding
        if _normalize(self.supplier.rstrip("\xff"), ignore_case) != _normalize(supplier.rstrip("\xff"), ignore_case):
            return False
        if _normalize(self.soft, ignore_case) != _normalize(soft, ignore_case):
            return False

        return True

    def dump(self):
        js = {}
        js['diagnostic_version'] = self.diagversion
        js['supplier_code'] = self.supplier
        js['soft_version'] = self.soft
        js['version'] = self.version
        js['group'] = self.group
        js['projects'] = [p for p in self.projects]
        js['protocol'] = self.protocol
        js['address'] = self.addr
        return js