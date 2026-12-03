"""Home Assistant integration for Olshaniki residential tariffs."""

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_change

from .coordinator import TariffCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry) -> bool:
    """Set up tariff polling and publishing."""
    if entry.title == "Тарифы Ольшаников":
        hass.config_entries.async_update_entry(entry, title="Тарифы Ольшаники")
    coordinator = TariffCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def refresh(_event) -> None:
        await coordinator.async_request_refresh()

    entry.async_on_unload(async_track_time_change(hass, refresh, hour=0, minute=5, second=0))
    if not hass.is_running:
        entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, refresh))
    return True


async def async_unload_entry(hass: HomeAssistant, entry) -> bool:
    """Unload the tariff entities and scheduled listeners."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
