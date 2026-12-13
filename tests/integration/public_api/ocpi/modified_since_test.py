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
from http import HTTPStatus

import pytest

from tests.integration.helpers import OpenApiFlaskClient
from tests.integration.model_generators.connector import get_dc_connector
from tests.integration.model_generators.evse import get_full_evse_1, get_full_evse_2, get_full_evse_3
from tests.integration.model_generators.location import get_location_1, get_location_2
from tests.integration.model_generators.tariff import get_tariff_1, get_tariff_2, get_tariff_association
from webapp.common.sqlalchemy import SQLAlchemy
from webapp.models import ChargingStation, Connector, Evse, Location, Tariff, TariffAssociation

OLD_MODIFIED = datetime(2025, 1, 1, tzinfo=timezone.utc)
NEW_MODIFIED = datetime(2025, 5, 1, tzinfo=timezone.utc)
MODIFIED_SINCE = '2025-03-01T00:00:00Z'


def set_location_modified(location: Location, modified: datetime) -> Location:
    location.modified = modified
    for charging_station in location.charging_pool:
        charging_station.modified = modified
        for evse in charging_station.evses:
            evse.modified = modified
            for connector in evse.connectors:
                connector.modified = modified
    return location


def add_test_data(db: SQLAlchemy) -> None:
    db.session.add_all([
        set_location_modified(get_location_1(evses=[get_full_evse_1()]), OLD_MODIFIED),
        set_location_modified(get_location_2(evses=[get_full_evse_2()]), NEW_MODIFIED),
    ])

    old_tariff = get_tariff_1(modified=OLD_MODIFIED)
    new_tariff = get_tariff_2(modified=NEW_MODIFIED)
    db.session.add_all([old_tariff, new_tariff])
    db.session.flush()
    db.session.add_all([
        get_tariff_association(uid='TA-1', tariff=old_tariff, modified=OLD_MODIFIED),
        get_tariff_association(uid='TA-2', tariff=new_tariff, modified=NEW_MODIFIED),
    ])
    db.session.commit()


@pytest.mark.parametrize(
    'path',
    [
        '/api/public/ocpi/2.2/locations',
        '/api/public/ocpi/2.2/evses',
        '/api/public/ocpi/2.2/connectors',
        '/api/public/ocpi/2.2/tariffs',
        '/api/public/ocpi/3.0/locations',
        '/api/public/ocpi/3.0/charge-stations',
        '/api/public/ocpi/3.0/evses',
        '/api/public/ocpi/3.0/connectors',
        '/api/public/ocpi/3.0/tariffs',
        '/api/public/ocpi/3.0/tariff-associations',
    ],
)
def test_modified_since(db: SQLAlchemy, test_client: OpenApiFlaskClient, path: str) -> None:
    add_test_data(db)

    response = test_client.get(path=path)
    assert response.status_code == HTTPStatus.OK
    assert len(response.json['items']) == 2
    assert {item['modified_at'][:10] for item in response.json['items']} == {'2025-01-01', '2025-05-01'}

    response = test_client.get(path=path, query_string={'modified_since': MODIFIED_SINCE})
    assert response.status_code == HTTPStatus.OK
    assert len(response.json['items']) == 1
    assert response.json['items'][0]['modified_at'][:10] == '2025-05-01'

    # The filter is inclusive
    response = test_client.get(path=path, query_string={'modified_since': '2025-05-01T00:00:00Z'})
    assert response.status_code == HTTPStatus.OK
    assert len(response.json['items']) == 1


def test_modified_at_omitted_at_strict(db: SQLAlchemy, public_test_client: OpenApiFlaskClient) -> None:
    add_test_data(db)

    response = public_test_client.get(path='/api/public/ocpi/3.0/locations', query_string={'strict': 'true'})
    assert response.status_code == HTTPStatus.OK
    for location in response.json['items']:
        assert 'modified_at' not in location


def get_old_location(db: SQLAlchemy) -> Location:
    location = set_location_modified(
        get_location_1(evses=[get_full_evse_1(), get_full_evse_2()]),
        OLD_MODIFIED,
    )
    db.session.add(location)
    db.session.commit()
    return location


def test_connector_change_propagates_to_parents(db: SQLAlchemy) -> None:
    location = get_old_location(db)
    changed_evse, unchanged_evse = location.charging_pool[0].evses

    changed_evse.connectors[0].max_voltage = 230
    db.session.commit()

    assert db.session.get(Connector, changed_evse.connectors[0].id).modified > OLD_MODIFIED
    assert db.session.get(Evse, changed_evse.id).modified > OLD_MODIFIED
    assert db.session.get(ChargingStation, location.charging_pool[0].id).modified > OLD_MODIFIED
    assert db.session.get(Location, location.id).modified > OLD_MODIFIED

    assert db.session.get(Evse, unchanged_evse.id).modified == OLD_MODIFIED
    assert db.session.get(Connector, unchanged_evse.connectors[0].id).modified == OLD_MODIFIED


def test_added_and_removed_children_propagate_to_parents(db: SQLAlchemy) -> None:
    location = get_old_location(db)
    evse = location.charging_pool[0].evses[0]

    evse.connectors = [get_dc_connector()]
    db.session.commit()

    assert db.session.get(Evse, evse.id).modified > OLD_MODIFIED
    assert db.session.get(Location, location.id).modified > OLD_MODIFIED

    with db.session.no_autoflush:
        set_location_modified(location, OLD_MODIFIED)
    db.session.commit()

    kept_evse = location.charging_pool[0].evses[1]
    location.charging_pool[0].evses = [kept_evse, get_full_evse_3()]
    db.session.commit()

    assert db.session.get(ChargingStation, location.charging_pool[0].id).modified > OLD_MODIFIED
    assert db.session.get(Location, location.id).modified > OLD_MODIFIED
    assert db.session.get(Evse, kept_evse.id).modified == OLD_MODIFIED


def test_charging_station_change_propagates_to_evses(db: SQLAlchemy) -> None:
    location = get_old_location(db)
    charging_station = location.charging_pool[0]

    charging_station.floor_level = '2'
    db.session.commit()

    assert db.session.get(Location, location.id).modified > OLD_MODIFIED
    for evse in charging_station.evses:
        assert db.session.get(Evse, evse.id).modified > OLD_MODIFIED
        assert db.session.get(Connector, evse.connectors[0].id).modified == OLD_MODIFIED


def test_unchanged_values_keep_modified(db: SQLAlchemy) -> None:
    location = get_old_location(db)
    evse = location.charging_pool[0].evses[0]

    evse.status = evse.status
    evse.last_updated = evse.last_updated
    location.charging_pool[0].evses = list(location.charging_pool[0].evses)
    db.session.commit()

    assert db.session.get(Evse, evse.id).modified == OLD_MODIFIED
    assert db.session.get(ChargingStation, location.charging_pool[0].id).modified == OLD_MODIFIED
    assert db.session.get(Location, location.id).modified == OLD_MODIFIED


def test_tariff_change_propagates_to_tariff_associations(db: SQLAlchemy) -> None:
    tariff = get_tariff_1(modified=OLD_MODIFIED)
    db.session.add(tariff)
    db.session.flush()
    tariff_association = get_tariff_association(tariff=tariff, modified=OLD_MODIFIED)
    db.session.add(tariff_association)
    db.session.commit()

    tariff.currency = 'CHF'
    db.session.commit()

    assert db.session.get(Tariff, tariff.id).modified > OLD_MODIFIED
    assert db.session.get(TariffAssociation, tariff_association.id).modified > OLD_MODIFIED
