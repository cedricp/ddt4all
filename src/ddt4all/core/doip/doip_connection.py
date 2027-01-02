import queue
import select
import socket
import struct
import threading
import time

import ddt4all.options as options
from ddt4all.core.doip.doip_message_type import DoIPMessageType
from ddt4all.core.doip.doip_protocol_error import DoIPProtocolError

_ = options.translator("ddt4all")

DEFAULT_PORT = 13400
# The one of DDT2000 (CP_DoIPLogicalTesterAddress). ISO 13400 keeps 0E00 to 0FFF for the testers
DEFAULT_TESTER_ADDRESS = 0x0E80

# Routing activation types and answers
CENTRAL_SECURITY = 0xE0
DEFAULT_ACTIVATION = 0x00
MISSING_AUTHENTICATION = 0x04
UNSUPPORTED_ACTIVATION = 0x06
ROUTING_ACTIVATED = 0x10

POWER_MODE_NOT_READY = 0x00

# Names of the standard, not translated, like the ones of the negative responses of the ECUs
ROUTING_CODES = {
    0x00: "unknown source address",
    0x01: "all sockets are in use",
    0x02: "source address already active on another socket",
    0x03: "source address already registered",
    0x04: "missing authentication",
    0x05: "rejected confirmation",
    0x06: "unsupported activation type",
    0x07: "secure connection (TLS) required",
    0x11: "confirmation required in the vehicle",
}
NACK_CODES = {
    0x02: "invalid source address",
    0x03: "unknown target address",
    0x04: "message too large",
    0x05: "out of memory",
    0x06: "target unreachable",
    0x07: "unknown network",
    0x08: "transport protocol error",
}


def describe(code, names):
    return "0x%02X (%s)" % (code, names.get(code, "reserved"))


