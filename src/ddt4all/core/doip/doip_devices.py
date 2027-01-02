import threading

import ddt4all.options as options
from ddt4all.core.doip.doip_connection import (
    DEFAULT_PORT, DEFAULT_TESTER_ADDRESS, POWER_MODE_NOT_READY, DoIPConnection,
)
from ddt4all.core.doip.doip_protocol_error import DoIPProtocolError
from ddt4all.core.ecu import ecu_database
from ddt4all.core.j2534.j2534_device import J2534Device

_ = options.translator("ddt4all")


class DoIPDevice(J2534Device):
    """The Ethernet socket of a vehicle (ISO 13400), used in place of an ELM.

    As with J2534, whole messages are exchanged: only the way to send them differs, see
    _is_ready(), _exchange() and _is_lost(). The ECUs are reached by their logical address,
    the ones on CAN too: the gateway routes their messages.
    """

    is_j2534_device = False
    is_doip_device = True
    has_kline = False
    kline_message = options.N_("K-line (KWP2000 / ISO8) ECUs cannot be reached over DoIP")
    errors = (DoIPProtocolError, OSError)

    def __init__(self, target_ip="192.168.0.12", target_port=DEFAULT_PORT, adapter_type="DOIP"):
        # Deliberately not calling J2534Device.__init__: connect() opens the connection
        self._lock = threading.RLock()
        self.adapter_type = adapter_type
        self.port = None
        self.lib = self.channel = self.filter_id = None
        self._sniff_channel = None
        self._kline_warned = False
        self.rsp_cache = {}
        self.l1_cache = {}
        self.connectionStatus = False
        self.response_timeout = DoIPConnection.RESPONSE_TIMEOUT

        self.target_ip = target_ip
        self.target_port = int(target_port)
        self.doip = DoIPConnection(target_ip, self.target_port)
        self.doip.source_address = self.tester_address()
        self.timeout = float(options.configuration.get("doip_timeout", 5))
        self.target_address = None
        self.vehicle_info = []
        self.last_error = ""
        self._reconnect = False

    def __del__(self):
        try:
            self.disconnect()
        except Exception:
            pass

    @staticmethod
    def tester_address():
        try:
            return int(options.configuration.get("doip_tester_address", ""), 16)
        except ValueError:
            return DEFAULT_TESTER_ADDRESS

    def connect(self):
        self.disconnect()
        self.doip.timeout = self.timeout
        self.vehicle_info = []
        if options.configuration.get("doip_vehicle_announcement", True):
            try:
                self.vehicle_info = self.doip.vehicle_identification_request(min(self.timeout, 1.0))
            except OSError:
                pass  # only informative: the connection tells whether the vehicle is there
        try:
            self.doip.connect()
            self.doip.routing_activation()
        except self.errors as exc:
            self.disconnect()
            self.last_error = options.last_error = str(exc)
            print(_("DoIP connection failed: %s") % exc)
            return False
        if self.lf == 0:
            self._open_logs()
        self._write_lf("# DoIP %s:%d, tester %04X, gateway %04X\n" % (
            self.target_ip, self.target_port, self.doip.source_address, self.doip.entity_address))
        self.connectionStatus = True
        self.last_error = ""
        if self.vehicle_info and self.doip.power_mode() == POWER_MODE_NOT_READY:
            self._warn(_("The vehicle is not ready for the diagnostic: switch the ignition on"))
        self._reconnect = bool(options.configuration.get("doip_auto_reconnect", False))
        return True

    def _warn(self, message):
        self._write_lf("# " + message + "\n")
        print(message)
        try:
            options.main_window.logview.append("<font color=red>" + message + "</font>")
        except AttributeError:
            pass  # no window yet

    def disconnect(self):
        self.doip.disconnect()
        self.connectionStatus = False
        self._reconnect = False

    def close(self):
        self.disconnect()

    def connectionStat(self):
        return self.connectionStatus and self.doip.connection_status

    def send_raw(self, command):
        return "OK (ELM command ignored over DoIP)"

    # ---- addresses -----------------------------------------------------------
    def set_target_address(self, address):
        """Logical address (number) of the ECU of the next requests, None if it has none."""
        if address is not None and not 0 <= address <= 0xFFFF:
            raise DoIPProtocolError("Target logical address is out of range")
        self.target_address = self.doip.target_address = address
        self.currentaddress = "" if address is None else "%04X" % address
        self.currentprotocol = "can"  # a K-line scan changes it
        self.startSession = ""
        self.lastCMDtime = 0
        self.rsp_cache = {}
        self.response_timeout = DoIPConnection.RESPONSE_TIMEOUT
        if options.cantimeout > 0:
            self.set_can_timeout(options.cantimeout)
        self._write_lf("# ECU %s\n" % (self.currentaddress or "-"))

    def set_can_addr(self, addr, ecu, canline=0):
        """An ECU on CAN, through the gateway: `addr` is its address in the database."""
        self.set_target_address(ecu_database.get_logical_address("CAN", addr))

    def init_can(self):
        return self.connectionStat()

    def set_can_timeout(self, value):
        # The gateway adds its own delays: never less than the default time
        self.response_timeout = max(value / 1000.0, DoIPConnection.RESPONSE_TIMEOUT)

    def log_address(self):
        return self.currentaddress

    def _log_ecu(self, command, result, errorstr):
        self.log_request(command, result, errorstr)

    # ---- requests ------------------------------------------------------------
    def _is_ready(self):
        if self._reconnect and not self.connectionStat():
            address, session = self.target_address, self.startSession
            if self.connect():
                self.set_target_address(address)
                if session:
                    self.startSession = session
                    self._exchange(bytes.fromhex(session.replace(" ", "")))
        return self.connectionStat() and self.target_address is not None

    def _exchange(self, payload):
        return self.doip.send_diagnostic_message(payload, self.response_timeout)

    def _is_lost(self, exc):
        return not self.doip.connection_status

    # ---- CAN sniffer: there is no bus ------------------------------------------
    def init_can_sniffer(self, filter_addr, br):
        pass
