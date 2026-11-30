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

from typing import Any


def add_evse_id_external_identifier(data: Any, refill_point_id: str, evse_id: str) -> None:
    """
    Adds an external identifier of type evseId to the electric charging point with the given idG, the way suppliers
    like Eco-Movement publish the EVSE ID beside their internal point id.
    """
    if isinstance(data, list):
        for item in data:
            add_evse_id_external_identifier(item, refill_point_id, evse_id)
        return

    if not isinstance(data, dict):
        return

    electric_charging_point = data.get('aegiElectricChargingPoint')
    if isinstance(electric_charging_point, dict) and electric_charging_point.get('idG') == refill_point_id:
        electric_charging_point['externalIdentifier'] = [
            {
                'identifier': evse_id,
                'typeOfIdentifier': {'value': 'extendedG', 'extendedValueG': 'evseId'},
            },
        ]

    for value in data.values():
        add_evse_id_external_identifier(value, refill_point_id, evse_id)
