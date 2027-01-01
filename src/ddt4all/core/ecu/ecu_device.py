from ddt4all.core.ecu.utils import getChildNodesByName, getChildText, xmlToDict


class EcuDevice:
    def __init__(self, dev):
        self.dtc = 0
        self.dtctype = 0
        self.devicedata = {}
        self.name = ''
        self.mnemonic = ''
        self.obd = ''
        self.freezeframe = ''
        self.tests = []

        if isinstance(dev, dict):
            # Json data
            self.name = dev['name']
            self.dtctype = dev['dtctype']
            self.devicedata = dev['devicedata']
            self.dtc = dev['dtc']
            self.mnemonic = dev.get('mnemonic', '')
            self.obd = dev.get('obd', '')
            self.freezeframe = dev.get('freezeframe', '')
            self.tests = dev.get('tests', [])
        else:
            self.name = dev.getAttribute("Name")
            self.mnemonic = getChildText(dev, "Mnemonic")
            self.obd = dev.getAttribute("OBD")
            self.freezeframe = dev.getAttribute("FreezeFrame")
            self.tests = [xmlToDict(test) for test in getChildNodesByName(dev, "Test")]

            dtc = dev.getAttribute("DTC")
            if dtc:
                self.dtc = int(dtc)
            dtctype = dev.getAttribute("Type")
            if dtctype:
                self.dtctype = int(dtctype)

            devicedata = dev.getElementsByTagName("DeviceData")
            if devicedata:
                for data in devicedata:
                    name = data.getAttribute("Name")
                    failureflag = data.getAttribute("FailureFlag")
                    self.devicedata[name] = failureflag

    def dump(self):
        js = {}
        js['dtc'] = self.dtc
        js['dtctype'] = self.dtctype
        js['devicedata'] = self.devicedata
        js['name'] = self.name
        for key in ('mnemonic', 'obd', 'freezeframe', 'tests'):
            if getattr(self, key):
                js[key] = getattr(self, key)
        return js