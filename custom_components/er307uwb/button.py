"""Session buttons: skip the current part, restart the session."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ER307ConfigEntry
from .entity import ER307Entity, setup_tape_platform


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ER307ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    setup_tape_platform(
        entry.runtime_data,
        entry,
        async_add_entities,
        lambda hub, tape: [SkipButton(hub, tape, "skip"), RestartButton(hub, tape, "restart")],
    )


class SkipButton(ER307Entity, ButtonEntity):
    _attr_icon = "mdi:skip-next"

    async def async_press(self) -> None:
        self.hub.skip(self.tape.address)


class RestartButton(ER307Entity, ButtonEntity):
    _attr_icon = "mdi:restart"

    async def async_press(self) -> None:
        self.hub.restart(self.tape.address)
