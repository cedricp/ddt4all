"""The DoIP adapter against a vehicle on this computer, through its real sockets."""
import socket
import struct
import threading
import time

import pytest

from ddt4all.core.doip import doip_connection, doip_devices
from ddt4all.core.doip.doip_connection import DoIPConnection
from ddt4all.core.doip.doip_devices import DoIPDevice
from ddt4all.core.doip.doip_protocol_error import DoIPProtocolError
from ddt4all.core.ecu import ecu_database
from ddt4all.core.usbdiag import usbdiag_device  # noqa: F401  its first import reads config.json again
import ddt4all.core.elm.elm as elm
import ddt4all.options as options

TESTER, GATEWAY, ECU, OTHER = 0x0E80, 0x0E01, 0x0058, 0x0077


def message(kind, payload=b""):
    return struct.pack(">BBHI", 2, 0xFD, kind, len(payload)) + payload


def response(data, source=ECU):
    return message(0x8001, struct.pack(">HH", source, TESTER) + bytes.fromhex(data))


class Vehicle:
    """ISO 13400-2 entity: `routing` gives the code for each activation type."""

    def __init__(self):
        self.routing = {0xE0: 0x10, 0x00: 0x10}
        self.close_after_refusal = False
        self.answers = {"3E00": [response("7E00")]}
        self.acknowledge = True
        self.activations = []
        self.requests = []
        self.alive = []
        self.client = None
        self.connections = 0
        self.server = self.create_server()
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    @staticmethod
    def create_server():
        """On a port which is also free in UDP: Windows reserves some ranges of them."""
        while True:
            server = socket.create_server(("127.0.0.1", 0))
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                try:
                    udp.bind(server.getsockname())
                    return server
                except OSError:
                    server.close()

    def serve(self):
        while True:
            try:
                client = self.server.accept()[0]
            except OSError:
                return
            self.client = client
            self.connections += 1
            try:
                with client, client.makefile("rb") as stream:
                    while self.handle(client, stream):
                        pass
            except OSError:
                pass

    def handle(self, client, stream):
        header = stream.read(8)
        if len(header) < 8:
            return False
        version, inverse, kind, length = struct.unpack(">BBHI", header)
        assert (version, inverse) == (2, 0xFD)
        payload = stream.read(length)
        if kind == 0x0005:
            tester, activation = struct.unpack(">HB", payload[:3])
            assert length == 7
            self.activations.append((tester, activation))
            code = self.routing[activation]
            client.sendall(message(0x0006, struct.pack(">HHBI", tester, GATEWAY, code, 0)))
            return code == 0x10 or not self.close_after_refusal
        if kind == 0x0008:
            self.alive.append(payload)
        if kind == 0x8001:
            source, target = struct.unpack(">HH", payload[:4])
            request = payload[4:].hex().upper()
            self.requests.append((target, request))
            back = struct.pack(">HH", target, source)
            if target != ECU:
                client.sendall(message(0x8003, back + b"\x03"))
            else:
                if self.acknowledge:
                    client.sendall(message(0x8002, back + b"\x00" + payload[4:]))
                for answer in self.answers.get(request, []):
                    time.sleep(answer) if isinstance(answer, float) else client.sendall(answer)
        return True

    def close(self):
        self.server.close()
        if self.client is not None:
            try:
                self.client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


@pytest.fixture
def vehicle():
    vehicle = Vehicle()
    yield vehicle
    vehicle.close()


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for name in ("simulation_mode", "log", "cantimeout", "last_error"):
        monkeypatch.setattr(options, name, {"log": "", "cantimeout": 0}.get(name, False))
    monkeypatch.setitem(options.configuration, "doip_vehicle_announcement", False)
    monkeypatch.setitem(options.configuration, "doip_auto_reconnect", False)
    monkeypatch.setitem(options.configuration, "doip_tester_address", "0E80")
    monkeypatch.setitem(options.configuration, "doip_timeout", 2)
    monkeypatch.setattr(DoIPConnection, "ACK_TIMEOUT", 0.3)
    monkeypatch.setattr(DoIPConnection, "RESPONSE_TIMEOUT", 0.3)


@pytest.fixture
def device(vehicle):
    device = DoIPDevice("127.0.0.1", vehicle.port)
    assert device.connect(), device.last_error
    device.set_target_address(ECU)
    yield device
    device.disconnect()


def wait_for(condition):
    end = time.monotonic() + 2
    while not condition() and time.monotonic() < end:
        time.sleep(0.01)
    assert condition()


