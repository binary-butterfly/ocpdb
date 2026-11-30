"""
Open ChargePoint DataBase OCPDB
Copyright (C) 2021 binary butterfly GmbH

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

import pytest

from webapp.dependencies import dependencies
from webapp.models import Source, SourceStatus
from webapp.services.import_services.base_import_service import BaseImportService
from webapp.services.import_services.models import SourceInfo


class RealtimeImportService(BaseImportService):
    """
    Minimal import service for a source providing static and realtime data
    """

    has_realtime_data: bool | None = True

    @property
    def source_info(self) -> SourceInfo:
        return SourceInfo(
            uid='test_source_uid',
            name='test_source',
            public_url='test_url',
            has_realtime_data=self.has_realtime_data,
        )

    def fetch_static_data(self): ...


class StaticOnlyImportService(RealtimeImportService):
    """
    Minimal import service for a source providing only static data
    """

    has_realtime_data = False


def build_service(service_class: type[RealtimeImportService]) -> RealtimeImportService:
    return service_class(
        **dependencies.get_base_service_dependencies(),
        location_repository=dependencies.get_location_repository(),
        evse_repository=dependencies.get_evse_repository(),
        connector_repository=dependencies.get_connector_repository(),
        business_repository=dependencies.get_business_repository(),
        image_repository=dependencies.get_image_repository(),
        source_repository=dependencies.get_source_repository(),
        official_region_code_repository=dependencies.get_official_region_code_repository(),
        tariff_repository=dependencies.get_tariff_repository(),
    )


@pytest.fixture
def realtime_import_service() -> RealtimeImportService:
    return build_service(RealtimeImportService)


@pytest.fixture
def static_only_import_service() -> RealtimeImportService:
    return build_service(StaticOnlyImportService)


def test_new_source_is_provisioned(db, realtime_import_service: RealtimeImportService):
    source = realtime_import_service.get_source()

    assert source.static_status == SourceStatus.PROVISIONED
    assert source.realtime_status == SourceStatus.PROVISIONED
    assert source.has_static_data is False


def test_new_static_only_source_has_disabled_realtime(db, static_only_import_service: RealtimeImportService):
    source = static_only_import_service.get_source()

    assert source.static_status == SourceStatus.PROVISIONED
    assert source.realtime_status == SourceStatus.DISABLED


def test_existing_static_only_source_gets_disabled_realtime(db, static_only_import_service: RealtimeImportService):
    source = Source(uid='test_source_uid')
    db.session.add(source)
    db.session.commit()
    assert source.realtime_status == SourceStatus.PROVISIONED

    static_only_import_service.update_source(source, static_error_count=0)

    assert source.static_status == SourceStatus.ACTIVE
    assert source.realtime_status == SourceStatus.DISABLED


def test_static_only_source_stays_disabled(db, static_only_import_service: RealtimeImportService):
    source = static_only_import_service.get_source()

    static_only_import_service.update_source(source, static_status=SourceStatus.FAILED)
    assert source.realtime_status == SourceStatus.DISABLED

    static_only_import_service.update_source(source, realtime_status=SourceStatus.ACTIVE)
    assert source.realtime_status == SourceStatus.DISABLED


def test_successful_static_import(db, realtime_import_service: RealtimeImportService):
    source = realtime_import_service.get_source()
    static_data_updated_at = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)

    realtime_import_service.update_source(
        source,
        static_error_count=2,
        static_data_updated_at=static_data_updated_at,
    )

    assert source.static_status == SourceStatus.ACTIVE
    assert source.static_error_count == 2
    assert source.static_data_updated_at == static_data_updated_at
    assert source.has_static_data is True
    assert source.realtime_status == SourceStatus.PROVISIONED


def test_static_status_without_error_count_sets_updated_at(db, realtime_import_service: RealtimeImportService):
    source = realtime_import_service.get_source()
    static_data_updated_at = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)

    realtime_import_service.update_source(
        source,
        static_status=SourceStatus.ACTIVE,
        static_data_updated_at=static_data_updated_at,
    )

    assert source.static_status == SourceStatus.ACTIVE
    assert source.static_data_updated_at == static_data_updated_at


def test_realtime_status_is_independent_of_static_status(db, realtime_import_service: RealtimeImportService):
    source = realtime_import_service.get_source()
    realtime_import_service.update_source(source, static_error_count=0)
    realtime_import_service.update_source(source, static_status=SourceStatus.FAILED)

    realtime_import_service.update_source(source, realtime_error_count=1)

    assert source.static_status == SourceStatus.FAILED
    assert source.realtime_status == SourceStatus.ACTIVE
    assert source.realtime_error_count == 1
    assert source.realtime_data_updated_at is not None
    # Data from the last successful static import is still present
    assert source.has_static_data is True


def test_failed_import_keeps_updated_at(db, realtime_import_service: RealtimeImportService):
    source = realtime_import_service.get_source()
    realtime_data_updated_at = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    realtime_import_service.update_source(
        source,
        realtime_error_count=0,
        realtime_data_updated_at=realtime_data_updated_at,
    )

    realtime_import_service.update_source(source, realtime_status=SourceStatus.FAILED)

    assert source.realtime_status == SourceStatus.FAILED
    assert source.realtime_data_updated_at == realtime_data_updated_at
