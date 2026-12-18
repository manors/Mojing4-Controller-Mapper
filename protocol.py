"""Mojing4 (BaoFeng MoJing 4) BLE GATT protocol parser."""

from dataclasses import dataclass

DEVICE_MAC = "00:A0:50:18:27:0A"
DEVICE_NAME = "Mojing4"

SERVICE_INPUT_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
CHAR_INPUT_UUID = "0000fff4-0000-1000-8000-00805f9b34fb"
CHAR_BATTERY_UUID = "00002a19-0000-1000-8000-00805f9b34fb"


@dataclass(frozen=True)
class Mojing4State:
    """Decoded state from a single 16-byte Mojing4 notification."""

    x: int  # 0 (left) .. 128 (center) .. 255 (right)
    y: int  # 0 (up)   .. 128 (center) .. 255 (down)
    ok: bool
    back: bool
    menu: bool


def parse_mojing4_packet(data: bytes) -> Mojing4State:
    """Parse a 16-byte Mojing4 notification payload into Mojing4State."""
    if len(data) != 16 or data[0] != 0xA1 or data[1] != 0xC4:
        raise ValueError(f"Invalid Mojing4 packet: {data.hex()}")

    x_hi = (
        (((data[13] >> 3) & 1) << 5)
        | (((data[12] >> 3) & 1) << 4)
        | (((data[11] >> 3) & 1) << 3)
        | (((data[10] >> 3) & 1) << 2)
        | (((data[9] >> 3) & 1) << 1)
        | ((data[8] >> 3) & 1)
    )
    y_hi = (
        ((data[13] & 1) << 5)
        | ((data[12] & 1) << 4)
        | ((data[11] & 1) << 3)
        | ((data[10] & 1) << 2)
        | ((data[9] & 1) << 1)
        | (data[8] & 1)
    )

    x = (x_hi << 2) | ((data[2] >> 3) & 0x03)
    y = (y_hi << 2) | ((data[3] >> 3) & 0x03)

    return Mojing4State(
        x=x,
        y=y,
        ok=bool((data[8] >> 1) & 1),
        back=bool((data[9] >> 1) & 1),
        menu=bool(data[3] & 1),
    )