# ---- routing activation

def test_routing_is_activated_as_ddt2000_does(vehicle, device):
    assert vehicle.activations == [(TESTER, 0xE0)]
    assert device.connectionStat()
    # The address of the gateway comes before the code, in the response
    assert device.doip.entity_address == GATEWAY


@pytest.mark.parametrize("refusal", [0x04, 0x06])
@pytest.mark.parametrize("closed", [False, True])
def test_default_activation_when_central_security_is_refused(vehicle, refusal, closed):
    vehicle.routing[0xE0] = refusal
    vehicle.close_after_refusal = closed
    device = DoIPDevice("127.0.0.1", vehicle.port)
    assert device.connect(), device.last_error
    assert (vehicle.activations[0][1], vehicle.activations[-1][1]) == (0xE0, 0x00)
    device.disconnect()


@pytest.mark.parametrize("code", [0x00, 0x01, 0x07, 0x11])
def test_refused_routing_is_an_error_with_its_reason(vehicle, code):
    vehicle.routing = {0xE0: code, 0x00: 0x10}
    device = DoIPDevice("127.0.0.1", vehicle.port)
    assert device.connect() is False
    assert not device.connectionStat()
    assert "0x%02X (%s)" % (code, doip_connection.ROUTING_CODES[code]) in device.last_error


def test_tester_address_of_the_options(vehicle, monkeypatch):
    monkeypatch.setitem(options.configuration, "doip_tester_address", "0E81")
    device = DoIPDevice("127.0.0.1", vehicle.port)
    assert device.connect()
    assert vehicle.activations == [(0x0E81, 0xE0)]
    device.disconnect()
    monkeypatch.setitem(options.configuration, "doip_tester_address", "")
    assert DoIPDevice("127.0.0.1").doip.source_address == TESTER


# ---- diagnostic messages, in the format of the other adapters

def test_responses_have_the_format_of_the_elm(vehicle, device):
    vehicle.answers.update({"22F190": [response("62F190414243")], "222001": [response("7F2231")]})
    assert device.request("22 F1 90", cache=False).strip() == "62 F1 90 41 42 43"
    assert device.cmd("222001").startswith("NR:31:")
    assert device.request("222001", cache=False).startswith(":31:")
    assert vehicle.requests[0] == (ECU, "22F190")


def test_response_pending_gives_more_time_to_the_ecu(vehicle, device):
    vehicle.answers["222000"] = [response("7F2278"), 0.5, response("62200001")]
    assert device.cmd("222000") == "62 20 00 01"


def test_messages_of_others_are_ignored(vehicle, device):
    vehicle.answers["22F190"] = [
        response("62F19001", OTHER),  # another ECU
        response("7E00"),  # late response to another request
        message(0x4004, b"\x01"), message(0x7000, b"oem"),  # not expected, not in the standard
        response("62F19002"),
    ]
    assert device.cmd("22F190") == "62 F1 90 02"


def test_late_response_is_not_the_one_of_the_next_request(vehicle, device):
    vehicle.answers["222000"] = [0.45, response("62200001")]
    assert device.cmd("222000") == ""
    time.sleep(0.3)
    vehicle.answers["222000"] = [response("62200002")]
    assert device.cmd("222000") == "62 20 00 02"


def test_silent_or_absent_ecu_keeps_the_connection(vehicle, device):
    assert device.cmd("1003") == ""
    device.set_target_address(OTHER)
    assert device.cmd("1003") == "WRONG RESPONSE"
    assert "0077" in options.last_error and "unknown target address" in options.last_error
    device.set_target_address(ECU)
    assert device.cmd("3E00") == "7E 00"
    assert vehicle.connections == 1


def test_message_without_acknowledgement(vehicle, device):
    vehicle.acknowledge = False
    assert device.cmd("1003") == "WRONG RESPONSE"
    # Some gateways only send the response
    assert device.cmd("3E00") == "7E 00"


def test_late_acknowledgements_of_another_ecu_are_ignored(vehicle, device):
    back = struct.pack(">HH", OTHER, 0x0E80)
    vehicle.answers["3E00"] = [message(0x8003, back + b"\x06"), message(0x8002, back + b"\x00"), response("7E00")]
    assert device.cmd("3E00") == "7E 00"
    # Refused by the gateway itself
    vehicle.answers["3E00"] = [message(0x8003, struct.pack(">HH", GATEWAY, 0x0E80) + b"\x06")]
    assert device.cmd("3E00") == "WRONG RESPONSE"
    assert "target unreachable" in options.last_error