class DoIPConnection:
    """ISO 13400-2 connection to the DoIP entity of a vehicle, usually its gateway.

    A thread reads the messages, so that the alive checks of the vehicle are answered
    at any time: an entity closes the connection of a tester that does not answer them.
    """

    HEADER_SIZE = 8
    MAX_PAYLOAD_SIZE = 1 << 20
    PROTOCOL_VERSION = 0x02
    # Only for the vehicle identification requests: the entities of every version answer
    ANY_VERSION = 0xFF

    ACK_TIMEOUT = 2.0  # A_DoIP_Diagnostic_Message
    RESPONSE_TIMEOUT = 2.0
    PENDING_TIMEOUT = 5.0  # P2* of UDS, after a "response pending"

    def __init__(self, target_ip="192.168.0.12", target_port=DEFAULT_PORT, timeout=4.0):
        self.target_ip = target_ip
        self.target_port = int(target_port)
        self.timeout = float(timeout)
        self.socket = None
        self.connection_status = False
        self.routing_activated = False
        self.source_address = DEFAULT_TESTER_ADDRESS
        self.target_address = None
        self.entity_address = None
        self._messages = queue.Queue()
        self._write_lock = threading.Lock()

    # ---- messages ------------------------------------------------------------
    @classmethod
    def _encode_message(cls, message_type, payload=b"", version=PROTOCOL_VERSION):
        return struct.pack(
            ">BBHI", version, version ^ 0xFF, message_type.value, len(payload)
        ) + bytes(payload)

    @classmethod
    def _decode_header(cls, header):
        """Type and length of a message. The type is a number when the standard does not define it."""
        version, inverse_version, payload_type, payload_length = struct.unpack(">BBHI", header)
        if inverse_version != (version ^ 0xFF):
            raise DoIPProtocolError("Invalid DoIP protocol version complement")
        if payload_length > cls.MAX_PAYLOAD_SIZE:
            raise DoIPProtocolError("DoIP payload exceeds the maximum supported size")
        try:
            return DoIPMessageType(payload_type), payload_length
        except ValueError:
            return payload_type, payload_length

    # ---- search of the vehicles (UDP) ----------------------------------------
    @staticmethod
    def _parse_vehicle_identification(payload, address):
        if len(payload) < 31:
            raise DoIPProtocolError("Vehicle identification response is incomplete")
        return {
            "vin": payload[:17].decode("ascii", errors="replace").strip("\0 "),
            "logical_address": struct.unpack(">H", payload[17:19])[0],
            "eid": payload[19:25].hex().upper(),
            "gid": payload[25:31].hex().upper(),
            "address": address,
        }

    @staticmethod
    def _local_addresses():
        """A broadcast only leaves by one network interface: the vehicle is often on another one."""
        addresses = [""]
        try:
            addresses += socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            pass
        return addresses

    @classmethod
    def discover(cls, target_ip="255.255.255.255", target_port=DEFAULT_PORT, timeout=1.0):
        """Ask the vehicles to identify themselves: all of them, or the one of an IP address."""
        request = cls._encode_message(
            DoIPMessageType.VEHICLE_IDENTIFICATION_REQUEST, version=cls.ANY_VERSION
        )
        broadcast = target_ip == "255.255.255.255"
        vehicles = {}
        sockets = []
        error = None
        try:
            for local_address in cls._local_addresses() if broadcast else [""]:
                connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                    connection.bind((local_address, 0))
                    connection.sendto(request, (target_ip, int(target_port)))
                except OSError as exc:
                    error = exc
                    connection.close()
                    continue
                sockets.append(connection)
            asked = bool(sockets)
            if broadcast:
                # The vehicles also announce themselves there when the cable is plugged in, even if
                # the system refuses to send the request
                connection = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    connection.bind(("", int(target_port)))
                    sockets.append(connection)
                except OSError:
                    connection.close()  # used by another program
            if not sockets and error is not None:
                raise error

            deadline = time.monotonic() + float(timeout)
            while broadcast or not vehicles:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                for connection in select.select(sockets, [], [], remaining)[0]:
                    try:
                        packet, address = connection.recvfrom(65535)
                        message_type, length = cls._decode_header(packet[:cls.HEADER_SIZE])
                        if message_type != DoIPMessageType.VEHICLE_IDENTIFICATION_RESPONSE:
                            continue
                        payload = packet[cls.HEADER_SIZE:cls.HEADER_SIZE + length]
                        vehicle = cls._parse_vehicle_identification(payload, address[0])
                    except (OSError, struct.error, DoIPProtocolError):
                        # Nobody on this port (Windows), or not a DoIP message
                        continue
                    # The same one can answer from several addresses
                    vehicles.setdefault(payload[:31], vehicle)
            if not vehicles and not asked and error is not None:
                raise error
        finally:
            for connection in sockets:
                connection.close()
        return list(vehicles.values())

    def vehicle_identification_request(self, timeout=None):
        """Identification of the configured vehicle, it is a UDP message."""
        return self.discover(
            self.target_ip, self.target_port, self.timeout if timeout is None else timeout
        )

    def power_mode(self, timeout=0.5):
        """Diagnostic power mode of the vehicle: 0 not ready, 1 ready, 2 not supported, None without answer."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
            deadline = time.monotonic() + timeout
            try:
                connection.sendto(self._encode_message(DoIPMessageType.DIAGNOSTIC_POWER_MODE_REQUEST),
                                  (self.target_ip, self.target_port))
                while True:
                    connection.settimeout(max(deadline - time.monotonic(), 0.001))
                    packet = connection.recv(65535)
                    message_type, _length = self._decode_header(packet[:self.HEADER_SIZE])
                    if message_type == DoIPMessageType.DIAGNOSTIC_POWER_MODE_RESPONSE:
                        return packet[self.HEADER_SIZE]
                    if time.monotonic() >= deadline:
                        return None
            except (OSError, struct.error, IndexError, DoIPProtocolError):
                return None

    # ---- connection (TCP) ----------------------------------------------------
    def connect(self):
        self.disconnect()
        connection = socket.create_connection((self.target_ip, self.target_port), self.timeout)
        connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        connection.settimeout(None)
        self.socket = connection
        self.connection_status = True
        self._messages = queue.Queue()
        threading.Thread(
            target=self._read_messages, args=(connection, self._messages), daemon=True
        ).start()
        return True

    def disconnect(self):
        connection, self.socket = self.socket, None
        self.connection_status = False
        self.routing_activated = False
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)  # wakes up the reading thread
            except OSError:
                pass
            connection.close()

    def _read_messages(self, connection, messages):
        try:
            while True:
                message_type, length = self._decode_header(
                    self._receive_exactly(connection, self.HEADER_SIZE)
                )
                payload = self._receive_exactly(connection, length)
                if message_type == DoIPMessageType.ALIVE_CHECK_REQUEST:
                    self._send(connection, DoIPMessageType.ALIVE_CHECK_RESPONSE,
                               struct.pack(">H", self.source_address))
                else:
                    messages.put((message_type, payload))
        except (OSError, DoIPProtocolError) as exc:
            if self.socket is connection:
                self.disconnect()
            messages.put((None, str(exc)))

    @staticmethod
    def _receive_exactly(connection, count):
        data = b""
        while len(data) < count:
            chunk = connection.recv(count - len(data))
            if not chunk:
                raise DoIPProtocolError(_("DoIP connection closed by peer"))
            data += chunk
        return data

    def _send(self, connection, message_type, payload):
        with self._write_lock:
            connection.sendall(self._encode_message(message_type, payload))

    def send_message(self, message_type, payload=b""):
        connection = self.socket
        if connection is None:
            raise DoIPProtocolError(_("Not connected to a DoIP entity"))
        try:
            self._send(connection, message_type, payload)
        except OSError as exc:
            self.disconnect()
            raise DoIPProtocolError(str(exc)) from exc

    def receive_message(self, timeout):
        """Next message of the vehicle, None when there is none in this time (in seconds)."""
        try:
            message_type, payload = self._messages.get(timeout=max(timeout, 0.001))
        except queue.Empty:
            return None
        if message_type is None:
            raise DoIPProtocolError(payload)
        return message_type, payload

    # ---- routing activation --------------------------------------------------
    def routing_activation(self):
        """Ask the entity to route the messages to the ECUs, in the same order as DDT2000:

        central security first, then the default type when it asks for an authentication.
        The default type is also asked when the entity does not know the other one.
        """
        code = self._activate(CENTRAL_SECURITY)
        if code in (MISSING_AUTHENTICATION, UNSUPPORTED_ACTIVATION):
            try:
                code = self._activate(DEFAULT_ACTIVATION)
            except DoIPProtocolError:
                if self.connection_status:
                    raise
                # It closed the connection after its refusal, as the standard allows
                self.connect()
                code = self._activate(DEFAULT_ACTIVATION)
        if code != ROUTING_ACTIVATED:
            raise DoIPProtocolError(
                _("DoIP routing activation rejected with code %s") % describe(code, ROUTING_CODES)
            )
        self.routing_activated = True

    def _activate(self, activation_type):
        self.send_message(
            DoIPMessageType.ROUTING_ACTIVATION_REQUEST,
            struct.pack(">HBI", self.source_address, activation_type, 0),
        )
        deadline = time.monotonic() + self.timeout
        while True:
            message = self.receive_message(deadline - time.monotonic())
            if message is None:
                raise DoIPProtocolError(_("The vehicle does not answer to the DoIP routing activation"))
            message_type, payload = message
            if message_type == DoIPMessageType.GENERIC_HEADER_NACK:
                raise DoIPProtocolError("DoIP generic header negative acknowledgement")
            if message_type == DoIPMessageType.ROUTING_ACTIVATION_RESPONSE and len(payload) >= 5:
                # Address of the tester, address of the entity, then the code
                self.entity_address, code = struct.unpack(">HB", payload[2:5])
                return code

    # ---- diagnostic ----------------------------------------------------------
    def send_diagnostic_message(self, request, response_timeout=RESPONSE_TIMEOUT):
        """Response of the ECU of `target_address`, None when it does not answer."""
        if not self.routing_activated:
            raise DoIPProtocolError("DoIP routing has not been activated")
        if self.target_address is None:
            raise DoIPProtocolError(_("No DoIP ECU logical address is selected"))

        # The late responses are not the one of this request
        while self.receive_message(0) is not None:
            pass
        self.send_message(
            DoIPMessageType.DIAGNOSTIC_MESSAGE,
            struct.pack(">HH", self.source_address, self.target_address) + bytes(request),
        )
        service = request[0]
        acknowledged = False
        deadline = time.monotonic() + self.ACK_TIMEOUT
        while True:
            message = self.receive_message(deadline - time.monotonic())
            if message is None:
                if acknowledged:
                    return None
                raise DoIPProtocolError(_("The vehicle does not acknowledge the DoIP messages"))
            message_type, payload = message
            if message_type == DoIPMessageType.GENERIC_HEADER_NACK:
                raise DoIPProtocolError("DoIP generic header negative acknowledgement")
            if message_type in (DoIPMessageType.DIAGNOSTIC_MESSAGE_ACK, DoIPMessageType.DIAGNOSTIC_MESSAGE_NACK):
                # The ones of a previous request to another ECU can be late
                if len(payload) < 5 or payload[2:4] != struct.pack(">H", self.source_address) or \
                        struct.unpack(">H", payload[:2])[0] not in (self.target_address, self.entity_address):
                    continue
            if message_type == DoIPMessageType.DIAGNOSTIC_MESSAGE_NACK:
                raise DoIPProtocolError(
                    _("DoIP message to the ECU %(address)04X refused with code %(code)s") % {
                        "address": self.target_address,
                        "code": describe(payload[4] if len(payload) > 4 else 0xFF, NACK_CODES),
                    })
            if message_type == DoIPMessageType.DIAGNOSTIC_MESSAGE_ACK:
                acknowledged = True
                deadline = time.monotonic() + response_timeout
                continue
            if message_type != DoIPMessageType.DIAGNOSTIC_MESSAGE or len(payload) < 5:
                continue
            source, target = struct.unpack(">HH", payload[:4])
            if source != self.target_address or target != self.source_address:
                continue
            data = payload[4:]
            if data[0] == 0x7F and len(data) >= 3 and data[1] == service:
                if data[2] == 0x78:
                    acknowledged = True
                    deadline = time.monotonic() + self.PENDING_TIMEOUT
                    continue
                return data
            if data[0] == (service + 0x40) & 0xFF:
                return data
