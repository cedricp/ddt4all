import pytest

from ddt4all.core.ecu.data_item import DataItem
from ddt4all.core.ecu.ecu_data import EcuData


@pytest.mark.parametrize(
    ("response", "bitscount", "expected"),
    [
        ("72 0B", 16, "0b72"),
        ("11 22 33", 24, "332211"),
        ("11 22 33 44", 32, "44332211"),
    ],
)
def test_get_hex_value_little_endian_reverses_bytes(response, bitscount, expected):
    data = EcuData({"bitscount": bitscount})
    item = DataItem({"firstbyte": 1, "endian": "Little"}, "")

    assert data.getHexValue(response, item, "Big") == expected


def test_get_hex_value_data_item_endian_overrides_request_endian():
    data = EcuData({"bitscount": 16})
    little_item = DataItem({"firstbyte": 1, "endian": "Little"}, "")
    big_item = DataItem({"firstbyte": 1, "endian": "Big"}, "")

    assert data.getHexValue("72 0B", little_item, "Big") == "0b72"
    assert data.getHexValue("72 0B", big_item, "Little") == "720b"


def test_get_display_value_decodes_signed_little_endian_sensor_value():
    data = EcuData({"bitscount": 16, "bytescount": 2, "scaled": True, "signed": True})
    item = DataItem({"firstbyte": 1, "endian": "Little"}, "Atmospheric_pressure")

    assert data.getDisplayValue("D9 03", item, "Big") == "985"


def test_get_hex_value_decodes_demo_21a2_value_at_byte_seven():
    data = EcuData({"bitscount": 16})
    item = DataItem({"firstbyte": 7, "endian": "Little"}, "")
    response = "61 A2 00 00 00 00 72 0B" + " 00" * 62

    assert data.getHexValue(response, item, "Big") == "0b72"


def test_get_hex_value_little_endian_respects_bit_offset():
    data = EcuData({"bitscount": 8})
    item = DataItem(
        {"firstbyte": 1, "bitoffset": 7, "endian": "Little"},
        "",
    )

    assert data.getHexValue("FF 01", item, "Big") == "fe"
    assert data.getHexValue("FF", item, "Big") is None


@pytest.mark.parametrize(
    "scaling",
    [
        {"step": 0.1, "format": "0.0"},
        {"step": 0.4, "format": "0.0"},
        {"step": 0.05, "format": "0.00"},
        {"divideby": 100.0, "format": "0.00"},
        {"step": 0.75, "offset": -48.0, "format": "0.00"},
        {"signed": True},
        {"signed": True, "divideby": 10.0, "format": "0.0"},
    ],
)
@pytest.mark.parametrize("endian", ["Big", "Little"])
def test_set_value_keeps_a_displayed_scaled_value(scaling, endian):
    data = EcuData({"bitscount": 8, "scaled": True, **scaling})
    item = DataItem({"firstbyte": 1, "endian": endian}, "")

    for raw in range(256):
        stream = ["%02X" % raw]
        displayed = data.getDisplayValue(stream[0], item, "Big")
        assert data.setValue(displayed, ["00"], item, "Big") == stream


@pytest.mark.parametrize("bits, response, expected", [
    (8, "FF", "-1"), (12, "FF F0", "-1"), (12, "7F F0", "2047"), (16, "FF 9C", "-100"),
    (24, "FF FF FE", "-2"), (32, "FF FF FF 9C", "-100"), (32, "00 00 00 64", "100")])
def test_signed_value_of_any_length(bits, response, expected):
    data = EcuData({"bitscount": bits, "bytescount": -(-bits // 8), "scaled": True, "signed": True})
    item = DataItem({"firstbyte": 1}, "")

    assert data.getDisplayValue(response, item, "Big") == expected
    stream = response.split()
    empty = stream[:-1] + ["%02X" % (int(stream[-1], 16) & (0xFF >> (bits % 8 or 8)))]
    assert data.setValue(expected, empty, item, "Big") == stream


def test_lists_of_signed_data():
    data = EcuData({"bitscount": 8, "signed": True, "lists": {"-1": "Invalid", "254": "Absent", "1": "Present"}})
    item = DataItem({"firstbyte": 1}, "")

    for raw, text in (("FF", "Invalid"), ("FE", "Absent"), ("01", "Present")):
        assert data.getDisplayValue(raw, item, "Big") == text
        assert data.setValue(data.getItemValue(text), ["00"], item, "Big") == [raw]
    # One bit: 1 is also its sign
    data = EcuData({"bitscount": 1, "signed": True, "lists": {"0": "No", "1": "Yes"}})
    assert data.getDisplayValue("80", item, "Big") == "Yes"


@pytest.mark.parametrize("properties, value", [
    ({"bitscount": 8}, "1FF"), ({"bitscount": 4}, "10"), ({"bytescount": 2, "bitscount": 16, "bytesascii": True}, "a\u20ac")])
def test_set_value_refuses_text_and_hexadecimal_that_do_not_fit(properties, value):
    """The first bits were written, which are another value"""
    item = DataItem({"firstbyte": 1}, "")

    assert EcuData(properties).setValue(value, ["00", "00"], item, "Big") is None


def test_set_value_writes_negative_values_as_twos_complement():
    data = EcuData({"bitscount": 16, "bytescount": 2, "scaled": True, "signed": True, "divideby": 10.0})
    item = DataItem({"firstbyte": 1}, "")

    assert data.setValue("-10", ["00", "00"], item, "Big") == ["FF", "9C"]


@pytest.mark.parametrize(
    ("signed", "value"),
    [(False, "256"), (False, "-1"), (True, "256"), (True, "-129")],
)
def test_set_value_refuses_scaled_values_that_do_not_fit(signed, value):
    data = EcuData({"bitscount": 8, "scaled": True, "signed": signed})
    item = DataItem({"firstbyte": 1}, "")

    assert data.setValue(value, ["12"], item, "Big") is None
