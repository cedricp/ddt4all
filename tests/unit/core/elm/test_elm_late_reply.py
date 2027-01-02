"""A reply which arrives after the timeout must not be taken for the one of the next command (issue 1996)."""
import socket
import threading
import time
from types import SimpleNamespace

import pytest

import ddt4all.options as options
from ddt4all.core.ecu.ecu_request import EcuRequest
from ddt4all.core.elm.elm import ELM
from ddt4all.core.elm.port import Port

TIMEOUT = 0.5  # with less, a slow computer is later than the replies
VALUES = {"22F187": "11", "22F18A": "22", "22F190": "33", "22F195": "44"}


class Adapter:
    """Answers in order, after the delay given for each command."""

    def __init__(self, delays, echo, send):
        self.delays, self.echo, self.send = list(delays), echo, send
        self.buffer, self.received = b"", []

    def feed(self, data):
        self.buffer += data
        while b"\r" in self.buffer:
            line, self.buffer = self.buffer.split(b"\r", 1)
            command = line.decode()
            self.received.append(command)
            delay = self.delays.pop(0) if self.delays else 0
            if delay is None:
                continue  # lost
            time.sleep(delay)
            request = command[2:8]
            answer = "0462" + request[2:] + VALUES[request] if request in VALUES else "OK"
            self.send(((command + "\r" if self.echo else "") + answer + "\r\r>").encode())


class SerialLink:
    """What Port needs from a serial port."""

    def __init__(self, delays, echo):
        self.data, self.written, self.ready = b"", b"", threading.Condition()
        self.closed, self.adapter = False, Adapter(delays, echo, self.receive)
        threading.Thread(target=self.run, daemon=True).start()

    def receive(self, data):
        with self.ready:
            self.data += data

    def run(self):
        while not self.closed:
            with self.ready:
                self.ready.wait_for(lambda: self.written or self.closed)
                data, self.written = self.written, b""
            self.adapter.feed(data)

    @property
    def in_waiting(self):
        return len(self.data)

    def read(self, size):
        with self.ready:
            data, self.data = self.data[:size], self.data[size:]
            return data

    def write(self, data):
        with self.ready:
            self.written += data
            self.ready.notify()

    def close(self):
        with self.ready:
            self.closed = True
            self.ready.notify()


@pytest.fixture(params=["serial", "wifi"])
def connect(request, monkeypatch):
    monkeypatch.setattr(options, "simulation_mode", False)
    monkeypatch.setattr(options, "elm", None, raising=False)
    monkeypatch.setattr(ELM, "__del__", lambda self: None)
    opened = []

    def make(delays, echo=True):
        port = Port.__new__(Port)
        port._lock = threading.RLock()
        port.buff, port.adapter_type = "", "ELM327"
        port.reconnect_attempts, port.tcp_needs_reconnect, port.connectionStatus = 0, False, True
        if request.param == "serial":
            port.portType, port.hdr = 0, SerialLink(delays, echo)
            adapter = port.hdr.adapter
        else:
            server = socket.create_server(("127.0.0.1", 0))
            port.portType, port.hdr = 1, socket.create_connection(server.getsockname())
            client = server.accept()[0]
            server.close()
            opened.append(client)
            adapter = Adapter(delays, echo, client.sendall)

            def serve():
                try:
                    while True:
                        data = client.recv(200)
                        if not data:
                            return
                        adapter.feed(data)
                except OSError:
                    return

            threading.Thread(target=serve, daemon=True).start()
        opened.append(port.hdr)
        elm = ELM.__new__(ELM)
        elm.port, elm.currentprotocol, elm.portTimeout = port, "can", TIMEOUT
        elm.l1_cache, elm.rsp_cache = {}, {}
        for name in ("error_timeout", "error_question", "error_bufferfull", "error_nodata", "error_rx",
                     "error_can", "error_frame", "screenRefreshTime", "response_time"):
            setattr(elm, name, 0)
        return elm, adapter

    yield make
    for link in opened:
        link.close()


def read(elm, requests=VALUES):
    return [elm.request(request, cache=False).replace(" ", "") for request in requests]


GOOD = ["62" + request[2:] + value for request, value in VALUES.items()]


def test_replies_in_time(connect):
    elm, adapter = connect([])
    assert read(elm) == GOOD


def test_late_reply_is_dropped_before_the_next_request(connect):
    elm, adapter = connect([TIMEOUT * 1.5])
    assert read(elm) == [""] + GOOD[1:]


def test_reply_later_than_the_second_wait_is_recognized_by_its_echo(connect):
    elm, adapter = connect([TIMEOUT * 2.5])
    assert read(elm) == [""] + GOOD[1:]


def test_several_late_replies(connect):
    elm, adapter = connect([TIMEOUT * 3.5])
    replies = read(elm, list(VALUES) * 2)
    assert replies[:2] == ["", ""]
    assert all(reply in ("", good) for reply, good in zip(replies, GOOD * 2))
    assert replies[4:] == GOOD


def test_late_reply_of_the_same_request(connect):
    elm, adapter = connect([TIMEOUT * 2.5])
    requests = ["22F187", "22F187", "22F18A", "22F190"]
    assert read(elm, requests) == ["", GOOD[0], GOOD[1], GOOD[2]]


def test_late_reply_of_an_at_command(connect):
    elm, adapter = connect([TIMEOUT * 1.5])
    assert "TIMEOUT" in elm.send_raw("AT SP 6")
    assert read(elm) == GOOD


@pytest.mark.parametrize("echo", [True, False])
def test_lost_reply_does_not_block_the_next_requests(connect, echo):
    elm, adapter = connect([None], echo)
    assert read(elm) == [""] + GOOD[1:]


def test_silent_adapter_is_waited_for_only_once(connect):
    elm, adapter = connect([None] * 4)
    start = time.time()
    assert read(elm) == [""] * 4
    assert time.time() - start < TIMEOUT * 7  # 5, and 8 if it is waited for each time
    assert len(adapter.received) == 4


@pytest.mark.parametrize("request_stream, reply, accepted", [
    ("22 F1 8A", "62 F1 8A 22", True),
    ("22 F1 8A", "62 F1 87 11", False),
    ("21 80", "61 80 01", True),
    ("21 80", "61 81 01", False),
    ("2E F1 90 33", "6E F1 90", True),
    ("2E F1 90 33", "6E F1 91", False),
    ("3B 0D 01", "7B 0D", True),
    ("3B 0D 01", "7B", True),
    ("3B 0D 01", "7B 0E", False),
    ("31 03 04 10", "71 02 04 10", True),
    ("10 C0", "50 00", True),
])
def test_reply_must_have_the_identifier_of_the_request(monkeypatch, request_stream, reply, accepted):
    monkeypatch.setattr(options, "simulation_mode", False)
    monkeypatch.setattr(options, "elm", SimpleNamespace(request=lambda *args, **kwargs: reply), raising=False)
    request = EcuRequest.__new__(EcuRequest)
    request.build_data_stream = lambda values: request_stream.split()
    request.get_values_from_stream = lambda stream: {"value": stream}
    assert request.send_request() == ({"value": reply} if accepted else None)
