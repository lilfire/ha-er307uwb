"""Sensors: one per body part, last measurement, live length and session state."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import ER307ConfigEntry
from .const import DOMAIN
from .entity import ER307Entity, setup_tape_platform
from .hub import ER307Hub, Tape
from .session import STATE_ACTIVE, STATE_DONE, STATE_IDLE


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ER307ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    def factory(hub: ER307Hub, tape: Tape) -> list[SensorEntity]:
        entities: list[SensorEntity] = [PartSensor(hub, tape, part) for part in hub.parts]
        entities += [
            LastMeasurementSensor(hub, tape, "last_measurement"),
            LiveLengthSensor(hub, tape, "live_length"),
            SessionSensor(hub, tape, "session"),
        ]
        return entities

    setup_tape_platform(entry.runtime_data, entry, async_add_entities, factory)


class _RecordedSensor(ER307Entity, RestoreSensor):
    """Shows a recorded value; survives restarts."""

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _seen_seq = 0

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (data := await self.async_get_last_sensor_data()) is not None:
            self._attr_native_value = data.native_value
        if (state := await self.async_get_last_state()) is not None:
            self._attr_extra_state_attributes = {
                k: v for k, v in state.attributes.items() if k in ("measured_at", "source", "part")
            }
        self._seen_seq = self.tape.last.seq if self.tape.last else 0

    def _accept(self, part: str | None) -> bool:
        raise NotImplementedError

    @callback
    def _handle_update(self) -> None:
        rec = self.tape.last
        if rec is not None and rec.seq != self._seen_seq:
            self._seen_seq = rec.seq
            if self._accept(rec.part):
                self._attr_native_value = rec.length_cm
                self._attr_extra_state_attributes = {
                    "measured_at": rec.measured_at.isoformat(),
                    "source": rec.source,
                    "part": rec.part,
                }
        super()._handle_update()


class PartSensor(_RecordedSensor):
    """Latest measurement of one body part."""

    _attr_icon = "mdi:tape-measure"

    def __init__(self, hub: ER307Hub, tape: Tape, part: str) -> None:
        super().__init__(hub, tape, f"part_{part}")
        self._attr_translation_key = part
        self.part = part

    def _accept(self, part: str | None) -> bool:
        return part == self.part


class LastMeasurementSensor(_RecordedSensor):
    """Latest measurement of any part (or outside a session)."""

    _attr_icon = "mdi:tape-measure"
    # Mixes different body parts, so long-term statistics would be meaningless.
    _attr_state_class = None

    def _accept(self, part: str | None) -> bool:
        return True


class LiveLengthSensor(ER307Entity, SensorEntity):
    """Current tape length while the tape is awake."""

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.CENTIMETERS
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:tape-measure"

    @property
    def available(self) -> bool:
        return self.hub.bridge_connected and self.tape.connected

    @property
    def native_value(self) -> float | None:
        return self.tape.live_cm


class SessionSensor(ER307Entity, SensorEntity):
    """Guided session state. Its attributes drive the dashboard card."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [STATE_IDLE, STATE_ACTIVE, STATE_DONE]
    _attr_icon = "mdi:human-male-height"

    @property
    def native_value(self) -> str:
        return self.tape.session.state

    def _entity_id(self, domain: str, key: str) -> str | None:
        return er.async_get(self.hass).async_get_entity_id(
            domain, DOMAIN, f"{self.tape.address}_{key}"
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self.tape.session
        last = self.tape.last
        connected = self.hub.bridge_connected and self.tape.connected
        remaining = None if connected else s.remaining()
        return {
            "idle_at": (
                (dt_util.utcnow() + timedelta(seconds=remaining)).isoformat()
                if remaining is not None
                else None
            ),
            "timeout_s": s.timeout_s,
            "current_part": s.current_part,
            "progress": s.progress,
            "total": len(s.parts),
            "connected": connected,
            "live_cm": self.tape.live_cm,
            "measured_in_session": dict(s.measured),
            "last_part": last.part if last else None,
            "last_cm": last.length_cm if last else None,
            "parts": [
                {"key": p, "entity_id": self._entity_id("sensor", f"part_{p}")}
                for p in s.parts
            ],
            "live_entity_id": self._entity_id("sensor", "live_length"),
            "select_entity_id": self._entity_id("select", "current_part"),
            "skip_entity_id": self._entity_id("button", "skip"),
            "restart_entity_id": self._entity_id("button", "restart"),
        }
