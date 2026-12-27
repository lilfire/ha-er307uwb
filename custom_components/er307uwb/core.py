"""Connection handling and measurement detection for the ER307UWB.

This module has no Home Assistant imports. The integration (device.py) and the
standalone test runner (tools/run_core.py) both drive this exact class, so what
is tested on the bench is what runs in Home Assistant. The only thing each host
supplies is the advertisement source: call `on_advertisement()` whenever the tape
is seen advertising.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import UTC, datetime
import logging
import time
from typing import Any

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection

from .protocol import NOTIFY_UUID, WRITE_UUID, Reading, build_settings_command, parse_frame

_LOGGER = logging.getLogger(__name__)

# Do not retry a failed connection more often than this while the device keeps advertising.
RECONNECT_COOLDOWN = 5.0
# Ignore repeated confirm frames closer together than this.
CONFIRM_DEBOUNCE = 0.6
# Delay between enabling notifications and sending settings (as the app does).
SETTINGS_DELAY = 0.3

SOURCE_DEVICE = "device"  # Confirm button on the tape (status 0xA1)
SOURCE_STABLE = "stable"  # length held still for stable_seconds


@dataclass(frozen=True, slots=True)
class Measurement:
    """A finished measurement."""

    length_cm: float
    measured_at: datetime
    source: str


class ER307Core:
    """Keeps a connection to the tape while it is awake and detects finished measurements.

    The tape only advertises while awake and falls asleep ~18 s after it was last
    used; GATT traffic does not keep it awake. Every advertisement seen while not
    connected triggers a connection attempt.
    """

    def __init__(
        self,
        address: str,
        name: str,
        *,
        stable_seconds: float,
        min_length_cm: float,
        min_change_cm: float,
        auto_stable: bool,
        on_update: Callable[[], None],
        on_measurement: Callable[[Measurement], None],
        create_task: Callable[[Coroutine[Any, Any, None]], asyncio.Task] | None = None,
        resolve_device: Callable[[], BLEDevice | None] | None = None,
    ) -> None:
        self.address = address
        self.name = name
        self.stable_seconds = stable_seconds
        self.min_length_cm = min_length_cm
        self.min_change_cm = min_change_cm
        self.auto_stable = auto_stable
        self._on_update = on_update
        self._on_measurement = on_measurement
        self._create_task = create_task or asyncio.create_task
        self._resolve_device = resolve_device
        self._loop = asyncio.get_running_loop()

        self.connected = False
        self.live: Reading | None = None
        self.last_measurement: Measurement | None = None

        self._client: BleakClient | None = None
        self._connect_task: asyncio.Task | None = None
        self._last_attempt = 0.0
        self._stopping = False

        self._candidate: float | None = None
        self._stable_timer: asyncio.TimerHandle | None = None
        self._armed = True
        self._last_confirm = 0.0

    # ---------------------------------------------------------------- connection
    def on_advertisement(self, ble_device: BLEDevice) -> None:
        """Call from the event loop whenever the tape is seen advertising."""
        if self._stopping or self.connected:
            return
        if self._connect_task and not self._connect_task.done():
            return
        if time.monotonic() - self._last_attempt < RECONNECT_COOLDOWN:
            return
        self._last_attempt = time.monotonic()
        self._connect_task = self._create_task(self._connect(ble_device))

    async def stop(self) -> None:
        """Stop and disconnect."""
        self._stopping = True
        self._cancel_stable_timer()
        if self._connect_task and not self._connect_task.done():
            self._connect_task.cancel()
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception:  # noqa: BLE001
                _LOGGER.debug("%s: error while disconnecting", self.address, exc_info=True)
            self._client = None

    async def _connect(self, ble_device: BLEDevice) -> None:
        if self._resolve_device is not None:
            ble_device = self._resolve_device() or ble_device
        _LOGGER.debug("%s: connecting", self.address)
        try:
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                self.name,
                disconnected_callback=self._on_disconnect,
                max_attempts=2,
                ble_device_callback=self._resolve_device,
            )
            await client.start_notify(NOTIFY_UUID, self._on_notify)
            self._client = client
            self.connected = True
            self._on_update()
            # Same as the FitDays+ app: wait 300 ms, then send settings + clock twice.
            await asyncio.sleep(SETTINGS_DELAY)
            now = datetime.now().astimezone()
            offset = now.utcoffset()
            command = build_settings_command(
                int(now.timestamp()),
                int(offset.total_seconds() // 60) if offset else 0,
            )
            for _ in range(2):
                await client.write_gatt_char(WRITE_UUID, command, response=True)
            _LOGGER.debug("%s: sent settings %s", self.address, command.hex(" "))
        except Exception as err:  # noqa: BLE001 - the tape often sleeps mid-connect
            _LOGGER.debug("%s: connect failed: %s", self.address, err)
            return
        if self._stopping:
            await client.disconnect()
            return
        _LOGGER.debug("%s: connected", self.address)

    def _on_disconnect(self, _client: BleakClient) -> None:
        self._loop.call_soon_threadsafe(self._handle_disconnect)

    def _handle_disconnect(self) -> None:
        if not self.connected:
            return
        _LOGGER.debug("%s: disconnected", self.address)
        self._client = None
        self.connected = False
        self.live = None
        # A length that was being held when the tape went to sleep still counts.
        if self._stable_timer is not None:
            self._cancel_stable_timer()
            self._stable_reached()
        self._candidate = None
        self._on_update()

    # ------------------------------------------------------------------ readings
    def _on_notify(self, _char: BleakGATTCharacteristic, data: bytearray) -> None:
        reading = parse_frame(bytes(data))
        if reading is None:
            _LOGGER.debug("%s: ignored frame %s", self.address, data.hex(" "))
            return
        self._loop.call_soon_threadsafe(self.handle_reading, reading)

    def handle_reading(self, reading: Reading) -> None:
        """Process one decoded frame (public for unit tests)."""
        changed = self.live is None or self.live.length_cm != reading.length_cm
        self.live = reading

        if reading.confirmed:
            now = time.monotonic()
            if now - self._last_confirm > CONFIRM_DEBOUNCE:
                self._last_confirm = now
                self._cancel_stable_timer()
                last = self.last_measurement
                # Only de-duplicate a Confirm that follows an automatic "stable"
                # recording of the same length. Repeated Confirms are deliberate
                # (e.g. Confirm at 0 cm = skip, several times in a row).
                already_recorded = (
                    not self._armed
                    and last is not None
                    and last.source == SOURCE_STABLE
                    and abs(reading.length_cm - last.length_cm) < self.min_change_cm
                )
                if not already_recorded:
                    self._emit(reading.length_cm, SOURCE_DEVICE)
        elif reading.length_cm != self._candidate:
            self._candidate = reading.length_cm
            self._cancel_stable_timer()
            last = self.last_measurement
            if reading.length_cm < self.min_length_cm or (
                last is not None
                and abs(reading.length_cm - last.length_cm) >= self.min_change_cm
            ):
                self._armed = True
            if self.auto_stable and self._armed and reading.length_cm >= self.min_length_cm:
                self._stable_timer = self._loop.call_later(
                    self.stable_seconds, self._stable_reached
                )

        if changed:
            self._on_update()

    def _stable_reached(self) -> None:
        self._stable_timer = None
        if self._candidate is not None and self._armed:
            self._emit(self._candidate, SOURCE_STABLE)

    def _cancel_stable_timer(self) -> None:
        if self._stable_timer is not None:
            self._stable_timer.cancel()
            self._stable_timer = None

    def _emit(self, length_cm: float, source: str) -> None:
        self._armed = False
        self.last_measurement = Measurement(length_cm, datetime.now(UTC), source)
        _LOGGER.debug("%s: measurement %.2f cm (%s)", self.address, length_cm, source)
        self._on_measurement(self.last_measurement)
        self._on_update()
