"""'Measure now' selector: the body part the next Confirm will be stored on."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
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
    setup_tape_platform(
        entry.runtime_data,
        entry,
        async_add_entities,
        lambda hub, tape: [CurrentPartSelect(hub, tape, "current_part")],
    )


class CurrentPartSelect(ER307Entity, SelectEntity):
    _attr_icon = "mdi:human-male-height-variant"

    def __init__(self, hub: ER307Hub, tape: Tape, key: str) -> None:
        super().__init__(hub, tape, key)
        self._attr_options = list(hub.parts)

    @property
    def current_option(self) -> str | None:
        return self.tape.session.current_part

    async def async_select_option(self, option: str) -> None:
        self.hub.select_part(self.tape.address, option)
