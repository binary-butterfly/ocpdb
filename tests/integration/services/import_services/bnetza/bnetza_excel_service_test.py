"""
Open ChargePoint DataBase OCPDB
Copyright (C) 2024 binary butterfly GmbH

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

from pathlib import Path
from unittest.mock import ANY

from requests_mock import Mocker

from webapp.common.sqlalchemy import SQLAlchemy
from webapp.dependencies import dependencies
from webapp.models import Connector, Evse, Location
from webapp.models.charging_station import ChargingStation
from webapp.models.connector import ConnectorFormat, ConnectorType, PowerType
from webapp.models.evse import EvseStatus, PresenceStatus
from webapp.services.import_services.bnetza import BnetzaExcelImportService


def test_bnetza_excel_import(db: SQLAlchemy, requests_mock: Mocker) -> None:
    """
    Test for the BnetzaImportService.

    Checks the total number of imported datasets
    (should be 94 locations, 189 evses and 226 connectors more than before),
    and a sample of the imported data's content.

    If you update the bnetza.xlsx, please don't put the full file in there, but cut at a reasonable amount of lines.
    When writing this test, we limited the file to line 119 included.
    """

    bnetza_import_service: BnetzaExcelImportService = dependencies.get_import_services().importer_by_uid['bnetza_excel']

    bnetza_file_path = Path(Path(__file__).parent, 'bnetza.xlsx')
    with bnetza_file_path.open('rb') as bnetza_file:
        requests_mock.get(
            'https://www.bundesnetzagentur.de/DE/Fachthemen/ElektrizitaetundGas/E-Mobilitaet/DL'
            '/Ladesaeuleninfrastruktur.xlsx',
            content=bnetza_file.read(),
        )

    bnetza_import_service.load_and_save_from_web()

    assert db.session.query(Location).count() == 94
    assert db.session.query(Evse).count() == 189
    assert db.session.query(Connector).count() == 226

    location = db.session.query(Location).first()

    assert location.to_dict() == {
        'id': '1',
        'original_id': '81d943a159d326f16932',
        'source': 'bnetza',
        'name': None,
        'address': 'Ennabeurer Weg',
        'postal_code': '72535',
        'city': 'Heroldstatt',
        'state': None,
        'country': 'DEU',
        'official_region_code': None,
        'coordinates': {
            'lat': 48.442398,
            'lon': 9.659075,
            'latitude': 48.442398,
            'longitude': 9.659075,
        },
        'directions': None,
        'related_locations': None,
        'parking_type': None,
        'publish': True,
        'time_zone': 'Europe/Berlin',
        'last_updated': ANY,
        'modified_at': ANY,
        'terms_and_conditions': None,
        'charging_when_closed': None,
        'energy_mix': None,
        'help_phone': None,
        'has_in_person_support': False,
        'facilities': [],
        'facility_description': '',
    }

    evses = (
        db.session
        .query(Evse)
        .join(ChargingStation, ChargingStation.id == Evse.charging_station_id)
        .filter(ChargingStation.location_id == 1)
        .all()
    )

    assert len(evses)
    assert evses[0].to_dict() == {
        'uid': '1',
        'original_uid': 'BNETZA*81d943a159d326f16932*0*1',
        'evse_id': 'BNETZA*81d943a159d326f16932*0*1',
        'status': EvseStatus.STATIC,
        'presence': PresenceStatus.PRESENT,
        'physical_reference': None,
        'last_updated': ANY,
        'modified_at': ANY,
        'status_last_updated': ANY,
        'max_reservation': None,
        'parking_restrictions': [],
        'terms_and_conditions': None,
        'calibration_info_url': None,
        'related_resources': None,
    }

    connectors = db.session.query(Connector).filter(Connector.evse_id == 1).all()

    assert len(connectors) == 1

    assert connectors[0].to_dict() == {
        'id': '1',
        'original_id': '81d943a159d326f16932-0-1-0',
        'standard': ConnectorType.IEC_62196_T2,
        'format': ConnectorFormat.SOCKET,
        'power_type': PowerType.AC_3_PHASE,
        'max_voltage': 400,
        'max_amperage': 230,
        'max_electric_power': 22000,
        'last_updated': ANY,
        'modified_at': ANY,
        'terms_and_conditions': None,
    }
