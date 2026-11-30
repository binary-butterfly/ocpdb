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

import json
from decimal import Decimal
from pathlib import Path

from validataclass.validators import DataclassValidator

from webapp.models.enums import TariffAudience, TariffDimensionType
from webapp.services.import_services.datex2.v3_5.datex2_v3_5_json_static_mapper import Datex2V35JSONStaticMapper
from webapp.services.import_services.datex2.v3_7.datex2_v3_7_json_static_mapper import Datex2V37JSONStaticMapper
from webapp.services.import_services.models import EvseUpdate, LocationUpdate
from webapp.shared.datex2.v3_5_json_static.models.energy_infrastructure_site_input import (
    EnergyInfrastructureSiteInput,
)
from webapp.shared.datex2.v3_7.static.energy_infrastructure_station_input import (
    EnergyInfrastructureStationInput as EnergyInfrastructureStationV37Input,
)

# A Tesla site reduced to one station with two charging points. Tesla sets the energy rate at the station only.
TESLA_SITE_PATH = Path(Path(__file__).parent, 'data', 'datex2_tesla_static_site.json')


def _load_tesla_site() -> dict:
    with TESLA_SITE_PATH.open() as tesla_site_file:
        return json.load(tesla_site_file)


def _assert_tesla_tariff_associations(evses: list[EvseUpdate]) -> None:
    assert len(evses) == 2

    tariff_association_uids: set[str] = set()
    for evse in evses:
        assert len(evse.tariff_association) == 1
        tariff_association = evse.tariff_association[0]
        tariff_association_uids.add(tariff_association.uid)

        assert tariff_association.audience == TariffAudience.AD_HOC_PAYMENT
        assert tariff_association.tariff.currency == 'EUR'
        assert len(tariff_association.tariff.elements) == 5
        price_component = tariff_association.tariff.elements[0].price_components[0]
        assert price_component.type == TariffDimensionType.ENERGY
        assert float(price_component.price) == 0.55

    # The station rate is shared by all charging points, but every EVSE gets its own association
    assert len(tariff_association_uids) == 2


def test_v3_5_station_energy_rate_is_applied_to_all_evses() -> None:
    energy_infrastructure_site = DataclassValidator(EnergyInfrastructureSiteInput).validate(_load_tesla_site())

    location = Datex2V35JSONStaticMapper().map_energy_infrastructure_site_to_location(
        'datex2_tesla',
        energy_infrastructure_site,
    )

    assert location is not None
    assert len(location.charging_pool) == 1
    _assert_tesla_tariff_associations(location.charging_pool[0].evses)


def test_v3_5_charging_point_energy_rate_has_precedence_over_station() -> None:
    site_data = _load_tesla_site()
    station_data = site_data['energyInfrastructureStation'][0]
    station_data['refillPoint'][0]['aegiElectricChargingPoint']['electricEnergy'] = [
        {
            'energyRate': [
                {
                    'idG': 'charging-point-rate',
                    'ratePolicy': {'value': 'adHoc'},
                    'lastUpdated': '2026-10-01T00:00:00Z',
                    'applicableCurrency': ['EUR'],
                    'energyPrice': [{'priceType': {'value': 'pricePerKWh'}, 'value': 0.69}],
                },
            ],
        },
    ]
    energy_infrastructure_site = DataclassValidator(EnergyInfrastructureSiteInput).validate(site_data)

    location = Datex2V35JSONStaticMapper().map_energy_infrastructure_site_to_location(
        'datex2_tesla',
        energy_infrastructure_site,
    )

    evses = location.charging_pool[0].evses
    assert len(evses[0].tariff_association) == 1
    assert float(evses[0].tariff_association[0].tariff.elements[0].price_components[0].price) == 0.69
    assert len(evses[1].tariff_association) == 1
    assert float(evses[1].tariff_association[0].tariff.elements[0].price_components[0].price) == 0.55


def test_v3_7_station_energy_rate_is_applied_to_all_evses() -> None:
    station_data = _load_tesla_site()['energyInfrastructureStation'][0]
    electric_energies = station_data.pop('electricEnergy')
    for electric_energy in electric_energies:
        for energy_rate in electric_energy['energyRate']:
            for i, energy_price in enumerate(energy_rate['energyPrice']):
                energy_price['priceGroupIndex'] = i
    station_data['energyProduct'] = [{'aegiElectricEnergy': electric_energy} for electric_energy in electric_energies]
    energy_infrastructure_station = DataclassValidator(EnergyInfrastructureStationV37Input).validate(station_data)
    location = LocationUpdate(
        source='datex2_tesla',
        uid='tesla-site',
        lat=Decimal('48.0'),
        lon=Decimal('9.0'),
        time_zone='Europe/Berlin',
        charging_pool=[],
    )

    Datex2V37JSONStaticMapper()._apply_energy_infrastructure_stations(
        energy_infrastructure_station,
        location,
        'datex2_tesla',
    )

    assert len(location.charging_pool) == 1
    _assert_tesla_tariff_associations(location.charging_pool[0].evses)