def test_long_response_in_small_pieces(vehicle, device):
    device.response_timeout = 2  # the pauses are longer on a slow computer
    data = "622000" + "AB" * 5000
    frame = response(data)
    vehicle.answers["222000"] = [frame[:3], 0.05, frame[3:20], 0.05, frame[20:]]
    assert device.cmd("222000").replace(" ", "") == data


def test_alive_check_is_answered_while_nothing_is_asked(vehicle, device):
    vehicle.client.sendall(message(0x0007))
    wait_for(lambda: vehicle.alive == [struct.pack(">H", TESTER)])


def test_can_ecu_is_reached_through_the_gateway(vehicle, device, monkeypatch):
    monkeypatch.setattr(ecu_database, "logical_addressing", {"CAN": {"26": 0x1026}})
    device.init_iso()  # a K-line scan before
    device.set_can_addr("26", {"ecuname": "SCAN"})
    device.cmd("1003")
    assert vehicle.requests == [(0x1026, "1003")]
    # Not an ECU of this vehicle: nothing is sent, above all not to the previous one
    device.set_can_addr("7A", {"ecuname": "SCAN"})
    assert device.cmd("1003") == ""
    assert len(vehicle.requests) == 1


def test_kline_is_refused_without_exception(device):
    device.init_iso()
    assert device.set_iso_addr("7A", {}) is False
    assert device.set_iso8_addr("7A", {}) is False


def test_can_timeout_never_shortens_the_time_of_the_gateway(device):
    device.set_can_timeout(50)
    assert device.response_timeout == DoIPConnection.RESPONSE_TIMEOUT
    device.set_can_timeout(1500)
    assert device.response_timeout == 1.5


# ---- loss of the connection

@pytest.mark.parametrize("auto", [False, True])
def test_lost_connection(vehicle, device, monkeypatch, auto):
    device._reconnect = auto
    vehicle.answers["1003"] = [response("5003")]
    assert device.start_session_can("1003")
    vehicle.client.shutdown(socket.SHUT_RDWR)
    wait_for(lambda: not device.connectionStat())
    assert device.cmd("3E00") == ("7E 00" if auto else "")
    assert device.connectionStat() is auto
    if auto:
        # The session ends with the connection
        assert vehicle.requests == [(ECU, "1003"), (ECU, "1003"), (ECU, "3E00")]


def test_reconnect_elm_releases_the_tester_address_first(vehicle, device, monkeypatch):
    monkeypatch.setattr(options, "elm", device, raising=False)
    monkeypatch.setattr(options, "port", "127.0.0.1:%d" % vehicle.port, raising=False)
    assert elm.reconnect_elm() is True
    assert not device.connectionStat()
    assert options.elm is not device
    assert options.elm.cmd("3E00") == "7E 00"
    options.elm.disconnect()


def test_nobody_at_this_address():
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    server.close()
    device = DoIPDevice("127.0.0.1", port)
    device.timeout = 0.5
    assert device.connect() is False
    assert device.last_error


@pytest.mark.parametrize("data", [b"\x02\x02\x80\x01\0\0\0\0", b"\x02\xFD\x80\x01\xFF\0\0\0"])
def test_invalid_header_closes_the_connection(vehicle, device, data):
    vehicle.client.sendall(data)
    wait_for(lambda: not device.connectionStat())


# ---- search of the vehicles

def test_discovery_gives_the_vin_and_the_gateway():
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    received = []

    def serve():
        request, address = server.recvfrom(100)
        received.append(request)
        server.sendto(b"not DoIP", address)
        server.sendto(message(0x0004, b"VF1TEST0000000000" + struct.pack(">H", GATEWAY)
                              + bytes(range(12)) + b"\0"), address)

    threading.Thread(target=serve, daemon=True).start()
    start = time.monotonic()
    vehicles = DoIPConnection.discover("127.0.0.1", server.getsockname()[1], timeout=5)
    server.close()
    assert time.monotonic() - start < 2  # only one vehicle can answer
    assert received == [b"\xFF\x00\x00\x01\0\0\0\0"]
    assert vehicles == [{"vin": "VF1TEST0000000000", "logical_address": GATEWAY, "address": "127.0.0.1",
                         "eid": "000102030405", "gid": "060708090A0B"}]


