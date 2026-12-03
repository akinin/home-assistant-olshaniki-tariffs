"""Configuration for the Olshaniki tariff integration."""

DOMAIN = "olshaniki_tariffs"
ARCHIVE_INDEX = "https://dom.gosuslugi.ru/tariff/api/rest/services/public-tariffs/export-file"
ARCHIVE_DOWNLOAD = "https://dom.gosuslugi.ru/filestore/publicDownloadServlet"
REGISTRY = "https://dom.gosuslugi.ru/#!/public-tariff/communal-resources/search"
RANGE_SOURCE = "https://www.rks-energo.ru/fis-2/fl-raschety-i-oplata/"
PRICE_ENTITIES = {
    "gas_helper": "input_number.tsena_za_m3",
    "day_helper": "input_number.dnevnoi_tarif_za_elektrichestvo",
    "night_helper": "input_number.nochnoi_tarif_za_elektrichestvo",
}
DEFAULT_LIMITS = {"first_limit": 1500, "second_limit": 4500}
