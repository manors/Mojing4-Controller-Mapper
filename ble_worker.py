"""Background BLE worker using bleak with direct-attach fallback for Windows."""

import asyncio
import threading
from typing import Callable, Dict, List, Optional

from bleak import BleakClient, BleakScanner
from bleak.backends.device import BLEDevice

from protocol import (
    CHAR_BATTERY_UUID,
    CHAR_INPUT_UUID,
    Mojing4State,
    parse_mojing4_packet,
)


def scan_ble_devices_sync(timeout: float = 4.0) -> List[Dict[str, object]]:
    """Run a one-shot BLE scan synchronously (safe to call from a background thread)."""
    async def _scan() -> List[Dict[str, object]]:
        found = await BleakScanner.discover(timeout=timeout, return_adv=True)
        items: List[Dict[str, object]] = []
        for dev, adv in found.values():
            name = (dev.name or adv.local_name or "").strip() or "(Unknown)"
            rssi = getattr(adv, "rssi", None)
            items.append({
                "address": dev.address,
                "name": name,
                "rssi": rssi if rssi is not None else -999,
            })
        items.sort(key=lambda d: (d["name"] == "(Unknown)", -int(d["rssi"])))
        return items

    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(_scan())
    finally:
        loop.close()


class BleWorker:
    """Manages BLE connection to the configured device in a background asyncio thread."""

    def __init__(
        self,
        on_packet: Callable[[Mojing4State], None],
        on_status: Callable[[str, Optional[int]], None],
        target_address: str = "",
        target_name: str = "Mojing4",
    ) -> None:
        self._on_packet = on_packet
        self._on_status = on_status
        self._target_address = target_address.strip()
        self._target_name = target_name.strip()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._reconnect_event: Optional[asyncio.Event] = None
        self._wake_wait_event: Optional[asyncio.Event] = None

    def set_target(self, address: str, name: str = "") -> None:
        """Switch target BLE device and trigger immediate reconnect."""
        self._target_address = address.strip()
        self._target_name = name.strip()
        self._signal_loop()

    def _signal_loop(self) -> None:
        if self._loop and self._loop.is_running():
            if self._reconnect_event:
                self._loop.call_soon_threadsafe(self._reconnect_event.set)
            if self._wake_wait_event:
                self._loop.call_soon_threadsafe(self._wake_wait_event.set)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_thread, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop BLE worker."""
        self._stop_event.set()
        self._signal_loop()

    def _run_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._reconnect_event = asyncio.Event()
        try:
            self._loop.run_until_complete(self._main_loop())
        finally:
            self._loop.close()

    async def _find_device(self) -> Optional[BLEDevice]:
        addr = self._target_address.lower()
        name = self._target_name
        if not addr and not name:
            return None

        def _match(d, ad) -> bool:
            if addr and d.address and d.address.lower() == addr:
                return True
            if not addr and name:
                dname = (d.name or getattr(ad, "local_name", "") or "").strip()
                if dname == name:
                    return True
            return False

        return await BleakScanner.find_device_by_filter(_match, timeout=2.5)

    async def _main_loop(self) -> None:
        assert self._reconnect_event is not None
        while not self._stop_event.is_set():
            self._reconnect_event.clear()

            if not self._target_address and not self._target_name:
                self._on_status("unconfigured", None)
                try:
                    await asyncio.wait_for(self._reconnect_event.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    pass
                continue

            self._on_status("scanning", None)
            try:
                device = await self._find_device()
                if self._reconnect_event.is_set() or self._stop_event.is_set():
                    continue

                # Method B: If scan misses because Windows still holds an active
                # ConnectionStatus=Connected link (controller stops advertising),
                # construct BLEDevice directly to bypass BleakScanner and attach!
                if device is None and self._target_address:
                    device = BLEDevice(
                        address=self._target_address,
                        name=self._target_name or self._target_address,
                        details=None,
                    )

                if device is None:
                    await asyncio.sleep(0.3)
                    continue

                self._on_status("connecting", None)
                disconnected_event = asyncio.Event()
                self._wake_wait_event = disconnected_event

                def _on_disconnect(_client) -> None:
                    if self._loop and not self._loop.is_closed():
                        self._loop.call_soon_threadsafe(disconnected_event.set)

                async with BleakClient(
                    device,
                    disconnected_callback=_on_disconnect,
                    timeout=8.0,
                ) as client:
                    battery: Optional[int] = None
                    try:
                        raw_bat = await client.read_gatt_char(CHAR_BATTERY_UUID)
                        if raw_bat:
                            battery = int(raw_bat[0])
                    except Exception:
                        pass

                    def _handle_notify(_sender, data: bytearray) -> None:
                        try:
                            pkt = parse_mojing4_packet(bytes(data))
                            self._on_packet(pkt)
                        except ValueError:
                            pass

                    await client.start_notify(CHAR_INPUT_UUID, _handle_notify)
                    self._on_status("connected", battery)

                    while (
                        not self._stop_event.is_set()
                        and not disconnected_event.is_set()
                        and not self._reconnect_event.is_set()
                    ):
                        try:
                            await asyncio.wait_for(disconnected_event.wait(), timeout=0.5)
                        except asyncio.TimeoutError:
                            if not client.is_connected:
                                break
                self._wake_wait_event = None

            except Exception:
                pass

            if self._stop_event.is_set():
                break
            self._on_status("disconnected", None)
            if not self._reconnect_event.is_set():
                await asyncio.sleep(0.8)
