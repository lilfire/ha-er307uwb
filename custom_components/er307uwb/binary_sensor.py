"""Connectivity sensors."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ER307ConfigEntry
from .entity import ER307Entity, setup_tape_platform
from .hub import ER307Hub, Tape


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ER307ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    def factory(hub: ER307Hub, tape: Tape):
        return [TapeConnected(hub, tape, "connected"), BridgeConnected(hub, tape, "bridge_connected")]

    setup_tape_platform(entry.runtime_data, entry, async_add_entities, factory)


class TapeConnected(ER307Entity, BinarySensorEntity):
    """On while the tape is awake and connected to the bridge."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    @property
    def is_on(self) -> bool:
        return self.hub.bridge_connected and self.tape.connected


class BridgeConnected(ER307Entity, BinarySensorEntity):
    """On while Home Assistant is connected to the bridge agent."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        return self.hub.bridge_connected
