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
from itertools import chain
from typing import Any

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from .base import BaseModel
from .charging_station import ChargingStation
from .connector import Connector
from .evse import Evse
from .tariff import Tariff


def _has_column_changes(obj: BaseModel) -> bool:
    """
    True if a column of the object itself changed, in contrast to just one of its relationships.
    """
    state = inspect(obj)
    return any(
        state.attrs[column_attr.key].history.has_changes()
        for column_attr in state.mapper.column_attrs
        if column_attr.key != 'modified'
    )


def _get_parents(obj: Any) -> list[BaseModel | None]:
    """
    Objects which render this object as part of their API output, so they have to count as modified, too.
    """
    if isinstance(obj, Connector):
        evse = obj.evse
        charging_station = evse.charging_station if evse is not None else None
        location = charging_station.location if charging_station is not None else None
        return [evse, charging_station, location]
    if isinstance(obj, Evse):
        charging_station = obj.charging_station
        location = charging_station.location if charging_station is not None else None
        return [charging_station, location]
    if isinstance(obj, ChargingStation):
        return [obj.location]
    return []


def _get_dependants(obj: Any) -> list[BaseModel]:
    """
    Objects which contain fields of this object in their API output, so they have to count as modified if one of the
    columns of this object changes.
    """
    if isinstance(obj, ChargingStation):
        # EVSE outputs contain capabilities, floor level, coordinates and directions of their charging station
        return list(obj.evses)
    if isinstance(obj, Tariff):
        # OCPI 2.2 tariffs are tariff associations merged with their tariff
        return list(obj.tariff_associations)
    return []


@event.listens_for(Session, 'before_flush')
def propagate_modified(session: Session, flush_context: Any, instances: Any) -> None:
    """
    The `modified` timestamp of an object defines when its API output changed the last time, which is the base of the
    `modified_since` filter. A plain `onupdate` is not sufficient for that, because:

    * it does not fire if just a relationship changed, e.g. a connector got added to an EVSE
    * the API output of locations, charging stations and EVSEs contains their children, and the output of EVSEs and
      OCPI 2.2 tariffs contains fields of other objects, so changes have to be propagated

    Just net changes count: setting an attribute to its current value does not change `modified`.
    """
    now = datetime.now(tz=timezone.utc)

    # First collect all changes, as touching objects changes their state
    changes: list[tuple[BaseModel, bool]] = []
    for obj in chain(session.new, session.dirty, session.deleted):
        if not isinstance(obj, BaseModel):
            continue
        if obj in session.new or obj in session.deleted:
            changes.append((obj, False))
            continue
        if session.is_modified(obj):
            changes.append((obj, _has_column_changes(obj)))

    touched_ids: set[int] = set()

    def touch(item: BaseModel | None) -> None:
        # New objects get their timestamp by default, and an explicitly set timestamp is kept
        if item is None or id(item) in touched_ids or item in session.new or item in session.deleted:
            return
        touched_ids.add(id(item))
        if inspect(item).attrs.modified.history.has_changes():
            return
        item.modified = now

    for obj, has_column_changes in changes:
        touch(obj)

        for parent in _get_parents(obj):
            touch(parent)

        if has_column_changes:
            for dependant in _get_dependants(obj):
                touch(dependant)
