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

import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone

from celery.schedules import crontab

from webapp.common.contexts import TelemetryContext
from webapp.common.logging.models import LogMessageType
from webapp.common.remote_mixin import RemoteMixin
from webapp.models import Business, ChargingStation, Connector, Evse, Image, Location, Source, Tariff, TariffAssociation
from webapp.models.charging_station import ParkingSpace
from webapp.models.source import SourceStatus
from webapp.models.tariff import DisplayText, TariffElement, TariffEnergyMix, TariffPrice
from webapp.repositories import (
    ConnectorRepository,
    EvseRepository,
    LocationRepository,
    ObjectNotFoundException,
    OfficialRegionCodeRepository,
    SourceRepository,
    TariffRepository,
)
from webapp.repositories.business_repository import BusinessRepository
from webapp.repositories.image_repository import ImageRepository
from webapp.services.base_service import BaseService
from webapp.services.import_services.models import (
    ChargingStationUpdate,
    ConnectorUpdate,
    EvseRealtimeUpdate,
    EvseUpdate,
    ImageUpdate,
    LocationUpdate,
    SourceInfo,
    TariffAssociationUpdate,
    TariffUpdate,
)

logger = logging.getLogger(__name__)


class BaseImportService(BaseService, RemoteMixin, ABC):
    source_repository: SourceRepository
    location_repository: LocationRepository
    evse_repository: EvseRepository
    connector_repository: ConnectorRepository
    business_repository: BusinessRepository
    image_repository: ImageRepository
    official_region_code_repository: OfficialRegionCodeRepository
    tariff_repository: TariffRepository

    schedule: crontab | None = None
    required_config_keys: list[str] = []

    @property
    @abstractmethod
    def source_info(self) -> SourceInfo:
        pass

    @abstractmethod
    def fetch_static_data(self): ...

    def __init__(
        self,
        *args,
        source_repository: SourceRepository,
        location_repository: LocationRepository,
        evse_repository: EvseRepository,
        connector_repository: ConnectorRepository,
        business_repository: BusinessRepository,
        image_repository: ImageRepository,
        official_region_code_repository: OfficialRegionCodeRepository,
        tariff_repository: TariffRepository,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.source_repository = source_repository
        self.location_repository = location_repository
        self.evse_repository = evse_repository
        self.connector_repository = connector_repository
        self.business_repository = business_repository
        self.image_repository = image_repository
        self.official_region_code_repository = official_region_code_repository
        self.tariff_repository = tariff_repository

    def save_evse_updates(self, evse_updates: list[EvseUpdate | EvseRealtimeUpdate]):
        """
        Separated and optimized function for storing realtime EVSE updates
        """
        evses = self.evse_repository.fetch_evses_by_source_and_uids(
            self.source_info.uid,
            uids=[evse_update.uid for evse_update in evse_updates],
        )
        evses_by_uid: dict[str, Evse] = {evse.uid: evse for evse in evses}
        for evse_update in evse_updates:
            if evse_update.uid not in evses_by_uid:
                continue

            evse = evses_by_uid[evse_update.uid]
            if evse_update.status == evse.status:
                continue

            evse.last_updated = evse_update.last_updated or datetime.now(tz=timezone.utc)
            if evse.status_last_updated is None or evse.status != evse_update.status:
                evse.status_last_updated = (
                    evse_update.status_last_updated or evse_update.last_updated or datetime.now(tz=timezone.utc)
                )

            for key, value in evse_update.to_dict().items():
                if key in ['last_updated', 'status_last_updated']:
                    continue
                # A realtime update without EVSE ID must not remove the EVSE ID from the static data
                if key == 'evse_id' and value is None:
                    continue
                setattr(evse, key, value)

            # Charging station and location are only as fresh as their freshest EVSE, so lift the new timestamp up
            # the chain if it is newer.
            charging_station = evse.charging_station
            if evse.last_updated > charging_station.last_updated:
                charging_station.last_updated = evse.last_updated
            if charging_station.last_updated > charging_station.location.last_updated:
                charging_station.location.last_updated = charging_station.last_updated

            self.evse_repository.save_evse(evse, commit=False)

        self.evse_repository.session.commit()

    def save_location_updates(self, location_updates: list[LocationUpdate]):
        available_official_region_code_databases = self.official_region_code_repository.available_databases_by_country()

        # get old location ids
        old_location_ids = self.location_repository.fetch_location_ids_by_source(self.source_info.uid)

        # Business and Images are shared, so we just cache them to prevent sql queries
        businesses_by_name = {business.name: business for business in self.business_repository.fetch_businesses()}
        images_by_url = {image.external_url: image for image in self.image_repository.fetch_images()}

        tariffs = self.tariff_repository.fetch_tariffs_by_source(self.source_info.uid)
        tariffs_by_uid = {tariff.uid: tariff for tariff in tariffs}

        tariff_associations_by_uid: dict[str, TariffAssociation] = {}
        for tariff in tariffs:
            for tariff_association in tariff.tariff_associations:
                tariff_associations_by_uid[tariff_association.uid] = tariff_association

        # EVSE UIDs are critical because they are unique, so we fetch them related to location id in order to check them before saving
        # TODO: actually use this
        # evse_uids = {item[0]: item[1] for item in self.evse_repository.fetch_extended_evse_uids()}

        for location_update in location_updates:
            self.save_location_update(
                location_update=location_update,
                businesses_by_name=businesses_by_name,
                old_location_ids=old_location_ids,
                images_by_url=images_by_url,
                available_official_region_code_databases=available_official_region_code_databases,
                tariffs_by_uid=tariffs_by_uid,
                tariff_associations_by_uid=tariff_associations_by_uid,
            )

        # delete locations which are not part of the updated dataset anymore
        for old_location_id in old_location_ids:
            self.location_repository.delete_location(
                self.location_repository.fetch_location_by_id(old_location_id),
            )

        self.delete_obsolete_tariffs(location_updates, tariffs)

    def delete_obsolete_tariffs(self, location_updates: list[LocationUpdate], old_tariffs: list[Tariff]):
        """
        Delete the tariffs and tariff associations of the source which the dataset does not contain anymore.

        Tariffs do not belong to a location, so deleting the locations which vanished from a source leaves their
        tariffs behind. The same happens whenever a source changes the uid of a tariff, which is exactly what
        the tariff grouping does when the fees of a tariff change.
        """
        tariff_uids: set[str] = set()
        tariff_association_uids: set[str] = set()
        for location_update in location_updates:
            for charging_station_update in location_update.charging_pool:
                for evse_update in charging_station_update.evses:
                    for tariff_association_update in evse_update.tariff_association or []:
                        tariff_uids.add(tariff_association_update.tariff.uid)
                        tariff_association_uids.add(tariff_association_update.uid)

        for tariff in old_tariffs:
            if tariff.uid not in tariff_uids:
                self.tariff_repository.delete_tariff(tariff, commit=False)
                continue

            # Tariff associations are children of their tariff, so dropping an association from the tariff
            # deletes it - together with its links to EVSEs and connectors.
            remaining_tariff_associations = [
                tariff_association
                for tariff_association in tariff.tariff_associations
                if tariff_association.uid in tariff_association_uids
            ]
            if len(remaining_tariff_associations) != len(tariff.tariff_associations):
                tariff.tariff_associations = remaining_tariff_associations
                self.tariff_repository.save_tariff(tariff, commit=False)

        self.tariff_repository.session.commit()

    def save_location_update(
        self,
        location_update: LocationUpdate,
        businesses_by_name: dict[str, Business] | None = None,
        old_location_ids: list[int] | None = None,
        images_by_url: dict[str, Image] | None = None,
        available_official_region_code_databases: list[str] | None = None,
        tariffs_by_uid: dict[str, Tariff] | None = None,
        tariff_associations_by_uid: dict[str, TariffAssociation] | None = None,
    ):
        if tariffs_by_uid is None:
            tariffs_by_uid = {
                tariff.uid: tariff for tariff in self.tariff_repository.fetch_tariffs_by_source(self.source_info.uid)
            }
        try:
            location = self.location_repository.fetch_location_by_uid(
                self.source_info.uid,
                location_update.uid,
                include_children=True,
            )
        except ObjectNotFoundException:
            location = Location()

        location.last_updated = location_update.last_updated or datetime.now(tz=timezone.utc)

        for key, value in location_update.to_dict().items():
            if key in ['last_updated']:
                continue
            setattr(location, key, value)

        # Convert opening times dataclasses to dicts for JSON storage
        if location_update.regular_hours is not None:
            location.regular_hours = [rh.to_dict() for rh in location_update.regular_hours]
        if location_update.exceptional_openings is not None:
            location.exceptional_openings = [eo.to_dict() for eo in location_update.exceptional_openings]
        if location_update.exceptional_closings is not None:
            location.exceptional_closings = [ec.to_dict() for ec in location_update.exceptional_closings]
        if location_update.energy_mix is not None:
            location.energy_mix = location_update.energy_mix.to_dict() if location_update.energy_mix else None
        if location_update.max_power is not None:
            if location_update.max_power:
                location.max_power_unit = location_update.max_power.unit
                location.max_power_value = location_update.max_power.value
            else:
                location.max_power_unit = None
                location.max_power_value = None

        if location_update.parking_spaces is not None:
            location.parking_spaces = [
                ParkingSpace(
                    vehicle_types=ps.vehicle_types,
                    parking_space_count=ps.parking_space_count,
                    max_weight=ps.max_weight,
                    max_height=ps.max_height,
                    max_length=ps.max_length,
                    max_width=ps.max_width,
                    has_roof=ps.has_roof,
                    is_illuminated=ps.is_illuminated,
                    is_accessible=ps.is_accessible,
                )
                for ps in location_update.parking_spaces
            ]

        self.set_business(location, location_update, 'operator', businesses_by_name)
        self.set_business(location, location_update, 'suboperator', businesses_by_name)
        self.set_business(location, location_update, 'owner', businesses_by_name)
        self.set_image_list(location, location_update.images, images_by_url)

        old_charging_stations_by_uid = {
            charging_station.uid: charging_station for charging_station in location.charging_pool
        }
        new_charging_stations: list[ChargingStation] = []
        # New tariff associations are in the session right away, but new EVSEs only join it with the location in
        # save_location(). Lazy loads while building the tree, e.g. the old tariff associations of a stored EVSE,
        # would autoflush such an association with a link to an EVSE SQLAlchemy does not know yet.
        with self.location_repository.session.no_autoflush:
            for charging_station_update in location_update.charging_pool:
                new_charging_stations.append(
                    self.get_charging_station(
                        charging_station_update=charging_station_update,
                        old_charging_stations_by_uid=old_charging_stations_by_uid,
                        images_by_url=images_by_url,
                        tariff_associations_by_uid=tariff_associations_by_uid,
                        tariffs_by_uid=tariffs_by_uid,
                    ),
                )
            location.charging_pool = new_charging_stations

        # get_charging_station() already lifted every charging station to its freshest EVSE, so taking the maximum
        # over the charging stations propagates the newest EVSE timestamp up to the location.
        for charging_station in new_charging_stations:
            if charging_station.last_updated > location.last_updated:
                location.last_updated = charging_station.last_updated

        # Fetch official regional code if not set, if all required fields are available and if country is supported
        if (
            not location.official_region_code
            and location.lat
            and location.lon
            and location.country
            and available_official_region_code_databases
            and location.country in available_official_region_code_databases
        ):
            try:
                location.official_region_code = (
                    self.official_region_code_repository.fetch_official_region_code_by_coordinates(
                        country=location.country,
                        lat=location.lat,
                        lon=location.lon,
                    )
                )
            except ObjectNotFoundException:
                # As we query for locations in Germany, we do expect a regionalschluessel to be present
                logger.warning(
                    f'Cannot find official regional code for location {location.country} {location.lat} / {location.lon}',
                    extra={'attributes': {'type': LogMessageType.IMPORT_SOURCE}},
                )

        self.location_repository.save_location(location)

        if old_location_ids is not None and location.id in old_location_ids:
            old_location_ids.remove(location.id)

    def get_charging_station(
        self,
        charging_station_update: ChargingStationUpdate,
        old_charging_stations_by_uid: dict[str, ChargingStation],
        images_by_url: dict[str, Image] | None,
        tariff_associations_by_uid: dict[str, TariffAssociation],
        tariffs_by_uid: dict[str, Tariff],
    ) -> ChargingStation:
        charging_station = old_charging_stations_by_uid.get(charging_station_update.uid, ChargingStation())

        charging_station.last_updated = charging_station_update.last_updated or datetime.now(tz=timezone.utc)

        for key, value in charging_station_update.to_dict().items():
            if key == 'last_updated':
                continue
            setattr(charging_station, key, value)

        if charging_station_update.max_power is not None:
            if charging_station_update.max_power:
                charging_station.max_power_unit = charging_station_update.max_power.unit
                charging_station.max_power_value = charging_station_update.max_power.value
            else:
                charging_station.max_power_unit = None
                charging_station.max_power_value = None

        if charging_station_update.parking_spaces is not None:
            charging_station.parking_spaces = [
                ParkingSpace(
                    vehicle_types=ps.vehicle_types,
                    parking_space_count=ps.parking_space_count,
                    max_weight=ps.max_weight,
                    max_height=ps.max_height,
                    max_length=ps.max_length,
                    max_width=ps.max_width,
                    has_roof=ps.has_roof,
                    is_illuminated=ps.is_illuminated,
                    is_accessible=ps.is_accessible,
                )
                for ps in charging_station_update.parking_spaces
            ]

        old_evses_by_uid = {evse.uid: evse for evse in charging_station.evses}
        new_evses: list[Evse] = []
        for evse_update in charging_station_update.evses:
            new_evses.append(
                self.get_evse(
                    evse_update=evse_update,
                    old_evses_by_uid=old_evses_by_uid,
                    images_by_url=images_by_url,
                    tariff_associations_by_uid=tariff_associations_by_uid,
                    tariffs_by_uid=tariffs_by_uid,
                ),
            )

        charging_station.evses = new_evses

        # Same rule as in save_evse_updates(): a charging station is only as fresh as its freshest EVSE. Sources
        # regularly send EVSE timestamps which are newer than the charging station timestamp.
        for evse in new_evses:
            if evse.last_updated > charging_station.last_updated:
                charging_station.last_updated = evse.last_updated

        return charging_station

    def get_evse(
        self,
        evse_update: EvseUpdate,
        old_evses_by_uid: dict[str, Evse],
        images_by_url: dict[str, Image] | None,
        tariff_associations_by_uid: dict[str, TariffAssociation],
        tariffs_by_uid: dict[str, Tariff],
    ) -> Evse:
        evse = old_evses_by_uid.get(evse_update.uid, Evse())

        evse.last_updated = evse_update.last_updated or datetime.now(tz=timezone.utc)

        for key, value in evse_update.to_dict().items():
            if key in ['last_updated', 'status', 'status_last_updated', 'presence']:
                continue
            setattr(evse, key, value)

        # presence is not-nullable; only overwrite it when the update actually carries a value,
        # otherwise a static import (which never sets presence) would clear an existing presence.
        if evse_update.presence is not None:
            evse.presence = evse_update.presence

        if evse_update.status is not None and evse_update.status != evse.status:
            evse.status_last_updated = evse_update.status_last_updated or datetime.now(tz=timezone.utc)
            evse.status = evse_update.status

        old_connectors_by_uid = {connector.uid: connector for connector in evse.connectors}
        new_connectors: list[Connector] = []
        for connector_update in evse_update.connectors:
            new_connectors.append(
                self.get_connector(
                    connector_update=connector_update,
                    old_connectors_by_uid=old_connectors_by_uid,
                ),
            )
        evse.connectors = new_connectors

        tariff_associations: list[TariffAssociation] = []
        if evse_update.tariff_association:
            for tariff_association_update in evse_update.tariff_association:
                tariff_association = self.get_tariff_association(
                    tariff_association_update=tariff_association_update,
                    tariff_associations_by_uid=tariff_associations_by_uid,
                    tariffs_by_uid=tariffs_by_uid,
                )
                tariff_associations.append(tariff_association)

        evse.tariff_associations = tariff_associations

        self.set_image_list(
            primary_object=evse,
            image_updates=evse_update.images,
            images_by_url=images_by_url,
        )

        return evse

    @staticmethod
    def get_connector(
        connector_update: ConnectorUpdate,
        old_connectors_by_uid: dict[str, Connector],
    ) -> Connector:
        connector = old_connectors_by_uid.get(connector_update.uid, Connector())

        connector.last_updated = connector_update.last_updated or datetime.now(tz=timezone.utc)

        for key, value in connector_update.to_dict().items():
            if key == 'last_updated':
                continue
            setattr(connector, key, value)

        return connector

    def get_tariff_association(
        self,
        tariff_association_update: TariffAssociationUpdate,
        tariff_associations_by_uid: dict[str, TariffAssociation],
        tariffs_by_uid: dict[str, Tariff],
    ) -> TariffAssociation:
        tariff = self.get_tariff(tariff_association_update.tariff, tariffs_by_uid)

        if tariff_association_update.uid in tariff_associations_by_uid:
            tariff_association = tariff_associations_by_uid[tariff_association_update.uid]
        else:
            tariff_association = TariffAssociation()
            # A new association is linked to its tariff right away, so it has to be in the session before the next
            # flush - otherwise SQLAlchemy skips the tariff of an association it does not know yet.
            self.tariff_repository.session.add(tariff_association)
            tariff_associations_by_uid[tariff_association_update.uid] = tariff_association

        tariff_association.last_updated = tariff_association_update.last_updated or datetime.now(tz=timezone.utc)
        tariff_association.start_date_time = tariff_association_update.start_date_time or datetime.now(tz=timezone.utc)
        tariff_association.tariff = tariff

        for key, value in tariff_association_update.to_dict().items():
            if key in ['last_updated', 'start_date_time']:
                continue
            setattr(tariff_association, key, value)

        return tariff_association

    def get_tariff(self, tariff_update: TariffUpdate, tariffs_by_uid: dict[str, Tariff]) -> Tariff:
        if tariff_update.uid in tariffs_by_uid:
            tariff = tariffs_by_uid[tariff_update.uid]
        else:
            tariff = Tariff(uid=tariff_update.uid)
            self.tariff_repository.session.add(tariff)
            tariffs_by_uid[tariff_update.uid] = tariff

        tariff.last_updated = tariff_update.last_updated or datetime.now(tz=timezone.utc)

        for key, value in tariff_update.to_dict().items():
            if key == 'last_updated':
                continue
            setattr(tariff, key, value)

        tariff.elements = [TariffElement.from_dict(element.to_dict()) for element in tariff_update.elements]
        if tariff_update.tariff_alt_text:
            tariff.tariff_alt_text = [DisplayText.from_dict(dt.to_dict()) for dt in tariff_update.tariff_alt_text]
        if tariff_update.min_price:
            tariff.min_price = TariffPrice.from_dict(tariff_update.min_price.to_dict())
        if tariff_update.max_price:
            tariff.max_price = TariffPrice.from_dict(tariff_update.max_price.to_dict())
        if tariff_update.energy_mix:
            tariff.energy_mix = TariffEnergyMix.from_dict(tariff_update.energy_mix.to_dict())

        return tariff

    def set_business(
        self,
        location: Location,
        location_update: LocationUpdate,
        location_key: str,
        businesses_by_name: dict[str, Business] | None = None,
    ):
        business_update = getattr(location_update, location_key)
        if business_update is None:
            return

        business = getattr(location, location_key)
        if not business or business.name != business_update.name:
            # if businesses_by_name is None we save a single location and therefore have no pre-fetched businesses
            if businesses_by_name is None:
                try:
                    business = self.business_repository.fetch_business_by_name(business_update.name)
                except ObjectNotFoundException:
                    business = Business()
            elif business_update.name in businesses_by_name:
                business = businesses_by_name[business_update.name]
            else:
                business = Business()
                if businesses_by_name is not None:
                    businesses_by_name[business_update.name] = business

        for key, value in business_update.to_dict().items():
            setattr(business, key, value)

        if business_update.logo is not None:
            if not business.logo:
                business.logo = Image()

            for key, value in business_update.logo.to_dict().items():
                setattr(business.logo, key, value)

        setattr(location, location_key, business)

    def set_image_list(
        self,
        primary_object: Location | ChargingStation | Evse,
        image_updates: list[ImageUpdate] | None,
        images_by_url: dict[str, Image] | None = None,
    ):
        if image_updates is None:
            return

        old_images_by_url = {image.url: image for image in primary_object.images}

        new_images = []
        for image_update in image_updates:
            if image_update.external_url in old_images_by_url:
                image = old_images_by_url[image_update.external_url]

            # if images_by_url is None we save a single location and therefore have no pre-fetched images
            elif images_by_url is None:
                try:
                    image = self.image_repository.fetch_image_by_url(image_update.external_url)
                except ObjectNotFoundException:
                    image = Image()
            elif image_update.external_url in images_by_url:
                image = images_by_url[image_update.external_url]
            else:
                image = Image()
                images_by_url[image_update.external_url] = Image()

            for key, value in image_update.to_dict().items():
                setattr(image, key, value)

            new_images.append(image)

        # TODO: this emits unnecessary SQL UPDATE due re-ordering at many to many relationships
        primary_object.images = new_images

    def get_source(self) -> Source:
        self.context_helper.set_telemetry_context(TelemetryContext.SOURCE, self.source_info.uid)

        try:
            return self.source_repository.fetch_source_by_uid(self.source_info.uid)
        except ObjectNotFoundException:
            source = Source()
            self.apply_source_info(source)
            self.source_repository.save_source(source)

            return source

    def apply_source_info(self, source: Source):
        """
        Applies the static source info to the source. Sources which never provide realtime data get the realtime
        status DISABLED, as realtime imports do not apply to them.
        """
        for key, value in self.source_info.to_dict().items():
            setattr(source, key, value)

        if self.source_info.has_realtime_data is False:
            source.realtime_status = SourceStatus.DISABLED

    def update_source(
        self,
        source: Source,
        static_error_count: int | None = None,
        realtime_error_count: int | None = None,
        static_status: SourceStatus | None = None,
        static_data_updated_at: datetime | None = None,
        realtime_status: SourceStatus | None = None,
        realtime_data_updated_at: datetime | None = None,
    ):
        """
        Updates the source status. Static and realtime status are independent of each other and always describe the
        last static or realtime import: ACTIVE if it succeeded, FAILED if it failed. Passing an error count means that
        the import succeeded, so it implies the status ACTIVE.
        """
        # A passed error count means a successful import
        if static_error_count is not None:
            source.static_error_count = static_error_count
            static_status = static_status or SourceStatus.ACTIVE
        if realtime_error_count is not None:
            source.realtime_error_count = realtime_error_count
            realtime_status = realtime_status or SourceStatus.ACTIVE

        if static_status is not None:
            source.static_status = static_status
            if static_status == SourceStatus.ACTIVE:
                source.static_data_updated_at = static_data_updated_at or datetime.now(tz=timezone.utc)
        if realtime_status is not None:
            source.realtime_status = realtime_status
            if realtime_status == SourceStatus.ACTIVE:
                source.realtime_data_updated_at = realtime_data_updated_at or datetime.now(tz=timezone.utc)

        # Applied last, so that static-only sources always stay DISABLED for realtime
        self.apply_source_info(source)

        self.source_repository.save_source(source)
