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
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Date, Float, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy import Enum as SqlalchemyEnum
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy_utc import UtcDateTime
from validataclass.validators import (
    DataclassValidator,
    ListValidator,
)

from webapp.common.json import DefaultJSONEncoder

from .base import BaseModel
from .charging_station_image import ChargingStationImageAssociation
from .enums import ChargingRateUnit, ParkingSpace

if TYPE_CHECKING:
    from .evse import Evse
    from .image import Image
    from .location import Location


class ServiceType(Enum):
    PHYSICAL_ATTENDANCE = 'PHYSICAL_ATTENDANCE'
    UNATTENDED = 'UNATTENDED'


class Capability(Enum):
    CHARGING_PROFILE_CAPABLE = 'CHARGING_PROFILE_CAPABLE'
    CHARGING_PREFERENCES_CAPABLE = 'CHARGING_PREFERENCES_CAPABLE'
    CHIP_CARD_SUPPORT = 'CHIP_CARD_SUPPORT'
    CONTACTLESS_CARD_SUPPORT = 'CONTACTLESS_CARD_SUPPORT'
    CREDIT_CARD_PAYABLE = 'CREDIT_CARD_PAYABLE'
    DEBIT_CARD_PAYABLE = 'DEBIT_CARD_PAYABLE'
    PED_TERMINAL = 'PED_TERMINAL'
    REMOTE_START_STOP_CAPABLE = 'REMOTE_START_STOP_CAPABLE'
    RESERVABLE = 'RESERVABLE'
    RFID_READER = 'RFID_READER'
    TOKEN_GROUP_CAPABLE = 'TOKEN_GROUP_CAPABLE'  # noqa: S105
    UNLOCK_CAPABLE = 'UNLOCK_CAPABLE'
    PUBLIC = 'PUBLIC'
    LOCAL_KEY = 'LOCAL_KEY'
    CASH = 'CASH'
    IEC15118 = 'IEC15118'
    DIRECT_REMOTE = 'DIRECT_REMOTE'


# Bit value per capability, as stored in charging_station.capabilities.
#
# These values are persisted in the database, so they MUST NOT change: reordering, inserting or renumbering an entry
# silently reinterprets every stored bitmask. Add new capabilities at the end with the next free bit, and never reuse
# the bit of a removed one. capability_bits_test.py guards this.
CAPABILITY_BITS: list[tuple[int, Capability]] = [
    (1 << 0, Capability.CHARGING_PROFILE_CAPABLE),
    (1 << 1, Capability.CHARGING_PREFERENCES_CAPABLE),
    (1 << 2, Capability.CHIP_CARD_SUPPORT),
    (1 << 3, Capability.CONTACTLESS_CARD_SUPPORT),
    (1 << 4, Capability.CREDIT_CARD_PAYABLE),
    (1 << 5, Capability.DEBIT_CARD_PAYABLE),
    (1 << 6, Capability.PED_TERMINAL),
    (1 << 7, Capability.REMOTE_START_STOP_CAPABLE),
    (1 << 8, Capability.RESERVABLE),
    (1 << 9, Capability.RFID_READER),
    (1 << 10, Capability.TOKEN_GROUP_CAPABLE),
    (1 << 11, Capability.UNLOCK_CAPABLE),
    (1 << 12, Capability.PUBLIC),
    (1 << 13, Capability.LOCAL_KEY),
    (1 << 14, Capability.CASH),
    (1 << 15, Capability.IEC15118),
    (1 << 16, Capability.DIRECT_REMOTE),
]
CAPABILITY_BIT_BY_MEMBER: dict[Capability, int] = {item: bit for bit, item in CAPABILITY_BITS}


