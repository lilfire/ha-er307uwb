"""Runtime state for one bridge: its tapes and their guided sessions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .bridge_client import BridgeClient
from .const import (
    CONF_AUTO_STABLE,
    CONF_BRIDGE_ID,
    CONF_MIN_CHANGE,
    CONF_MIN_LENGTH,
    CONF_PARTS,
    CONF_SESSION_TIMEOUT,
    CONF_STABLE_SECONDS,
    CONF_TOKEN,
    DEFAULT_AUTO_STABLE,
    DEFAULT_MIN_CHANGE,
    DEFAULT_MIN_LENGTH,
    DEFAULT_PARTS,
    DEFAULT_SESSION_TIMEOUT,
    DEFAULT_STABLE_SECONDS,
    DOMAIN,
    EVENT_MEASUREMENT,
)
from .session import MeasureSession

_LOGGER = logging.getLogger(__name__)

TICK_INTERVAL = timedelta(seconds=5)


@dataclass
class Recorded:
    """A measurement stored on a body part."""

    seq: int
    part: str | None
    length_cm: float
    source: str
    measured_at: datetime


@dataclass
class Tape:
    address: str
    name: str
    session: MeasureSession
    connected: bool = False
    live_cm: float | None = None
    last: Recorded | None = None
    seq: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


class ER307Hub:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.bridge_id: str = entry.data[CONF_BRIDGE_ID]
        opts = entry.options
        self.parts: list[str] = list(opts.get(CONF_PARTS) or DEFAULT_PARTS)
        self.session_timeout_s = float(opts.get(CONF_SESSION_TIMEOUT, DEFAULT_SESSION_TIMEOUT)) * 60
        self.bridge_connected = False
        self.bridge_device_id: str | None = None
        self.tapes: dict[str, Tape] = {}
        for address, name in entry.data.get("tapes", {}).items():
            self._make_tape(address, name)
        self.client = BridgeClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            entry.data[CONF_TOKEN],
            on_message=self._on_message,
            on_connection=self._on_connection,
            on_auth_failed=lambda: entry.async_start_reauth(hass),
            hello_payload=self._config_payload,
        )

    # --------------------------------------------------------------- signals
    @property
    def signal_new_tape(self) -> str:
        return f"{DOMAIN}_{self.entry.entry_id}_new_tape"

    def signal_tape(self, address: str) -> str:
        return f"{DOMAIN}_{self.entry.entry_id}_{address}"

    @callback
    def _update(self, tape: Tape) -> None:
        async_dispatcher_send(self.hass, self.signal_tape(tape.address))

    # -------------------------------------------------------------- lifecycle
    @callback
    def async_register_bridge(self) -> None:
        """Create the bridge device. Must run before the tape entities are added."""
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.entry.entry_id,
            identifiers={(DOMAIN, self.bridge_id)},
            name=self.entry.title,
            manufacturer="er307-bridge",
            model="Bluetooth bridge agent",
        )
        self.bridge_device_id = device.id

    async def async_start(self) -> None:
        self.entry.async_create_background_task(
            self.hass, self.client.run(), f"{DOMAIN} bridge {self.entry.title}"
        )
        self.entry.async_on_unload(
            async_track_time_interval(self.hass, self._tick, TICK_INTERVAL)
        )

    async def async_stop(self) -> None:
        await self.client.stop()

    def _config_payload(self) -> dict[str, Any]:
        o = self.entry.options
        return {
            "type": "config",
            "auto_stable": o.get(CONF_AUTO_STABLE, DEFAULT_AUTO_STABLE),
            "stable_seconds": o.get(CONF_STABLE_SECONDS, DEFAULT_STABLE_SECONDS),
            "min_length_cm": o.get(CONF_MIN_LENGTH, DEFAULT_MIN_LENGTH),
            "min_change_cm": o.get(CONF_MIN_CHANGE, DEFAULT_MIN_CHANGE),
        }

    # ------------------------------------------------------------ bridge msgs
    def _make_tape(self, address: str, name: str) -> Tape:
        tape = Tape(address, name, MeasureSession(self.parts, self.session_timeout_s))
        self.tapes[address] = tape
        return tape

    @callback
    def _on_connection(self, connected: bool) -> None:
        self.bridge_connected = connected
        for tape in self.tapes.values():
            if not connected:
                tape.connected = False
                tape.live_cm = None
            self._update(tape)

    @callback
    def _on_message(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        address = str(msg.get("address", "")).upper()
        if not address:
            return
        tape = self.tapes.get(address)
        if tape is None:
            tape = self._make_tape(address, msg.get("name") or "ER307UWB")
            tapes = {**self.entry.data.get("tapes", {}), address: tape.name}
            self.hass.config_entries.async_update_entry(
                self.entry, data={**self.entry.data, "tapes": tapes}
            )
            async_dispatcher_send(self.hass, self.signal_new_tape, address)

        if kind == "tape":
            was_connected = tape.connected
            tape.connected = bool(msg.get("connected"))
            tape.live_cm = msg.get("live_cm") if tape.connected else None
            if tape.connected and not was_connected:
                tape.session.on_tape_awake()
            elif tape.connected or was_connected:
                # still awake, or just fell asleep: the timeout counts from now
                tape.session.touch()
            self._update(tape)
        elif kind == "measurement":
            self._record(tape, float(msg["length_cm"]), str(msg.get("source", "device")))

    @callback
    def _record(self, tape: Tape, length_cm: float, source: str) -> None:
        min_length = float(self.entry.options.get(CONF_MIN_LENGTH, DEFAULT_MIN_LENGTH))
        if length_cm < min_length:
            # Confirm with the tape retracted = skip the current body part.
            tape.session.on_skip_confirm()
            _LOGGER.debug("%s: confirm at %.2f cm -> skip", tape.address, length_cm)
            self._update(tape)
            return
        part = tape.session.on_measurement(length_cm)
        tape.seq += 1
        tape.last = Recorded(tape.seq, part, length_cm, source, dt_util.utcnow())
        _LOGGER.debug("%s: %.2f cm -> %s", tape.address, length_cm, part)
        device = dr.async_get(self.hass).async_get_device_by_identifier(
            (DOMAIN, tape.address), self.entry.entry_id
        )
        self.hass.bus.async_fire(
            EVENT_MEASUREMENT,
            {
                "device_id": device.id if device else None,
                "address": tape.address,
                "part": part,
                "length_cm": length_cm,
                "source": source,
            },
        )
        self._update(tape)

    # --------------------------------------------------------------- actions
    @callback
    def skip(self, address: str) -> None:
        tape = self.tapes[address]
        tape.session.skip()
        self._update(tape)

    @callback
    def restart(self, address: str) -> None:
        tape = self.tapes[address]
        tape.session.restart()
        self._update(tape)

    @callback
    def select_part(self, address: str, part: str) -> None:
        tape = self.tapes[address]
        tape.session.select(part)
        self._update(tape)

    @callback
    def _tick(self, _now) -> None:
        for tape in self.tapes.values():
            if tape.connected:
                tape.session.touch()  # awake tape never times out ...
            if tape.session.tick():   # ... but "done" still clears after a few seconds
                self._update(tape)
