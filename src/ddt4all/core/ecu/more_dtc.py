"""DTCs which do not fit in the first reply of the ECU: 17FF00 gives the first ones, 17FFFF the next ones."""

# In case the ECU never stops
MAX_REQUESTS = 50


def more_dtc_command(request):
    """Command which asks for the next DTCs, None if the request has no MoreDTC data"""
    item = request.sendbyte_dataitems.get('MoreDTC')
    start = (item.firstbyte - 1) * 2 if item else -1
    if start < 0 or start + 2 > len(request.sentbytes):
        return None
    command = request.sentbytes[:start] + "FF" + request.sentbytes[start + 2:]
    # The same command would only give the same DTCs
    return command if command.upper() != request.sentbytes.upper() else None


def read_more_dtcs(request, first_reply, send):
    """Next replies of the ECU which hold DTCs, as lists of bytes

    first_reply: list of bytes, send: gives the reply of the ECU to a command
    """
    command = more_dtc_command(request)
    replies = [[byte.upper() for byte in first_reply]]
    if command is None or len(first_reply) < 3 or replies[0][1] == "00":
        return []
    for _ in range(MAX_REQUESTS):
        reply = (send(command) or "").upper().split()
        # An error, no more DTC, or an ECU which repeats the same ones
        if len(reply) < 3 or reply[0] != replies[0][0] or reply[1] == "00" or reply in replies:
            break
        if not all(len(byte) == 2 and set(byte) <= set("0123456789ABCDEF") for byte in reply):
            break
        replies.append(reply)
    return replies[1:]
