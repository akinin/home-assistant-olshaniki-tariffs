"""Poll GIS ZhKH and retain the last validated tariff per resource."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import date, timedelta
import logging
from uuid import UUID
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from aiohttp import ClientError, ClientTimeout

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from openpyxl.utils.exceptions import InvalidFileException

from .archive import Tariff, read_rates
from .const import ARCHIVE_DOWNLOAD, ARCHIVE_INDEX, DOMAIN

_LOGGER = logging.getLogger(__name__)
_FIRST_VERIFIED_PERIOD = "2026-10-01"
_RESOURCES = ("gas", "electricity")


class TariffCoordinator(DataUpdateCoordinator):
    """Refresh source data, then publish only validated prices to existing helpers."""

    def __init__(self, hass: HomeAssistant, entry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=timedelta(hours=6))
        self.settings = entry.data | entry.options
        self.store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self.archive_id: str | None = None
        self.archive_day: str | None = None
        self.tariffs: dict[str, Tariff] = {}
        self.row_errors: dict[str, str] = {}
        self.session = async_get_clientsession(hass)

    async def _async_setup(self) -> None:
        stored = await self.store.async_load() or {}
        self.archive_id = stored.get("archive_id")
        self.archive_day = stored.get("archive_day")
        self.tariffs = {resource: Tariff(**record) for resource, record in stored.get("tariffs", {}).items()}
        self.row_errors = stored.get("row_errors", {})

    async def _get(self, url: str, limit: int, **kwargs) -> bytes:
        async with self.session.get(url, timeout=ClientTimeout(total=70), allow_redirects=False, **kwargs) as response:
            if response.status != 200:
                raise ValueError(f"ГИС ЖКХ вернула HTTP {response.status}")
            if response.content_length is not None and response.content_length > limit:
                raise ValueError("ГИС ЖКХ вернула слишком большой ответ")
            data = bytearray()
            async for chunk in response.content.iter_chunked(262144):
                data.extend(chunk)
                if len(data) > limit:
                    raise ValueError("ГИС ЖКХ вернула слишком большой ответ")
        return bytes(data)

    async def _refresh_archive(self, today: date) -> None:
        token = await self._get(ARCHIVE_INDEX, 256, headers={"Accept": "application/json"})
        archive_id = str(UUID(token.decode().strip().strip('"')))
        if archive_id == self.archive_id and today.isoformat() == self.archive_day:
            return
        data = await self._get(ARCHIVE_DOWNLOAD, 65_000_000, params={"context": "tariff-exports", "uid": archive_id})
        tariffs, errors = await self.hass.async_add_executor_job(read_rates, data, today)
        for resource, tariff in tariffs.items():
            previous = self.tariffs.get(resource)
            minimum = previous.starts if previous else _FIRST_VERIFIED_PERIOD
            if tariff.starts < minimum:
                errors[resource] = "Выгрузка предлагает отменённый тариф из более раннего периода"
                continue
            self.tariffs[resource] = tariff
        self.archive_id = archive_id
        self.archive_day = today.isoformat()
        self.row_errors = errors
        await self.store.async_save({
            "archive_id": self.archive_id,
            "archive_day": self.archive_day,
            "tariffs": {key: asdict(value) for key, value in self.tariffs.items()},
            "row_errors": self.row_errors,
        })

    async def _sync_helpers(self) -> dict[str, str]:
        issues = {}
        gas = self.tariffs.get("gas")
        electricity = self.tariffs.get("electricity")
        for setting, tariff, key in (
            ("gas_helper", gas, "heating"),
            ("day_helper", electricity, "day_1"),
            ("night_helper", electricity, "night_1"),
        ):
            if tariff is None:
                continue
            entity_id = self.settings[setting]
            target = self.hass.states.get(entity_id)
            price = float(tariff.rates[key])
            if target is None or not target.attributes.get("min", 1) <= price <= target.attributes.get("max", 0):
                issues[entity_id] = "Помощник недоступен или ставка вне его диапазона"
                continue
            try:
                unchanged = abs(float(target.state) - price) < 1e-8
            except ValueError:
                unchanged = False
            if not unchanged:
                try:
                    await self.hass.services.async_call("input_number", "set_value", {"entity_id": entity_id, "value": price}, blocking=True)
                except HomeAssistantError as err:
                    issues[entity_id] = str(err)
        return issues

    async def _async_update_data(self) -> dict:
        now = dt_util.now()
        today = now.date()
        errors = {}
        try:
            await self._refresh_archive(today)
        except (ClientError, asyncio.TimeoutError, ValueError, BadZipFile, InvalidFileException, ParseError, KeyError) as err:
            errors["source"] = str(err) or type(err).__name__
        errors.update(self.row_errors)
        errors.update(await self._sync_helpers())
        expiring = {}
        for resource in _RESOURCES:
            tariff = self.tariffs.get(resource)
            if tariff and tariff.ends:
                days_left = (date.fromisoformat(tariff.ends) - today).days
                if days_left <= 7:
                    expiring[resource] = days_left
            if not tariff or expiring.get(resource, 0) < 0:
                ir.async_create_issue(
                    self.hass, DOMAIN, f"missing_{resource}", is_fixable=False,
                    severity=ir.IssueSeverity.WARNING, translation_key="missing_tariff",
                    translation_placeholders={"resource": {"gas": "газ", "electricity": "электричество"}[resource]},
                )
            else:
                ir.async_delete_issue(self.hass, DOMAIN, f"missing_{resource}")
        return {
            "tariffs": self.tariffs.copy(), "archive_id": self.archive_id, "checked_at": now.isoformat(),
            "errors": errors, "days_until_expiry": expiring,
        }
