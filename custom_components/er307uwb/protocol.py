"""BLE protocol for the FitDays / Welland ER307UWB smart body tape measure.

Pure Python, no Home Assistant imports, so it can be unit tested standalone.

The device streams 8-byte notifications on characteristic 0xFEB2 (service 0xFEB0)
about 5 times per second while awake. No commands or handshake are needed.

Frame layout::

    AC 53 <status> <val_hi> <val_lo> <unit> <unit2> <check>

    status   0xA0 = live reading, 0xA1 = confirmed reading
    value    unsigned 16-bit big-endian, hundredths of the display unit
    unit     09 00 = centimetres, anything else assumed to be inches
    check    low 6 bits = 0x20 + ((sum(bytes 0..6) + 1) & 0x1F);
             the upper 2 bits carry flags of unknown meaning (0x40 seen occasionally)

On connect the FitDays+ app (ICRulerGeneralWorker, device sub-type 3) enables
notifications, waits ~300 ms and writes a 20-byte settings command to 0xFEB1
twice (write with response). Captured from an Android HCI snoop log::

    AC 52 C0 <unit> <mode> <unix_time:u32 BE> <utc_offset_min:i16 BE> 00*8 <check>

    unit     1 = cm
    mode     1 = girth
    check    (sum(bytes 0..18) + 2) & 0xFF

Pressing Confirm makes the tape send ~4 frames with status 0xA1, then 0xA0 again.
"""

from __future__ import annotations

from dataclasses import dataclass

DEVICE_NAME = "ER307UWB"
SERVICE_UUID = "0000feb0-0000-1000-8000-00805f9b34fb"
NOTIFY_UUID = "0000feb2-0000-1000-8000-00805f9b34fb"
WRITE_UUID = "0000feb1-0000-1000-8000-00805f9b34fb"

CMD_HEADER = b"\xac\x52"
CMD_SETTINGS = 0xC0
SETTINGS_UNIT_CM = 1
SETTINGS_MODE_GIRTH = 1

HEADER = b"\xac\x53"
STATUS_LIVE = 0xA0
STATUS_CONFIRM = 0xA1
UNIT_CM = b"\x09\x00"
INCH_TO_CM = 2.54
MAX_LENGTH_CM = 300.0


@dataclass(frozen=True, slots=True)
class Reading:
    """A decoded notification."""

    length_cm: float
    display_value: float
    display_unit: str  # "cm" or "in"
    confirmed: bool
    flags: int


def checksum(frame: bytes) -> int:
    """Return the expected value of the low 6 bits of byte 7."""
    return 0x20 + ((sum(frame[:7]) + 1) & 0x1F)


def build_settings_command(
    unix_time: int,
    utc_offset_minutes: int,
    unit: int = SETTINGS_UNIT_CM,
    mode: int = SETTINGS_MODE_GIRTH,
) -> bytes:
    """Build the settings/time-sync command the app writes to FEB1 on connect."""
    body = (
        CMD_HEADER
        + bytes([CMD_SETTINGS, unit, mode])
        + (unix_time & 0xFFFFFFFF).to_bytes(4, "big")
        + utc_offset_minutes.to_bytes(2, "big", signed=True)
        + bytes(8)
    )
    return body + bytes([(sum(body) + 2) & 0xFF])


def parse_frame(data: bytes) -> Reading | None:
    """Decode a notification, returning None for anything that is not a valid frame."""
    if len(data) != 8 or data[:2] != HEADER:
        return None
    status = data[2]
    if status not in (STATUS_LIVE, STATUS_CONFIRM):
        return None
    if (data[7] & 0x3F) != checksum(data):
        return None
    display_value = int.from_bytes(data[3:5], "big") / 100
    if data[5:7] == UNIT_CM:
        unit, length_cm = "cm", display_value
    else:
        unit, length_cm = "in", display_value * INCH_TO_CM
    if length_cm > MAX_LENGTH_CM:
        return None
    return Reading(
        length_cm=round(length_cm, 2),
        display_value=display_value,
        display_unit=unit,
        confirmed=status == STATUS_CONFIRM,
        flags=data[7] & 0xC0,
    )
