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

from decimal import Decimal
from hashlib import sha256

from pycountry import countries
from validataclass.helpers import UnsetValue, UnsetValueType

from webapp.models.charging_station import Capability, ServiceType
from webapp.models.connector import ConnectorFormat, ConnectorType, PowerType, ac_1_phase_connector_types
from webapp.models.enums import TariffAudience, TariffDimensionType, TariffType
from webapp.models.evse import EvseStatus
from webapp.models.location import ChargingRateUnit
from webapp.services.import_services.models import (
    BusinessUpdate,
    ChargingStationUpdate,
    ConnectorUpdate,
    EnergyMixUpdate,
    EvseRealtimeUpdate,
    EvseUpdate,
    LocationUpdate,
    MaxPowerUpdate,
    ParkingSpaceUpdate,
    PriceComponentUpdate,
    RestrictionsUpdate,
    TariffAssociationUpdate,
    TariffElementUpdate,
    TariffUpdate,
    TaxPercentageUpdate,
)
from webapp.shared.datex2.v3_7.realtime.refill_point_status_g_input import RefillPointStatusGInput
from webapp.shared.datex2.v3_7.shared.accessibility_enum import AccessibilityEnum
from webapp.shared.datex2.v3_7.shared.address_line_type_enum import AddressLineTypeEnum
from webapp.shared.datex2.v3_7.shared.afir_facility_location_input import AfirFacilityLocationInput
from webapp.shared.datex2.v3_7.shared.amenities_input import AmenitiesInput
from webapp.shared.datex2.v3_7.shared.authentication_and_identification_enum import (
    AuthenticationAndIdentificationEnum,
)
from webapp.shared.datex2.v3_7.shared.authentication_and_identification_enum_g_input import (
    AuthenticationAndIdentificationEnumGInput,
)
from webapp.shared.datex2.v3_7.shared.connector_input import ConnectorInput as DatexConnectorInput
from webapp.shared.datex2.v3_7.shared.connector_type_enum import ConnectorTypeEnum
from webapp.shared.datex2.v3_7.shared.current_type_enum import CurrentTypeEnum

# energy_rate_input lives in shared
from webapp.shared.datex2.v3_7.shared.energy_rate_input import EnergyRateInput

# external_identifier lives in shared
from webapp.shared.datex2.v3_7.shared.external_identifier_input import ExternalIdentifierInput
from webapp.shared.datex2.v3_7.shared.multilingual_string_input import MultilingualStringInput
from webapp.shared.datex2.v3_7.shared.operating_hours_g_input import OperatingHoursGInput
from webapp.shared.datex2.v3_7.shared.point_coordinates_input import PointCoordinatesInput
from webapp.shared.datex2.v3_7.shared.price_type_enum import PriceTypeEnum
from webapp.shared.datex2.v3_7.shared.rate_policy_enum import RatePolicyEnum
from webapp.shared.datex2.v3_7.shared.refill_point_status_enum import RefillPointStatusEnum
from webapp.shared.datex2.v3_7.shared.service_type_enum import ServiceTypeEnum
from webapp.shared.datex2.v3_7.shared.service_type_input import ServiceTypeInput
from webapp.shared.datex2.v3_7.shared.type_of_identifier_enum import TypeOfIdentifierEnum
from webapp.shared.datex2.v3_7.shared.type_of_identifier_enum_extension_type_g import (
    TypeOfIdentifierEnumExtensionTypeG,
)
from webapp.shared.datex2.v3_7.static.an_organisation_input import AnOrganisationInput
from webapp.shared.datex2.v3_7.static.dedicated_parking_spaces_input import DedicatedParkingSpacesInput
from webapp.shared.datex2.v3_7.static.electric_charging_point_input import ElectricChargingPointInput
from webapp.shared.datex2.v3_7.static.energy_infrastructure_site_input import EnergyInfrastructureSiteInput
from webapp.shared.datex2.v3_7.static.energy_infrastructure_station_input import EnergyInfrastructureStationInput
from webapp.shared.datex2.v3_7.static.energy_product_g_input import EnergyProductGInput
from webapp.shared.datex2.v3_7.static.location_reference_g_input import (
    LocationReferenceGInput as StaticLocationReferenceGInput,
)
from webapp.shared.datex2.v3_7.static.organisation_g_input import OrganisationGInput
from webapp.shared.datex2.v3_7.static.referenceable_organisation_input import ReferenceableOrganisationInput
from webapp.shared.datex2.v3_7.static.refill_point_g_input import RefillPointGInput