@pytest.mark.parametrize("local_address", ["127.0.0.1", "192.0.2.1"])
def test_vehicle_which_announces_itself(monkeypatch, local_address):
    # Not an address of this computer: the request can not be sent
    monkeypatch.setattr(DoIPConnection, "_local_addresses", staticmethod(lambda: [local_address]))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as vehicle:

        def announce():
            for _ in range(5):
                time.sleep(0.1)
                vehicle.sendto(message(0x0004, b"VF1TEST0000000000" + struct.pack(">H", GATEWAY)
                                       + bytes(range(12)) + b"\x10"), ("127.0.0.1", port))

        sender = threading.Thread(target=announce, daemon=True)
        sender.start()
        vehicles = DoIPConnection.discover("255.255.255.255", port, timeout=0.8)
        sender.join()
    assert [found["vin"] for found in vehicles] == ["VF1TEST0000000000"]


def test_search_which_can_not_be_sent_is_an_error(monkeypatch):
    monkeypatch.setattr(DoIPConnection, "_local_addresses", staticmethod(lambda: ["192.0.2.1"]))
    with pytest.raises(OSError):
        DoIPConnection.discover(timeout=0.1)


def test_vehicle_with_several_addresses_is_found_once(monkeypatch):
    monkeypatch.setattr(DoIPConnection, "_local_addresses", staticmethod(lambda: ["127.0.0.1"]))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]

    def announce(address, vin):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as vehicle:
            vehicle.bind((address, 0))
            vehicle.sendto(message(0x0004, vin + struct.pack(">H", GATEWAY) + bytes(13)), ("127.0.0.1", port))

    try:
        announce("127.0.0.2", b"VF1TEST0000000000")  # nobody listens yet
    except OSError:
        pytest.skip("only one local address on this system")

    def announce_all():
        for _ in range(5):
            time.sleep(0.1)
            announce("127.0.0.1", b"VF1TEST0000000000")
            announce("127.0.0.2", b"VF1TEST0000000000")
            announce("127.0.0.1", b"VF1TEST0000000001")

    sender = threading.Thread(target=announce_all, daemon=True)
    sender.start()
    vehicles = DoIPConnection.discover("255.255.255.255", port, timeout=0.8)
    sender.join()
    assert sorted(found["vin"] for found in vehicles) == ["VF1TEST0000000000", "VF1TEST0000000001"]


@pytest.mark.parametrize("mode, warned", [(0, True), (1, False), (2, False), (None, False)])
def test_ignition_off_is_told(vehicle, monkeypatch, capsys, mode, warned):
    monkeypatch.setitem(options.configuration, "doip_vehicle_announcement", True)
    monkeypatch.setattr(doip_devices, "_", lambda text: text)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", vehicle.port))

    def serve():
        while True:
            try:
                request, address = udp.recvfrom(100)
            except OSError:
                return
            if request[2:4] == b"\x00\x01":
                udp.sendto(message(0x0004, b"VF1TEST0000000000" + bytes(15)), address)
            elif request[2:4] == b"\x40\x03" and mode is not None:
                udp.sendto(message(0x4004, bytes([mode])), address)

    threading.Thread(target=serve, daemon=True).start()
    device = DoIPDevice("127.0.0.1", vehicle.port)
    try:
        assert device.connect()
        assert ("ignition" in capsys.readouterr().out) is warned
    finally:
        device.disconnect()
        udp.close()


def test_vehicles_of_the_network_are_in_the_list_of_ports(monkeypatch):
    searches = []

    def discover(*_args):
        searches.append(1)
        return [{"address": "169.254.1.7", "vin": "VF1TEST0000000000"}]

    monkeypatch.setattr(DoIPConnection, "discover", discover)
    monkeypatch.setattr(elm, "check_doip_status", lambda *_args, **_kwargs: "offline")
    monkeypatch.setattr(elm.list_ports, "comports", lambda: [])
    for name, value in (("_usb_port_cache", None), ("_doip_search_time", None), ("_doip_checked", {})):
        monkeypatch.setattr(elm, name, value)
    monkeypatch.setattr(options, "doip_target_ip", "192.168.0.12")
    monkeypatch.setitem(options.configuration, "doip_scan", True)
    monkeypatch.setitem(options.configuration, "doip_vehicle_announcement", True)

    for _ in range(2):
        ports = [port for port in elm.get_available_ports() if port[2] == "DoIP"]
    assert ports == [
        ("192.168.0.12:13400", "DoIP Device - 192.168.0.12:13400", "DoIP", "offline"),
        ("169.254.1.7:13400", "DoIP Device - VF1TEST0000000000", "DoIP", "online"),
    ]
    assert len(searches) == 1
