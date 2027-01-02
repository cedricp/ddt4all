"""Faults of the ECUs without a request to read the DTCs: the devices of their file tell which data are faults."""

# Only the services which read data: another one could start something in the ECU
READING_SERVICES = ("21", "22", "12", "17", "19", "1A", "23")
CLEAR_REQUESTS = ("ClearDiagnosticInformation.All", "ClearDTC", "Clear Diagnostic Information")


def device_requests(ecu):
    """Requests to send, with the devices and the data to look for in each reply"""
    readers = {}
    for request in ecu.requests.values():
        service = (request.sentbytes or "")[:2].upper()
        if service not in READING_SERVICES:
            continue
        for name in request.dataitems:
            if name not in readers or (service in ("21", "22")) > (readers[name].sentbytes[:2] in ("21", "22")):
                readers[name] = request

    requests = {}
    for device in ecu.devices.values():
        for name in device.devicedata:
            if name in readers and name in ecu.data:
                requests.setdefault(readers[name].name, []).append((device, name))
    return requests


def read_device_faults(ecu, send):
    """Faults as (device, [(data name, text)]), and False if something could not be read

    send: gives the reply of the ECU to a command
    """
    found, complete = {}, True
    for request_name, wanted in device_requests(ecu).items():
        request = ecu.requests[request_name]
        command = request.sentbytes.upper()
        reply = (send(command) or "").replace(" ", "").upper()
        if not reply.startswith("%02X" % (int(command[:2], 16) + 0x40)):
            complete = False
            continue
        for device, name in wanted:
            data, item = ecu.data[name], request.dataitems[name]
            raw = data.getHexValue(reply, item, ecu.endianness)
            if raw is None:
                complete = False
                continue
            text = data.getDisplayValue(reply, item, ecu.endianness)
            _, lines, faults = found.setdefault(device.name, (device, [], []))
            # The other data of a device only give details about it
            is_fault = str(device.devicedata[name]) == "1"
            if is_fault and int(raw, 16):
                faults.append(name)
            if int(raw, 16) or not is_fault:
                lines.append((name, ("%s %s" % (text, data.unit)).strip()))
    return [(device, lines) for device, lines, faults in found.values() if faults], complete