class Datex2V37JSONStaticMapper:
    _rate_policy_map: dict[RatePolicyEnum, TariffType] = {
        RatePolicyEnum.ADHOC: TariffType.AD_HOC_PAYMENT,
        RatePolicyEnum.CONTRACT: TariffType.REGULAR,
    }

    _rate_policy_audience_map: dict[RatePolicyEnum, TariffAudience] = {
        RatePolicyEnum.ADHOC: TariffAudience.AD_HOC_PAYMENT,
        RatePolicyEnum.CONTRACT: TariffAudience.EMSP_CONTRACT,
    }

    _price_type_map: dict[PriceTypeEnum, TariffDimensionType] = {
        PriceTypeEnum.PRICEPERKWH: TariffDimensionType.ENERGY,
        PriceTypeEnum.PRICEPERMINUTE: TariffDimensionType.TIME,
        PriceTypeEnum.BASEPRICE: TariffDimensionType.FLAT,
        PriceTypeEnum.FLATRATE: TariffDimensionType.FLAT,
    }

    def map_energy_infrastructure_site_to_location(
        self,
        source: str,
        energy_infrastructure_site: EnergyInfrastructureSiteInput,
    ) -> LocationUpdate | None:
        coordinates = self._get_coordinates(energy_infrastructure_site)
        facility_location = self._get_facility_location(energy_infrastructure_site)

        if not coordinates:
            return None
        if not facility_location:
            return None
        if not facility_location.address:
            return None
        if not facility_location.address.addressLine:
            return None

        location = LocationUpdate(
            source=source,
            uid=energy_infrastructure_site.idG,
            lat=Decimal(coordinates.latitude),
            lon=Decimal(coordinates.longitude),
            time_zone='Europe/Berlin',
            charging_pool=[],
        )

        name = self.get_multilanguage_string(energy_infrastructure_site.name)
        if name is not UnsetValue:
            location.name = name
        if energy_infrastructure_site.lastUpdated is not UnsetValue:
            location.last_updated = energy_infrastructure_site.lastUpdated

        self._apply_point_location(facility_location, location)
        operator = self._organization_to_business(energy_infrastructure_site.operator)
        if operator:
            location.operator = operator
        owner = self._organization_to_business(energy_infrastructure_site.owner)
        if owner:
            location.owner = owner
        self._apply_operating_hours(energy_infrastructure_site.operatingHours, location)
        self._apply_helpdesk(energy_infrastructure_site.helpdesk, location)
        location.parking_spaces = self._map_dedicated_parking_spaces(
            energy_infrastructure_site.dedicatedParkingSpaces,
            energy_infrastructure_site.amenities,
        )
        if energy_infrastructure_site.energyInfrastructureStation is not UnsetValue:
            for station in energy_infrastructure_site.energyInfrastructureStation:
                self._apply_energy_infrastructure_stations(station, location, source)

        return location

    def _get_coordinates(
        self, energy_infrastructure_site: EnergyInfrastructureSiteInput
    ) -> PointCoordinatesInput | None:
        if energy_infrastructure_site.locationReference:
            coordinates = self.get_coordinates_by_location_reference(energy_infrastructure_site.locationReference)
            if coordinates:
                return coordinates

        if (
            energy_infrastructure_site.energyInfrastructureStation
            and energy_infrastructure_site.energyInfrastructureStation[0].locationReference
        ):
            return self.get_coordinates_by_location_reference(
                energy_infrastructure_site.energyInfrastructureStation[0].locationReference
            )

        return None

    @staticmethod
    def get_coordinates_by_location_reference(
        location_reference: StaticLocationReferenceGInput,
    ) -> PointCoordinatesInput | None:
        if location_reference.locAreaLocation and location_reference.locAreaLocation.coordinatesForDisplay:
            return location_reference.locAreaLocation.coordinatesForDisplay

        if location_reference.locPointLocation and location_reference.locPointLocation.coordinatesForDisplay:
            return location_reference.locPointLocation.coordinatesForDisplay

        if (
            location_reference.locPointLocation
            and location_reference.locPointLocation.pointByCoordinates
            and location_reference.locPointLocation.pointByCoordinates.pointCoordinates
        ):
            return location_reference.locPointLocation.pointByCoordinates.pointCoordinates

        return None

    def _get_facility_location(
        self, energy_infrastructure_site: EnergyInfrastructureSiteInput
    ) -> AfirFacilityLocationInput | None:
        if energy_infrastructure_site.locationReference:
            facility = self._get_facility_location_by_location_reference(
                energy_infrastructure_site.locationReference,
            )
            if facility:
                return facility

        if (
            energy_infrastructure_site.energyInfrastructureStation
            and energy_infrastructure_site.energyInfrastructureStation[0].locationReference
        ):
            return self._get_facility_location_by_location_reference(
                energy_infrastructure_site.energyInfrastructureStation[0].locationReference
            )

        return None

    @staticmethod
    def _get_facility_location_by_location_reference(
        location_reference: StaticLocationReferenceGInput,
    ) -> AfirFacilityLocationInput | None:
        if location_reference.locPointLocation and location_reference.locPointLocation.locLocationExtensionG:
            return location_reference.locPointLocation.locLocationExtensionG.AfirFacilityLocation

        if location_reference.locAreaLocation and location_reference.locAreaLocation.locLocationExtensionG:
            return location_reference.locAreaLocation.locLocationExtensionG.AfirFacilityLocation

        return None

    def _apply_point_location(self, facility_location: AfirFacilityLocationInput, location: LocationUpdate) -> None:
        if not facility_location.address or not facility_location.address.addressLine:
            return

        address_fragments: list[str] = []
        for address_line in facility_location.address.addressLine:
            if address_line.type.value == AddressLineTypeEnum.STREET:
                address_fragments.append(self.get_multilanguage_string(address_line.text))
            elif address_line.type.value == AddressLineTypeEnum.HOUSENUMBER:
                address_fragments.append(self.get_multilanguage_string(address_line.text))
        location.address = ' '.join(fragment for fragment in address_fragments if fragment)

        location.postal_code = facility_location.address.postcode or None
        location.city = self.get_multilanguage_string(
            facility_location.address.city,
        )
        if facility_location.address.countryCode:
            location.country = countries.get(
                alpha_2=facility_location.address.countryCode,
            ).alpha_3

        location.time_zone = facility_location.timeZone or 'Europe/Berlin'

    def _organization_to_business(self, organization: OrganisationGInput | UnsetValueType) -> BusinessUpdate | None:
        if organization is UnsetValue:
            return None

        sub_organization: AnOrganisationInput | ReferenceableOrganisationInput
        if organization.afacAnOrganisation:
            sub_organization = organization.afacAnOrganisation
        elif organization.afacReferenceableOrganisation:
            sub_organization = organization.afacReferenceableOrganisation
        else:
            return None

        return BusinessUpdate(
            name=self.get_multilanguage_string(sub_organization.name),
        )

    @staticmethod
    def _get_external_identifier(
        external_identifiers: list[ExternalIdentifierInput] | UnsetValueType,
        identifier_type: TypeOfIdentifierEnumExtensionTypeG,
    ) -> str | None:
        if external_identifiers is UnsetValue:
            return None
        for external_identifier in external_identifiers:
            if external_identifier.typeOfIdentifier is UnsetValue:
                continue
            if external_identifier.typeOfIdentifier.value != TypeOfIdentifierEnum.EXTENDEDG:
                continue
            if external_identifier.typeOfIdentifier.extendedValueG is UnsetValue:
                continue
            if external_identifier.typeOfIdentifier.extendedValueG == identifier_type:
                return external_identifier.identifier
        return None

    def _apply_operating_hours(self, operating_hours: OperatingHoursGInput | UnsetValueType, location: LocationUpdate):
        if operating_hours is UnsetValue:
            return
        if operating_hours.afacOpenAllHours is not UnsetValue:
            location.twentyfourseven = True

    def _apply_helpdesk(self, helpdesk: OrganisationGInput | UnsetValueType, location: LocationUpdate):
        if helpdesk is UnsetValue:
            return
        if helpdesk.afacReferenceableOrganisation is UnsetValue:
            return
        if helpdesk.afacReferenceableOrganisation.organisationUnit is UnsetValue:
            return
        for unit in helpdesk.afacReferenceableOrganisation.organisationUnit:
            if unit.contactInformation is UnsetValue:
                continue
            for contact_info in unit.contactInformation:
                if contact_info.afacContactInformation is UnsetValue:
                    continue
                if contact_info.afacContactInformation.telephoneNumber is not UnsetValue:
                    location.help_phone = contact_info.afacContactInformation.telephoneNumber
                    return

    def _apply_energy_infrastructure_stations(
        self,
        energy_infrastructure_station: EnergyInfrastructureStationInput,
        location: LocationUpdate,
        source: str,
    ):
        if energy_infrastructure_station.refillPoint is UnsetValue:
            return

        charge_station = ChargingStationUpdate(
            uid=energy_infrastructure_station.idG,
            last_updated=energy_infrastructure_station.lastUpdated or location.last_updated,
            evses=[],
        )
        if energy_infrastructure_station.totalMaximumPower:
            charge_station.max_power = MaxPowerUpdate(
                unit=ChargingRateUnit.W,
                value=energy_infrastructure_station.totalMaximumPower,
            )

        charge_station.name = self.get_multilanguage_string(energy_infrastructure_station.name)
        charge_station.capabilities = self._map_capabilities(
            energy_infrastructure_station.authenticationAndIdentificationMethods,
        )
        charge_station.service_type = self._map_service_type(energy_infrastructure_station.serviceType)
        if (
            energy_infrastructure_station.userInterfaceLanguage is not UnsetValue
            and energy_infrastructure_station.userInterfaceLanguage
        ):
            charge_station.user_interface_languages = energy_infrastructure_station.userInterfaceLanguage

        charge_station.parking_spaces = self._map_dedicated_parking_spaces(
            energy_infrastructure_station.dedicatedParkingSpaces,
            energy_infrastructure_station.amenities,
        )

        location.charging_pool.append(charge_station)

        # Some sources (e.g. Taubert) provide the operator / owner only on station level. Use it as a
        # fallback if the site did not provide one.
        if location.operator is None:
            operator = self._organization_to_business(energy_infrastructure_station.operator)
            if operator:
                location.operator = operator
        if location.owner is None:
            owner = self._organization_to_business(energy_infrastructure_station.owner)
            if owner:
                location.owner = owner

        for refill_point in energy_infrastructure_station.refillPoint:
            self._apply_refill_point(refill_point, energy_infrastructure_station, charge_station, location, source)

    def _apply_refill_point(
        self,
        refill_point: RefillPointGInput,
        energy_infrastructure_station: EnergyInfrastructureStationInput,
        charge_station: ChargingStationUpdate,
        location: LocationUpdate,
        source: str,
    ):
        if refill_point.aegiElectricChargingPoint is UnsetValue:
            return

        # idG is the supplier's internal id, which the realtime feed references, so it stays the uid. The EVSE ID
        # printed on the charger is published as external identifier, if present.
        evse = EvseUpdate(
            uid=refill_point.aegiElectricChargingPoint.idG,
            evse_id=self._get_external_identifier(
                refill_point.aegiElectricChargingPoint.externalIdentifier,
                TypeOfIdentifierEnumExtensionTypeG.EVSEID,
            )
            or refill_point.aegiElectricChargingPoint.idG,
            last_updated=refill_point.aegiElectricChargingPoint.lastUpdated or charge_station.last_updated,
            connectors=[],
        )
        charge_station.evses.append(evse)

        self._apply_energy_mix(refill_point.aegiElectricChargingPoint, energy_infrastructure_station, location)

        if refill_point.aegiElectricChargingPoint.connector is UnsetValue:
            return

        evse.connectors = []
        for i, connector in enumerate(refill_point.aegiElectricChargingPoint.connector):
            self._apply_connector(connector, i, refill_point.aegiElectricChargingPoint, evse)

        self._apply_energy_rates(refill_point.aegiElectricChargingPoint, energy_infrastructure_station, evse, source)

    def _apply_connector(
        self,
        connector_input: DatexConnectorInput,
        i: int,
        charging_point: ElectricChargingPointInput,
        evse: EvseUpdate,
    ):
        standard = self._map_standard(connector_input.connectorType.value)
        power_type = self._map_power_type(charging_point.currentType.value, standard)

        max_electric_power = int(connector_input.maxPowerAtSocket)
        max_voltage = int(connector_input.voltage) if connector_input.voltage is not UnsetValue else None
        max_amperage = int(connector_input.maximumCurrent) if connector_input.maximumCurrent is not UnsetValue else None

        if (
            max_voltage is None
            and charging_point.availableVoltage is not UnsetValue
            and charging_point.availableVoltage
        ):
            max_voltage = int(charging_point.availableVoltage[0])

        if max_electric_power == 0 and (
            charging_point.availableChargingPower is not UnsetValue and charging_point.availableChargingPower
        ):
            max_electric_power = int(charging_point.availableChargingPower[0])

        if max_amperage is None and max_voltage and max_electric_power:
            max_amperage = int(max_electric_power / max_voltage)

        connector = ConnectorUpdate(
            uid=str(i),
            standard=standard,
            format=ConnectorFormat.CABLE if power_type == PowerType.DC else ConnectorFormat.SOCKET,
            power_type=power_type,
            max_electric_power=max_electric_power,
            max_voltage=max_voltage,
            max_amperage=max_amperage,
            last_updated=charging_point.lastUpdated or evse.last_updated,
        )
        evse.connectors.append(connector)

    def _apply_energy_mix(
        self,
        charging_point: ElectricChargingPointInput,
        energy_infrastructure_station: EnergyInfrastructureStationInput,
        location: LocationUpdate,
    ):
        # Energy products are usually set at the charging point, but some sources set them at the station only,
        # where they apply to all charging points of the station. So the station is the fallback.
        for energy_products in (charging_point.energyProduct, energy_infrastructure_station.energyProduct):
            if energy_products is UnsetValue:
                continue
            for energy_product in energy_products:
                electric_energy = energy_product.aegiElectricEnergy
                if electric_energy is UnsetValue:
                    continue
                if electric_energy.isGreenEnergy is not UnsetValue:
                    if location.energy_mix is None:
                        location.energy_mix = EnergyMixUpdate(is_green_energy=electric_energy.isGreenEnergy)
                    else:
                        location.energy_mix.is_green_energy = electric_energy.isGreenEnergy
                    return

    def _apply_energy_rates(
        self,
        charging_point: ElectricChargingPointInput,
        energy_infrastructure_station: EnergyInfrastructureStationInput,
        evse: EvseUpdate,
        source: str,
    ):
        if charging_point.energyProduct is UnsetValue and energy_infrastructure_station.energyProduct is UnsetValue:
            return

        # Energy rates are usually set at the charging point, but some sources (eg. Tesla, e-clearing.net) set them at
        # the station only, where they apply to all charging points of the station. So the station is the fallback.
        energy_rates = self._get_energy_rates(charging_point.energyProduct)
        if not energy_rates:
            energy_rates = self._get_energy_rates(energy_infrastructure_station.energyProduct)

        # A charging point can be offered under several energy rates (eg. ad-hoc and contract), so all
        # of them are collected. Rate ids are unique per charging point, but a source repeating one
        # would build two associations sharing a uid, which an EVSE cannot hold twice - so it is
        # skipped and the first rate wins. Station rates get unique uids per EVSE as the EVSE uid is part of it.
        tariff_association_updates: dict[str, TariffAssociationUpdate] = {}

        for energy_rate in energy_rates:
            tariff_uid = sha256(f'{evse.uid}:{energy_rate.idG}'.encode()).hexdigest()[:32]
            if tariff_uid in tariff_association_updates:
                continue

            tariff_update = self._map_energy_rate(energy_rate, tariff_uid, source)

            audience = self._rate_policy_audience_map.get(energy_rate.ratePolicy.value)

            tariff_association_updates[tariff_uid] = TariffAssociationUpdate(
                uid=tariff_uid,
                source=source,
                audience=audience,
                start_date_time=energy_rate.lastUpdated,
                last_updated=energy_rate.lastUpdated,
                tariff=tariff_update,
            )

        evse.tariff_association = list(tariff_association_updates.values())

    @staticmethod
    def _get_energy_rates(energy_products: list[EnergyProductGInput] | UnsetValueType) -> list[EnergyRateInput]:
        if energy_products is UnsetValue:
            return []
        return [
            energy_rate
            for energy_product in energy_products
            if energy_product.aegiElectricEnergy is not UnsetValue
            and energy_product.aegiElectricEnergy.energyRate is not UnsetValue
            for energy_rate in energy_product.aegiElectricEnergy.energyRate
        ]

    def _map_energy_rate(self, energy_rate: EnergyRateInput, tariff_uid: str, source: str) -> TariffUpdate:
        tariff_type = self._rate_policy_map.get(energy_rate.ratePolicy.value)
        currency = energy_rate.applicableCurrency[0] if energy_rate.applicableCurrency else None

        tariff_elements: list[TariffElementUpdate] = []
        if energy_rate.energyPrice is not UnsetValue:
            for energy_price in energy_rate.energyPrice:
                price = energy_price.value
                # DATEX2 states time based prices per minute, while OCPI TIME prices are defined per hour
                if energy_price.priceType.value == PriceTypeEnum.PRICEPERMINUTE:
                    price = price * 60
                price_component = PriceComponentUpdate(
                    type=self._price_type_map.get(energy_price.priceType.value),
                    price=Decimal(round(price, 8)),
                )
                if energy_price.taxIncluded is not UnsetValue:
                    price_component.tax_included = energy_price.taxIncluded
                if energy_price.taxRate is not UnsetValue:
                    price_component.taxes = [
                        TaxPercentageUpdate(
                            name='VAT',
                            percentage=Decimal(energy_price.taxRate),
                        ),
                    ]

                tariff_element = TariffElementUpdate(
                    price_components=[price_component],
                )

                if energy_price.timeBasedApplicability is not UnsetValue and (
                    energy_price.timeBasedApplicability.fromMinute is not UnsetValue
                    or energy_price.timeBasedApplicability.toMinute is not UnsetValue
                ):
                    restriction = RestrictionsUpdate()
                    if energy_price.timeBasedApplicability.fromMinute is not UnsetValue:
                        restriction.min_duration = int(energy_price.timeBasedApplicability.fromMinute * 60)
                    if energy_price.timeBasedApplicability.toMinute is not UnsetValue:
                        restriction.max_duration = int(energy_price.timeBasedApplicability.toMinute * 60)

                    tariff_element.restrictions = restriction

                tariff_elements.append(tariff_element)

        return TariffUpdate(
            uid=tariff_uid,
            source=source,
            currency=currency,
            type=tariff_type,
            last_updated=energy_rate.lastUpdated,
            elements=tariff_elements,
        )

    _authentication_to_capability_map: dict[AuthenticationAndIdentificationEnum, Capability] = {
        AuthenticationAndIdentificationEnum.CREDITCARD: Capability.CREDIT_CARD_PAYABLE,
        AuthenticationAndIdentificationEnum.DEBITCARD: Capability.DEBIT_CARD_PAYABLE,
        AuthenticationAndIdentificationEnum.MIFARECLASSIC: Capability.RFID_READER,
        AuthenticationAndIdentificationEnum.MIFAREDESFIRE: Capability.RFID_READER,
        AuthenticationAndIdentificationEnum.RFID: Capability.RFID_READER,
        AuthenticationAndIdentificationEnum.ACTIVERFIDCHIP: Capability.RFID_READER,
        AuthenticationAndIdentificationEnum.NFC: Capability.CONTACTLESS_CARD_SUPPORT,
        AuthenticationAndIdentificationEnum.OVERTHEAIR: Capability.REMOTE_START_STOP_CAPABLE,
        AuthenticationAndIdentificationEnum.APPS: Capability.REMOTE_START_STOP_CAPABLE,
        AuthenticationAndIdentificationEnum.PLC: Capability.IEC15118,
        AuthenticationAndIdentificationEnum.CASHPAYMENT: Capability.CASH,
        AuthenticationAndIdentificationEnum.PINPAD: Capability.PED_TERMINAL,
        AuthenticationAndIdentificationEnum.CALYPSO: Capability.CHIP_CARD_SUPPORT,
    }

    @classmethod
    def _map_capabilities(
        cls,
        methods: list[AuthenticationAndIdentificationEnumGInput] | UnsetValueType,
    ) -> list[Capability] | None:
        if methods is UnsetValue:
            return None
        capabilities: set[Capability] = set()
        for method in methods:
            capability = cls._authentication_to_capability_map.get(method.value)
            if capability is not None:
                capabilities.add(capability)
        return sorted(capabilities, key=lambda c: c.value) if capabilities else None

    _service_type_map: dict[ServiceTypeEnum, ServiceType] = {
        ServiceTypeEnum.PHYSICALATTENDANCE: ServiceType.PHYSICAL_ATTENDANCE,
        ServiceTypeEnum.UNATTENDED: ServiceType.UNATTENDED,
    }

    @classmethod
    def _map_service_type(cls, service_types: list[ServiceTypeInput] | UnsetValueType) -> ServiceType | None:
        if service_types is UnsetValue:
            return None
        for service_type_input in service_types:
            service_type = cls._service_type_map.get(service_type_input.serviceType.value)
            if service_type is not None:
                return service_type
        return None

    _accessible_values: set[AccessibilityEnum] = {
        AccessibilityEnum.BARRIERFREEACCESSIBLE,
        AccessibilityEnum.DISABILITYACCESSIBLE,
        AccessibilityEnum.WHEELCHAIRACCESSIBLE,
    }

    def _map_dedicated_parking_spaces(
        self,
        dedicated_parking_spaces: list[DedicatedParkingSpacesInput] | UnsetValueType,
        station_amenities: AmenitiesInput | UnsetValueType,
    ) -> list[ParkingSpaceUpdate] | None:
        if dedicated_parking_spaces is UnsetValue:
            return None

        result: list[ParkingSpaceUpdate] = []
        for parking_input in dedicated_parking_spaces:
            parking_space = ParkingSpaceUpdate(
                vehicle_types=[],
                parking_space_count=parking_input.numberOfSpaces,
            )

            self._apply_vehicle_dimensions(parking_input, parking_space)
            self._apply_parking_amenities(parking_input.amenities, station_amenities, parking_space)

            if parking_input.accessibility is not UnsetValue:
                for accessibility in parking_input.accessibility:
                    if accessibility.value in self._accessible_values:
                        parking_space.is_accessible = True
                        break

            result.append(parking_space)

        return self._deduplicate_parking_spaces(result) or None

    @staticmethod
    def _deduplicate_parking_spaces(parking_spaces: list[ParkingSpaceUpdate]) -> list[ParkingSpaceUpdate]:
        deduplicated: list[ParkingSpaceUpdate] = []
        for ps in parking_spaces:
            for existing in deduplicated:
                if (
                    existing.vehicle_types == ps.vehicle_types
                    and existing.max_weight == ps.max_weight
                    and existing.max_height == ps.max_height
                    and existing.max_length == ps.max_length
                    and existing.max_width == ps.max_width
                    and existing.has_roof == ps.has_roof
                    and existing.is_illuminated == ps.is_illuminated
                    and existing.is_accessible == ps.is_accessible
                ):
                    existing.parking_space_count += ps.parking_space_count
                    break
            else:
                deduplicated.append(ps)
        return deduplicated

    @staticmethod
    def _apply_vehicle_dimensions(
        parking_input: DedicatedParkingSpacesInput,
        parking_space: ParkingSpaceUpdate,
    ):
        if parking_input.applicableForVehicles is UnsetValue:
            return

        for vehicle_chars in parking_input.applicableForVehicles:
            if vehicle_chars.grossWeightCharacteristic is not UnsetValue:
                for weight in vehicle_chars.grossWeightCharacteristic:
                    parking_space.max_weight = int(weight.grossVehicleWeight * 1000)
                    break

            if vehicle_chars.heightCharacteristic is not UnsetValue:
                for height in vehicle_chars.heightCharacteristic:
                    parking_space.max_height = int(height.vehicleHeight * 100)
                    break

            if vehicle_chars.lengthCharacteristic is not UnsetValue:
                for length in vehicle_chars.lengthCharacteristic:
                    parking_space.max_length = int(length.vehicleLength * 100)
                    break

            if vehicle_chars.widthCharacteristic is not UnsetValue:
                for width in vehicle_chars.widthCharacteristic:
                    parking_space.max_width = int(width.vehicleWidth * 100)
                    break

    @staticmethod
    def _apply_parking_amenities(
        parking_amenities: AmenitiesInput | UnsetValueType,
        station_amenities: AmenitiesInput | UnsetValueType,
        parking_space: ParkingSpaceUpdate,
    ):
        amenities = parking_amenities if parking_amenities is not UnsetValue else station_amenities
        if amenities is UnsetValue:
            return

        if amenities.roofed is not UnsetValue:
            parking_space.has_roof = amenities.roofed
        if amenities.illuminated is not UnsetValue:
            parking_space.is_illuminated = amenities.illuminated

    @staticmethod
    def _map_power_type(current_type: CurrentTypeEnum, standard: ConnectorType):
        if current_type == CurrentTypeEnum.DC:
            return PowerType.DC

        if current_type == CurrentTypeEnum.EXTENDEDG:
            return PowerType.AC_3_PHASE

        if standard in ac_1_phase_connector_types:
            return PowerType.AC_1_PHASE

        return PowerType.AC_3_PHASE

    @staticmethod
    def _map_standard(connector_type: ConnectorTypeEnum) -> ConnectorType | None:
        return {
            ConnectorTypeEnum.CEE3: ConnectorType.IEC_60309_2_single_16,
            ConnectorTypeEnum.CEE5: ConnectorType.IEC_60309_2_three_32,
            ConnectorTypeEnum.CHADEMO: ConnectorType.CHADEMO,
            ConnectorTypeEnum.DOMESTICATYPE: ConnectorType.DOMESTIC_A,
            ConnectorTypeEnum.DOMESTICBTYPE: ConnectorType.DOMESTIC_B,
            ConnectorTypeEnum.DOMESTICCTYPE: ConnectorType.DOMESTIC_C,
            ConnectorTypeEnum.DOMESTICDTYPE: ConnectorType.DOMESTIC_D,
            ConnectorTypeEnum.DOMESTICETYPE: ConnectorType.DOMESTIC_E,
            ConnectorTypeEnum.DOMESTICFTYPE: ConnectorType.DOMESTIC_F,
            ConnectorTypeEnum.DOMESTICGTYPE: ConnectorType.DOMESTIC_G,
            ConnectorTypeEnum.DOMESTICHTYPE: ConnectorType.DOMESTIC_H,
            ConnectorTypeEnum.DOMESTICITYPE: ConnectorType.DOMESTIC_I,
            ConnectorTypeEnum.DOMESTICJTYPE: ConnectorType.DOMESTIC_J,
            ConnectorTypeEnum.DOMESTICKTYPE: ConnectorType.DOMESTIC_K,
            ConnectorTypeEnum.DOMESTICLTYPE: ConnectorType.DOMESTIC_L,
            ConnectorTypeEnum.IEC60309X2THREE16: ConnectorType.IEC_60309_2_three_16,
            ConnectorTypeEnum.IEC60309X2THREE32: ConnectorType.IEC_60309_2_three_32,
            ConnectorTypeEnum.IEC60309X2THREE64: ConnectorType.IEC_60309_2_three_64,
            ConnectorTypeEnum.IEC60309X2SINGLE16: ConnectorType.IEC_60309_2_single_16,
            ConnectorTypeEnum.IEC62196T1: ConnectorType.IEC_62196_T1,
            ConnectorTypeEnum.IEC62196T1COMBO: ConnectorType.IEC_62196_T1_COMBO,
            ConnectorTypeEnum.IEC62196T2: ConnectorType.IEC_62196_T2,
            ConnectorTypeEnum.IEC62196T2COMBO: ConnectorType.IEC_62196_T2_COMBO,
            ConnectorTypeEnum.PANTOGRAPHBOTTOMUP: ConnectorType.PANTOGRAPH_BOTTOM_UP,
            ConnectorTypeEnum.PANTOGRAPHTOPDOWN: ConnectorType.PANTOGRAPH_TOP_DOWN,
            ConnectorTypeEnum.TESLACONNECTOREUROPE: ConnectorType.TESLA_S,
            ConnectorTypeEnum.TESLACONNECTORAMERICA: ConnectorType.TESLA_S,
            ConnectorTypeEnum.TESLAR: ConnectorType.TESLA_R,
            ConnectorTypeEnum.TESLAS: ConnectorType.TESLA_S,
        }.get(connector_type, None)

    _refill_point_status_map: dict[RefillPointStatusEnum, EvseStatus] = {
        RefillPointStatusEnum.AVAILABLE: EvseStatus.AVAILABLE,
        RefillPointStatusEnum.BLOCKED: EvseStatus.BLOCKED,
        RefillPointStatusEnum.CHARGING: EvseStatus.CHARGING,
        RefillPointStatusEnum.FAULTED: EvseStatus.OUTOFORDER,
        RefillPointStatusEnum.INOPERATIVE: EvseStatus.INOPERATIVE,
        RefillPointStatusEnum.OCCUPIED: EvseStatus.CHARGING,
        RefillPointStatusEnum.OUTOFORDER: EvseStatus.OUTOFORDER,
        RefillPointStatusEnum.OUTOFSTOCK: EvseStatus.OUTOFORDER,
        RefillPointStatusEnum.PLANNED: EvseStatus.PLANNED,
        RefillPointStatusEnum.REMOVED: EvseStatus.REMOVED,
        RefillPointStatusEnum.RESERVED: EvseStatus.RESERVED,
        RefillPointStatusEnum.UNAVAILABLE: EvseStatus.INOPERATIVE,
        RefillPointStatusEnum.UNKNOWN: EvseStatus.UNKNOWN,
    }

    def map_energy_infrastructure_station_status(
        self,
        refill_point_status_g: RefillPointStatusGInput,
    ) -> EvseRealtimeUpdate | None:
        refill_point_status = refill_point_status_g.aegiRefillPointStatus
        if refill_point_status is UnsetValue:
            refill_point_status = refill_point_status_g.aegiElectricChargingPointStatus
        if refill_point_status is UnsetValue:
            return None

        status = self._refill_point_status_map.get(refill_point_status.status.value)
        if status is None:
            return None

        return EvseRealtimeUpdate(
            # The realtime feed just references the static EVSE by idG, so it must not touch the EVSE ID taken from the
            # static data.
            uid=refill_point_status.reference.idG,
            status=status,
            last_updated=None if refill_point_status.lastUpdated is UnsetValue else refill_point_status.lastUpdated,
        )

    @staticmethod
    def get_multilanguage_string(values: MultilingualStringInput | UnsetValueType) -> str | UnsetValueType:
        if values is UnsetValue:
            return UnsetValue

        item = next(iter(values.values), UnsetValue)

        if item is UnsetValue:
            return UnsetValue

        return item.value
