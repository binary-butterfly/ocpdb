"""
Open ChargePoint DataBase OCPDB
Copyright (C) 2026 binary butterfly GmbH

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU Affero General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
"""

from datetime import datetime, timezone

from validataclass.validators import DataclassValidator

from webapp.models.enums import TariffDimensionType
from webapp.services.import_services.datex2.v3_5.datex2_v3_5_json_static_mapper import Datex2V35JSONStaticMapper
from webapp.services.import_services.datex2.v3_7.datex2_v3_7_json_static_mapper import Datex2V37JSONStaticMapper
from webapp.shared.datex2.v3_5_json_static.models.energy_rate_input import EnergyRateInput as EnergyRateV35Input
from webapp.shared.datex2.v3_7.shared.energy_rate_input import EnergyRateInput as EnergyRateV37Input

ENERGY_RATE_DATA = {
    'idG': 'rate-1',
    'ratePolicy': {'value': 'adHoc'},
    'lastUpdated': datetime(2026, 10, 1, tzinfo=timezone.utc).isoformat(),
    'applicableCurrency': ['EUR'],
    'energyPrice': [
        {'priceType': {'value': 'pricePerKWh'}, 'value': 0.59},
        {'priceType': {'value': 'pricePerMinute'}, 'value': 0.1},
        {'priceType': {'value': 'flatRate'}, 'value': 1.5},
    ],
}


def _assert_price_components(price_components: list) -> None:
    assert [price_component.type for price_component in price_components] == [
        TariffDimensionType.ENERGY,
        TariffDimensionType.TIME,
        TariffDimensionType.FLAT,
    ]
    # OCPI TIME prices are per hour, DATEX2 prices per minute, so they have to be multiplied by 60
    assert [float(price_component.price) for price_component in price_components] == [0.59, 6.0, 1.5]


def test_v3_5_price_per_minute_is_converted_to_price_per_hour() -> None:
    energy_rate = DataclassValidator(EnergyRateV35Input).validate(ENERGY_RATE_DATA)
    tariff_update = Datex2V35JSONStaticMapper()._map_energy_rate(energy_rate, 'tariff-1', 'datex2_test')

    _assert_price_components([element.price_components[0] for element in tariff_update.elements])


def test_v3_7_price_per_minute_is_converted_to_price_per_hour() -> None:
    # DATEX2 3.7 requires a priceGroupIndex at every energy price
    energy_rate_data = {
        **ENERGY_RATE_DATA,
        'energyPrice': [
            {**energy_price, 'priceGroupIndex': index}
            for index, energy_price in enumerate(ENERGY_RATE_DATA['energyPrice'])
        ],
    }
    energy_rate = DataclassValidator(EnergyRateV37Input).validate(energy_rate_data)
    tariff_update = Datex2V37JSONStaticMapper()._map_energy_rate(energy_rate, 'tariff-1', 'datex2_test')

    _assert_price_components([element.price_components[0] for element in tariff_update.elements])
