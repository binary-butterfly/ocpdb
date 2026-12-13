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

import re
from http import HTTPStatus
from unittest.mock import ANY

from tests.integration.helpers import OpenApiFlaskClient, capture_statements
from tests.integration.model_generators.evse import get_full_evse_1, get_full_evse_2
from tests.integration.model_generators.location import get_location_1
from tests.integration.model_generators.source import SOURCE_UID_1
from tests.integration.model_generators.tariff import get_tariff_1, get_tariff_2, get_tariff_association
from webapp.common.sqlalchemy import SQLAlchemy
from webapp.models.enums import TariffAudience


def test_get_ocpi_30_tariff_associations(
    db: SQLAlchemy,
    public_test_client: OpenApiFlaskClient,
) -> None:
    tariff = get_tariff_1()
    db.session.add(tariff)
    db.session.flush()

    ta1 = get_tariff_association(uid='TA-1', tariff=tariff)
    ta2 = get_tariff_association(uid='TA-2', tariff=tariff)
    db.session.add_all([ta1, ta2])
    db.session.commit()

    response = public_test_client.get(path='/api/public/ocpi/3.0/tariff-associations')
    assert response.status_code == HTTPStatus.OK
    assert response.json['total_count'] == 2
    assert len(response.json['items']) == 2


def test_get_ocpi_30_tariff_association(
    db: SQLAlchemy,
    public_test_client: OpenApiFlaskClient,
) -> None:
    tariff = get_tariff_1()
    db.session.add(tariff)
    db.session.flush()

    ta = get_tariff_association(tariff=tariff, audience=TariffAudience.AD_HOC_PAYMENT)
    db.session.add(ta)
    db.session.commit()

    response = public_test_client.get(path='/api/public/ocpi/3.0/tariff-associations/1')
    assert response.status_code == HTTPStatus.OK
    assert response.json == {
        'id': '1',
        'original_id': 'TA-1',
        'source': SOURCE_UID_1,
        'tariff_id': '1',
        'audience': 'AD_HOC_PAYMENT',
        'evses': [],
        'connectors': [],
        'start_date_time': ANY,
        'last_updated': ANY,
        'modified_at': ANY,
    }


def test_get_ocpi_30_tariff_association_with_evse(
    db: SQLAlchemy,
    public_test_client: OpenApiFlaskClient,
) -> None:
    location = get_location_1(evses=[get_full_evse_1()])
    db.session.add(location)
    db.session.flush()

    tariff = get_tariff_1()
    db.session.add(tariff)
    db.session.flush()

    evse = location.charging_pool[0].evses[0]
    ta = get_tariff_association(tariff=tariff, evses=[evse])
    db.session.add(ta)
    db.session.commit()

    response = public_test_client.get(path='/api/public/ocpi/3.0/tariff-associations/1')
    assert response.status_code == HTTPStatus.OK
    assert len(response.json['evses']) == 1
    assert response.json['evses'][0] == {'evse_uid': str(evse.id)}
    assert response.json['connectors'] == []


def test_get_ocpi_30_tariff_associations_filter_by_tariff_id(
    db: SQLAlchemy,
    test_client: OpenApiFlaskClient,
) -> None:
    tariff1 = get_tariff_1()
    tariff2 = get_tariff_2()
    db.session.add_all([tariff1, tariff2])
    db.session.flush()

    ta1 = get_tariff_association(uid='TA-1', tariff=tariff1)
    ta2 = get_tariff_association(uid='TA-2', tariff=tariff2)
    db.session.add_all([ta1, ta2])
    db.session.commit()

    response = test_client.get(path=f'/api/public/ocpi/3.0/tariff-associations?tariff_id={tariff1.id}')
    assert response.status_code == HTTPStatus.OK
    assert response.json['total_count'] == 1
    assert response.json['items'][0]['tariff_id'] == str(tariff1.id)


def test_get_ocpi_30_tariff_association_not_found(
    db: SQLAlchemy,
    test_client: OpenApiFlaskClient,
) -> None:
    response = test_client.get(path='/api/public/ocpi/3.0/tariff-associations/999')
    assert response.status_code == HTTPStatus.NOT_FOUND


def test_get_ocpi_30_tariff_associations_with_evses_and_connectors(
    db: SQLAlchemy,
    public_test_client: OpenApiFlaskClient,
) -> None:
    tariff = get_tariff_1()
    db.session.add(tariff)
    db.session.flush()

    location = get_location_1(evses=[get_full_evse_1(), get_full_evse_2()])
    db.session.add(location)
    db.session.flush()
    evse_1, evse_2 = location.charging_pool[0].evses
    connector_2 = evse_2.connectors[0]

    db.session.add_all([
        get_tariff_association(uid='TA-1', tariff=tariff, evses=[evse_1, evse_2]),
        get_tariff_association(uid='TA-2', tariff=tariff, evses=[evse_2], connectors=[connector_2]),
        get_tariff_association(uid='TA-3', tariff=tariff),
    ])
    db.session.commit()

    response = public_test_client.get(path='/api/public/ocpi/3.0/tariff-associations')

    assert response.status_code == HTTPStatus.OK
    assert response.json['total_count'] == 3
    items_by_original_id = {item['original_id']: item for item in response.json['items']}
    assert items_by_original_id['TA-1']['evses'] == [
        {'evse_uid': str(evse_id)} for evse_id in sorted([evse_1.id, evse_2.id])
    ]
    assert items_by_original_id['TA-1']['connectors'] == []
    assert items_by_original_id['TA-2']['evses'] == [{'evse_uid': str(evse_2.id)}]
    assert items_by_original_id['TA-2']['connectors'] == [{'connector_id': str(connector_2.id)}]
    assert items_by_original_id['TA-3']['evses'] == []
    assert items_by_original_id['TA-3']['connectors'] == []


def test_get_ocpi_30_tariff_associations_loads_just_evse_ids(
    db: SQLAlchemy,
    public_test_client: OpenApiFlaskClient,
) -> None:
    """
    Tariff associations render just the ids of their EVSEs, so the ids are read from the link table, without loading
    the EVSEs or the tariff.
    """
    tariff = get_tariff_1()
    db.session.add(tariff)
    db.session.flush()

    evse = get_full_evse_1()
    evse.tariff_associations = [get_tariff_association(uid='TA-1', tariff=tariff)]
    db.session.add(get_location_1(evses=[evse]))
    db.session.commit()

    with capture_statements(db) as statements:
        response = public_test_client.get(path='/api/public/ocpi/3.0/tariff-associations')

    assert response.status_code == HTTPStatus.OK
    assert response.json['items'][0]['evses'] == [{'evse_uid': str(evse.id)}]
    evse_statements = [statement for statement in statements if 'evse_tariff_association' in statement]
    assert len(evse_statements) == 1
    assert not re.search(r'\bevse\b(?!_)', evse_statements[0])
    assert not [statement for statement in statements if re.search(r'\bFROM tariff\b(?!_)', statement)]
