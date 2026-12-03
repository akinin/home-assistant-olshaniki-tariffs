"""Read residential gas and ordinary rural electricity rates from GIS ZhKH."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import BytesIO
import re
from zipfile import ZipFile

from openpyxl import load_workbook

REGION = "41000000"
WORKBOOK = "Ленинградская область.xlsx"
GAS_KIND = "розничная цена на газ, реализуемый населению"
POWER_KIND = "тариф на электрическую энергию (мощность), поставляемую населению и приравненным к нему категориям потребителей"
RURAL = "население, проживающее в сельских населенных пунктах, и приравненные к нему категории потребителей"
GAS_HEATING = "на отопление или отопление с одновременным использованием газа"
FIELDS = (
    "Наименование нормативного правового акта, утверждающего тариф",
    "Территория, на которой применяется тариф",
    "Тариф применяется для всех организаций, осуществляющих деятельность на указанной территории",
    "Наименование регулируемой организации",
    "Вид тарифа",
    "Период действия",
    "Тариф является льготным",
    "Описание дифференцированной цены",
    "Величина тарифа (ставки тарифа)",
    "Идентификатор тарифа",
)
RATE_KEYS = {f"{zone}_{band}" for zone in ("day", "night") for band in range(1, 4)}
BANDS = {"первого": 1, "второго": 2, "третьего": 3}


@dataclass(frozen=True)
class Tariff:
    """One published tariff and its rates, in rubles per meter unit."""

    starts: str
    ends: str | None
    order: str
    rates: dict[str, str]


def normalize(value: object) -> str:
    return " ".join(str(value or "").casefold().replace("ё", "е").split())


def period(value: str) -> tuple[str, str | None]:
    match = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s*[-–—]\s*(\d{4}-\d{2}-\d{2}|по наст\. время)", normalize(value))
    if not match:
        raise ValueError(f"Неизвестный формат периода: {value}")
    starts, ends = match.groups()
    date.fromisoformat(starts)
    if ends == "по наст. время":
        return starts, None
    if date.fromisoformat(ends) < date.fromisoformat(starts):
        raise ValueError(f"Некорректный период: {value}")
    return starts, ends


def price(value: str, unit: str, divisor: int = 1) -> str:
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)\s+р\./" + re.escape(unit), normalize(value))
    if not match:
        raise ValueError(f"Неизвестная единица или ставка: {value}")
    number = Decimal(match[1].replace(",", ".")) / divisor
    if number <= 0:
        raise ValueError(f"Неположительная ставка: {value}")
    return format(number, "f")


def electricity_key(description: str) -> str | None:
    if not description.startswith(RURAL) or "по двум зонам суток" not in description:
        return None
    # Read the rate label separately from the lengthy consumer-category description.
    label = description.rsplit("по двум зонам суток", 1)[1]
    zone = re.search(r"\b(дневная|ночная) зона\b", label)
    band = re.search(r"для (первого|второго|третьего) диапазона", label)
    if not zone or not band:
        raise ValueError("Не удалось определить зону суток или диапазон")
    return f"{'day' if zone[1] == 'дневная' else 'night'}_{BANDS[band[1]]}"


def read_rates(data: bytes, today: date) -> tuple[dict[str, Tariff], dict[str, str]]:
    """Select the newest matching rows whose effective date covers today."""
    with ZipFile(BytesIO(data)) as archive:
        workbook_info = archive.getinfo(WORKBOOK)
        if workbook_info.file_size > 5_000_000:
            raise ValueError("Региональная книга превышает допустимый размер")
        workbook_data = archive.read(workbook_info)
    with ZipFile(BytesIO(workbook_data)) as sheet_archive:
        if sum(item.file_size for item in sheet_archive.infolist()) > 60_000_000:
            raise ValueError("Распакованная книга превышает допустимый размер")
    workbook = load_workbook(BytesIO(workbook_data), read_only=True, data_only=True)
    try:
        rows = workbook["Тарифы"].values
        header = next(rows)
        columns = [header.index(field) for field in FIELDS]
        return select_rows((tuple(row[index] for index in columns) for row in rows), today.isoformat())
    finally:
        workbook.close()


def select_rows(rows, today: str) -> tuple[dict[str, Tariff], dict[str, str]]:
    """Validate complete tariff groups and reject conflicting rows."""
    groups = {resource: defaultdict(dict) for resource in ("gas", "electricity")}
    errors = {}
    for order, area, common, supplier, kind, dates, discount, detail, amount, identifier in rows:
        if str(area).split(" - ", 1)[0].strip() != REGION or normalize(discount) != "нет":
            continue
        kind, description = normalize(kind), normalize(detail)
        resource = None
        if kind == GAS_KIND and "газпром межрегионгаз санкт-петербург" in normalize(supplier):
            if description.startswith(GAS_HEATING):
                resource = "gas"
        elif kind == POWER_KIND and normalize(common) == "да":
            if description.startswith(RURAL) and "по двум зонам суток" in description:
                resource = "electricity"
        if resource is None:
            continue
        try:
            starts, ends = period(dates)
            if starts > today or (ends and ends < today):
                continue
            if not identifier or not order:
                raise ValueError("У записи отсутствует идентификатор или приказ")
            group = groups[resource][starts, ends, str(order), identifier]
            if resource == "gas":
                key, value = "heating", price(amount, "тысяча кубических метров", 1000)
            else:
                key, value = electricity_key(description), price(amount, "киловатт-час")
            if key in group and Decimal(group[key]) != Decimal(value):
                raise ValueError("Расходятся цены для одной ставки")
            group[key] = value
        except ValueError as err:
            errors[resource] = str(err)

    tariffs = {}
    for resource, candidates in groups.items():
        if resource in errors:
            continue
        if not candidates:
            errors[resource] = "В выгрузке отсутствует действующая запись для выбранной категории"
            continue
        starts = max(key[0] for key in candidates)
        newest = [Tariff(start, end, order, rates) for (start, end, order, _), rates in candidates.items() if start == starts]
        expected = {"heating"} if resource == "gas" else RATE_KEYS
        if any(tariff != newest[0] or tariff.rates.keys() != expected for tariff in newest):
            errors[resource] = "Последние записи неполны или противоречат друг другу"
            continue
        tariffs[resource] = newest[0]
    return tariffs, errors
