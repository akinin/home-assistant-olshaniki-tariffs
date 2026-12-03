"""Expose tariffs and the latest registry check as Home Assistant entities."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ARCHIVE_DOWNLOAD, RANGE_SOURCE, REGISTRY


async def async_setup_entry(_hass, entry, async_add_entities):
    coordinator = entry.runtime_data
    async_add_entities([
        ElectricityTariff(coordinator, entry.entry_id),
        GasTariff(coordinator, entry.entry_id),
        TariffCheck(coordinator, entry.entry_id),
    ])


class TariffEntity(CoordinatorEntity, SensorEntity):
    """Shared metadata for the live tariff entities."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_{self.suggested_object_id}"

    @property
    def archive_url(self) -> str:
        archive_id = self.coordinator.data["archive_id"]
        if not archive_id:
            return REGISTRY
        return f"{ARCHIVE_DOWNLOAD}?context=tariff-exports&uid={archive_id}"

    def tariff_attributes(self, tariff) -> dict:
        if tariff is None:
            return {}
        return {"effective_from": tariff.starts, "effective_to": tariff.ends, "authority_order": tariff.order, "registry_url": REGISTRY}


class ElectricityTariff(TariffEntity):
    """The selected two-zone tariff table for all three ranges."""

    _attr_name = "Тарифы Ольшаники — электричество"
    _attr_icon = "mdi:transmission-tower"

    @property
    def suggested_object_id(self) -> str:
        return "olshaniki_electricity_schedule"

    @property
    def native_value(self) -> str | None:
        tariff = self.coordinator.data["tariffs"].get("electricity")
        return tariff.starts if tariff else None

    @property
    def extra_state_attributes(self) -> dict:
        tariff = self.coordinator.data["tariffs"].get("electricity")
        if not tariff:
            return {}
        return self.tariff_attributes(tariff) | {
            "rates": {key: float(value) for key, value in tariff.rates.items()},
            "first_limit_kwh": self.coordinator.settings["first_limit"],
            "second_limit_kwh": self.coordinator.settings["second_limit"],
            "range_source": RANGE_SOURCE,
        }


class GasTariff(TariffEntity):
    """The natural gas price for residential heating."""

    _attr_name = "Тарифы Ольшаники — газ"
    _attr_native_unit_of_measurement = "RUB/m³"
    _attr_icon = "mdi:gas-burner"
    _attr_suggested_display_precision = 5

    @property
    def suggested_object_id(self) -> str:
        return "olshaniki_gas_tariff"

    @property
    def native_value(self) -> float | None:
        tariff = self.coordinator.data["tariffs"].get("gas")
        return float(tariff.rates["heating"]) if tariff else None

    @property
    def extra_state_attributes(self) -> dict:
        return self.tariff_attributes(self.coordinator.data["tariffs"].get("gas"))


class TariffCheck(TariffEntity):
    """Summarize registry, validity, and helper synchronization problems."""

    _attr_name = "Тарифы Ольшаники — проверка"
    _attr_icon = "mdi:clipboard-check-outline"

    @property
    def suggested_object_id(self) -> str:
        return "olshaniki_tariff_check"

    @property
    def native_value(self) -> str:
        data = self.coordinator.data
        if data["errors"] or any(days < 0 for days in data["days_until_expiry"].values()):
            return "attention"
        return "expiring" if data["days_until_expiry"] else "ok"

    @property
    def extra_state_attributes(self) -> dict:
        return {key: self.coordinator.data[key] for key in ("checked_at", "errors", "days_until_expiry")} | {"archive_url": self.archive_url}