class ChargingStation(BaseModel):
    __tablename__ = 'charging_station'
    parking_spaces_list_validator: list[ParkingSpace] = ListValidator(DataclassValidator(ParkingSpace))

    __table_args__ = (
        # Includes the id, so that the tiles can join location -> charging_station -> evse with an index-only scan.
        Index('ix_charging_station_location_id', 'location_id', postgresql_include=['id']),
        Index('ix_charging_station_modified', 'modified'),
    )

    location_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey('location.id', use_alter=True),
        nullable=False,
    )
    location: Mapped['Location'] = relationship('Location', back_populates='charging_pool')

    evses: Mapped[list['Evse']] = relationship(
        'Evse',
        back_populates='charging_station',
        cascade='all, delete, delete-orphan',
    )
    images: Mapped[list['Image']] = relationship(
        'Image',
        secondary=ChargingStationImageAssociation.__table__,
        back_populates='charging_pool',
    )

    uid: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    _capabilities: Mapped[int | None] = mapped_column('capabilities', Integer, nullable=True)
    floor_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    physical_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_updated: Mapped[datetime] = mapped_column(UtcDateTime(), nullable=False, index=True)
    go_live_date: Mapped[date | None] = mapped_column(Date(), nullable=True)

    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 7), nullable=True)
    lon: Mapped[Decimal | None] = mapped_column(Numeric(10, 7), nullable=True)
    _directions: Mapped[str | None] = mapped_column('directions', Text, nullable=True)

    max_power_unit: Mapped[ChargingRateUnit | None] = mapped_column(SqlalchemyEnum(ChargingRateUnit), nullable=True)
    max_power_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    service_type: Mapped[ServiceType | None] = mapped_column(SqlalchemyEnum(ServiceType), nullable=True)
    _user_interface_languages: Mapped[str | None] = mapped_column(
        'user_interface_languages',
        String(255),
        nullable=True,
    )
    _parking_spaces: Mapped[str] = mapped_column('parking_spaces', Text, nullable=False, default='[]')

    @hybrid_property
    def user_interface_languages(self) -> list[str] | None:
        if self._user_interface_languages is None:
            return None
        return self._user_interface_languages.split('|')

    @user_interface_languages.setter
    def user_interface_languages(self, languages: list[str] | None) -> None:
        if languages is None:
            self._user_interface_languages = None
            return
        self._user_interface_languages = '|'.join(languages)

    @hybrid_property
    def capabilities(self) -> list[Capability]:
        if self._capabilities is None:
            return []
        return [item for bit, item in CAPABILITY_BITS if bit & self._capabilities]

    @capabilities.setter
    def capabilities(self, capabilities: list[Capability] | None) -> None:
        self._capabilities = 0
        if capabilities is None:
            return
        for capability in capabilities:
            self._capabilities = self._capabilities | CAPABILITY_BIT_BY_MEMBER[capability]

    @hybrid_property
    def directions(self) -> list[dict[str, str]] | None:
        if self._directions is None:
            return None

        return json.loads(self._directions)

    @directions.setter
    def directions(self, directions: list[dict[str, str]] | None) -> None:
        if directions is None:
            self._directions = None
            return
        self._directions = json.dumps(directions, cls=DefaultJSONEncoder)

    @hybrid_property
    def parking_spaces(self) -> list[ParkingSpace]:
        if not self._parking_spaces:
            return []
        data = json.loads(self._parking_spaces)
        return self.parking_spaces_list_validator.validate(data)

    @parking_spaces.setter
    def parking_spaces(self, items: list[ParkingSpace]) -> None:
        self._parking_spaces = json.dumps([item.to_dict() for item in items], cls=DefaultJSONEncoder)

    def to_dict(self, *args, ignore: list[str] | None = None, strict: bool = False, **kwargs) -> dict:
        ignore = ignore or []
        ignore += [
            'id',
            'location_id',
            'created',
            'modified',
            'lat',
            'lon',
            'max_power_unit',
            'max_power_value',
            'go_live_date',
            'uid',
            'evses',
            'images',
        ]

        result = super().to_dict(*args, ignore=ignore, **kwargs)

        # OCPI id has to be a string
        result['id'] = str(self.id)

        if not strict:
            result['original_uid'] = self.uid
            result['modified_at'] = self.modified
            if self.go_live_date:
                result['go_live_date'] = self.go_live_date

            if self.max_power_unit is not None or self.max_power_value is not None:
                result['max_power'] = {
                    'unit': self.max_power_unit,
                    'value': self.max_power_value,
                }

        if self.lat is not None and self.lon is not None:
            result['coordinates'] = {
                'latitude': float(self.lat),
                'longitude': float(self.lon),
            }

        return result
