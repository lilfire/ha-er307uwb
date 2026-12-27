"""Base entity for a tape measure behind a bridge."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .hub import ER307Hub, Tape


class ER307Entity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hub: ER307Hub, tape: Tape, key: str) -> None:
        self.hub = hub
        self.tape = tape
        self._attr_unique_id = f"{tape.address}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, tape.address)},
            connections={(CONNECTION_BLUETOOTH, tape.address)},
            name=tape.name,
            manufacturer="Welland",
            model="ER307UWB",
            via_device=(DOMAIN, hub.bridge_id),
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self.hub.signal_tape(self.tape.address), self._handle_update
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()


def setup_tape_platform(
    hub: ER307Hub,
    entry,
    async_add_entities,
    factory: Callable[[ER307Hub, Tape], list[Entity]],
) -> None:
    """Add entities for known tapes now and for new tapes when the bridge reports them."""
    for tape in list(hub.tapes.values()):
        async_add_entities(factory(hub, tape))

    @callback
    def _new_tape(address: str) -> None:
        async_add_entities(factory(hub, hub.tapes[address]))

    entry.async_on_unload(async_dispatcher_connect(hub.hass, hub.signal_new_tape, _new_tape))
