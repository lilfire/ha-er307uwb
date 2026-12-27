"""FitDays ER307UWB smart body tape measure, via the er307-bridge agent."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .hub import ER307Hub

PLATFORMS = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SELECT, Platform.SENSOR]

type ER307ConfigEntry = ConfigEntry[ER307Hub]


async def async_setup_entry(hass: HomeAssistant, entry: ER307ConfigEntry) -> bool:
    hub = ER307Hub(hass, entry)
    entry.runtime_data = hub
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await hub.async_start()
    options_snapshot = dict(entry.options)

    async def _on_update(hass: HomeAssistant, updated: ER307ConfigEntry) -> None:
        # entry.data changes (new tape seen) must not reload; options changes do.
        if dict(updated.options) != options_snapshot:
            await hass.config_entries.async_reload(updated.entry_id)

    entry.async_on_unload(entry.add_update_listener(_on_update))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ER307ConfigEntry) -> bool:
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
    return unloaded
