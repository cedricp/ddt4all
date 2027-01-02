from ddt4all.core.ecu.data_item import DataItem
from ddt4all.core.ecu.utils import getChildNodesByName, getChildText
import ddt4all.options as options

_ = options.translator('ddt4all')

def add_dataitem(dataitems, item):
    """Add an item of an XML file, the last position wins if the data is there twice."""
    previous = dataitems.get(item.name)
    if previous is not None:
        position = previous.dump()
        item.others = position.pop('others', []) + [position]
    dataitems[item.name] = item


class EcuRequest:
    def __init__(self, data, ecu_file):
        self.minbytes = 0
        self.shiftbytescount = 0
        self.replybytes = ''
        self.manualsend = False
        self.sentbytes = ''
        self.dataitems = {}
        self.sendbyte_dataitems = {}
        self.name = ''
        self.comment = ''
        self.maintainability = False
        self.variablelength = False
        self.blob = False
        self.ecu_file = ecu_file
        # StartDiagSession requirements
        # Seems relatively useless...
        self.sds = {'nosds': True,
                    'plant': True,
                    'aftersales': True,
                    'engineering': True,
                    'supplier': True}

        if isinstance(data, dict):
            if 'minbytes' in data:
                self.minbytes = data['minbytes']
            if 'shiftbytescount' in data:
                self.shiftbytescount = data['shiftbytescount']
            if 'replybytes' in data:
                self.replybytes = data['replybytes']
            if 'manualsend' in data:
                self.manualsend = data['manualsend']
            if 'sentbytes' in data:
                self.sentbytes = data['sentbytes']

            self.name = data['name']
            self.comment = data.get('comment', '')
            self.maintainability = data.get('maintainability', False)
            self.variablelength = data.get('variablelength', False)
            self.blob = data.get('blob', False)
            if 'deny_sds' in data:
                if 'nosds' in data['deny_sds']:
                    self.sds['nosds'] = False
                if 'plant' in data['deny_sds']:
                    self.sds['plant'] = False
                if 'aftersales' in data['deny_sds']:
                    self.sds['aftersales'] = False
                if 'engineering' in data['deny_sds']:
                    self.sds['engineering'] = False
                if 'supplier' in data['deny_sds']:
                    self.sds['supplier'] = False

            if 'sendbyte_dataitems' in data:
                sbdi = data['sendbyte_dataitems']
                for k, v in sbdi.items():
                    di = DataItem(v, self.ecu_file.endianness, k)
                    self.sendbyte_dataitems[k] = di

            if 'receivebyte_dataitems' in data:
                rbdi = data['receivebyte_dataitems']
                for k, v in rbdi.items():
                    di = DataItem(v, self.ecu_file.endianness, k)
                    self.dataitems[k] = di

        elif isinstance(data, str):
            # Create a blank, new one
            self.name = data
        else:
            self.xmldoc = data
            self.name = self.xmldoc.getAttribute("Name")
            self.comment = getChildText(self.xmldoc, "Comment")
            self.maintainability = bool(getChildNodesByName(self.xmldoc, "DossierMaintenabilite"))
            self.variablelength = bool(self.xmldoc.getElementsByTagName("VariableLength"))
            self.blob = bool(getChildNodesByName(self.xmldoc, "Blob"))

            accessdata = self.xmldoc.getElementsByTagName("DenyAccess").item(0)
            if accessdata:
                for accessdatachild in accessdata.childNodes:
                    if accessdatachild.nodeName == "NoSDS":
                        self.sds['nosds'] = False
                    elif accessdatachild.nodeName == "Plant":
                        self.sds['plant'] = False
                    elif accessdatachild.nodeName == "AfterSales":
                        self.sds['aftersales'] = False
                    elif accessdatachild.nodeName == "Engineering":
                        self.sds['engineering'] = False
                    elif accessdatachild.nodeName == "Supplier":
                        self.sds['supplier'] = False

            manualsenddata = self.xmldoc.getElementsByTagName("ManuelSend").item(0)
            if manualsenddata:
                self.manualsend = True

            shiftbytescount = self.xmldoc.getElementsByTagName("ShiftBytesCount")
            if shiftbytescount:
                self.shiftbytescount = int(shiftbytescount.item(0).firstChild.nodeValue)

            replybytes = self.xmldoc.getElementsByTagName("ReplyBytes")
            if replybytes:
                self.replybytes = replybytes.item(0).firstChild.nodeValue

            receiveddata = self.xmldoc.getElementsByTagName("Received").item(0)
            if receiveddata:
                minbytes = receiveddata.getAttribute("MinBytes")
                if minbytes:
                    self.minbytes = int(minbytes)

                dataitems = receiveddata.getElementsByTagName("DataItem")
                if dataitems:
                    for dataitem in dataitems:
                        di = DataItem(dataitem, self.ecu_file.endianness)
                        add_dataitem(self.dataitems, di)

            sentdata = self.xmldoc.getElementsByTagName("Sent")
            if sentdata:
                sent = sentdata.item(0)
                sentbytesdata = sent.getElementsByTagName("SentBytes")
                if sentbytesdata:
                    if sentbytesdata.item(0).firstChild:
                        self.sentbytes = sentbytesdata.item(0).firstChild.nodeValue

                dataitems = sent.getElementsByTagName("DataItem")
                if dataitems:
                    for dataitem in dataitems:
                        di = DataItem(dataitem, self.ecu_file.endianness)
                        add_dataitem(self.sendbyte_dataitems, di)

    def send_request(self, inputvalues=None, test_data=None):
        if inputvalues is None:
            inputvalues = {}
        request_stream = self.build_data_stream(inputvalues)
        request_stream = " ".join(request_stream)

        if options.debug:
            print(_("Generated stream "), request_stream)

        if options.simulation_mode:
            if test_data is not None:
                elmstream = test_data
                print(_("Send request stream "), request_stream)
            else:
                # return default reply bytes...
                elmstream = self.replybytes
        else:
            # Never from the cache: a write must reach the ECU, and a value read
            # again after it must be the current one
            elmstream = options.elm.request(request_stream, cache=False)

        if options.debug:
            print(_("Received stream "), elmstream)

        # Only a positive answer to this request counts, not a refusal ("7F 3B 33",
        # "NR:33:..."), "WRONG RESPONSE", or the empty string of a silent ECU
        if not options.simulation_mode:
            expected = "%02X" % (int(request_stream[:2], 16) + 0x40)
            if (not elmstream.strip().upper().startswith(expected)
                    or not self.is_reply_to(request_stream, elmstream)):
                print(_("Request ECU Error"), elmstream)
                return None

        values = self.get_values_from_stream(elmstream)

        if options.debug:
            print(_("Decoded values"), values)

        return values

    @staticmethod
    def is_reply_to(request, reply):
        """Reads and writes: the reply repeats the identifier of the request ("22 F1 8A" -> "62 F1 8A")"""
        request, reply = (stream.replace(" ", "").upper() for stream in (request, reply))
        digits = {"21": 2, "22": 4, "2E": 4, "3B": 2}.get(request[:2], 0)
        identifier = reply[2:2 + digits]
        return request[2:2 + digits].startswith(identifier)

    def get_data_inputs(self):
        return self.sendbyte_dataitems.keys()

    def build_data_stream(self, data):
        data_stream = self.get_formatted_sentbytes()

        for k, v in data.items():
            if k in self.sendbyte_dataitems:
                datatitem = self.sendbyte_dataitems[k]
            else:
                raise KeyError('Ecurequest::build_data_stream : Data item %s does not exist' % k)

            if k in self.ecu_file.data:
                data = self.ecu_file.data[k]
            else:
                raise KeyError('Ecurequest::build_data_stream : Data %s does not exist' % k)

            if v in data.items:
                v = hex(data.items[v])[2:].upper()

            # Never send the default bytes of the request in place of a refused value
            if data.setValue(v, data_stream, datatitem, self.ecu_file.endianness) is None:
                raise ValueError(_("Invalid value %(value)s for %(name)s") % {"value": v, "name": k})

        return data_stream

    def get_values_from_stream(self, stream):
        values = {}
        for k, v in self.dataitems.items():
            if k in self.ecu_file.data:
                data = self.ecu_file.data[k]
                values[k] = data.getDisplayValue(stream, v, self.ecu_file.endianness)
            else:
                raise KeyError('Ecurequest::get_values_from_stream : Data %s does not exist' % k)
        return values

    def get_formatted_sentbytes(self):
        bytes_to_send_ascii = self.sentbytes
        return [str(bytes_to_send_ascii[i:i + 2]) for i in range(0, len(bytes_to_send_ascii), 2)]

    def dump(self):
        js = {}
        if self.minbytes != 0:
            js['minbytes'] = self.minbytes
        if self.shiftbytescount != 0:
            js['shiftbytescount'] = self.shiftbytescount
        if self.replybytes != '':
            js['replybytes'] = self.replybytes
        if self.manualsend:
            js['manualsend'] = self.manualsend
        if self.sentbytes != '':
            js['sentbytes'] = self.sentbytes

        js['name'] = self.name
        if self.comment != '':
            js['comment'] = self.comment
        if self.maintainability:
            js['maintainability'] = self.maintainability
        if self.variablelength:
            js['variablelength'] = self.variablelength
        if self.blob:
            js['blob'] = self.blob
        js['deny_sds'] = []
        if self.sds['nosds'] is False:
            js['deny_sds'].append('nosds')
        if self.sds['plant'] is False:
            js['deny_sds'].append('plant')
        if self.sds['aftersales'] is False:
            js['deny_sds'].append('aftersales')
        if self.sds['engineering'] is False:
            js['deny_sds'].append('engineering')
        if self.sds['supplier'] is False:
            js['deny_sds'].append('supplier')

        sdi = {}
        for key, value in self.sendbyte_dataitems.items():
            sdi[key] = value.dump()
        if len(sdi):
            js['sendbyte_dataitems'] = sdi

        rdi = {}
        for key, value in self.dataitems.items():
            rdi[key] = value.dump()
        if len(rdi):
            js['receivebyte_dataitems'] = rdi
        return js

    def dump_dataitems(self):
        di = {}
        for key, value in self.dataitems.items():
            di[key] = value.dump()
        return di

    def dump_sentdataitems(self):
        di = {}
        for key, value in self.sendbyte_dataitems.items():
            di[key] = value.dump()
        return di