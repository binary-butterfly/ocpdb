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

from validataclass_search_queries.pagination import PaginatedResult

from webapp.models.tariff_association import TariffAssociation
from webapp.public_api.base_handler import PublicApiBaseHandler
from webapp.repositories.tariff_association_repository import TariffAssociationRepository

from .tariff_association_mapper import TariffAssociationMapper
from .tariff_association_search_queries import TariffAssociationSearchQuery


class TariffAssociationHandler(PublicApiBaseHandler):
    tariff_association_repository: TariffAssociationRepository

    def __init__(self, *args, tariff_association_repository: TariffAssociationRepository, **kwargs):
        super().__init__(*args, **kwargs)
        self.tariff_association_repository = tariff_association_repository

    def get_tariff_associations(self, query: TariffAssociationSearchQuery) -> PaginatedResult[dict]:
        # The mapper just renders the tariff ID, so the tariff itself is not needed.
        tariff_associations = self.tariff_association_repository.fetch_tariff_associations(query, include_tariff=False)
        return PaginatedResult(
            self._map_tariff_associations(list(tariff_associations)),
            total_count=tariff_associations.total_count,
        )

    def get_tariff_association(self, tariff_association_id: int) -> dict:
        tariff_association = self.tariff_association_repository.fetch_tariff_association_by_id(
            tariff_association_id,
            include_tariff=False,
        )
        return self._map_tariff_associations([tariff_association])[0]

    def _map_tariff_associations(self, tariff_associations: list[TariffAssociation]) -> list[dict]:
        tariff_association_ids = [tariff_association.id for tariff_association in tariff_associations]
        repository = self.tariff_association_repository
        evse_ids_by_tariff_association_id = repository.fetch_evse_ids_by_tariff_association_ids(tariff_association_ids)
        connector_ids_by_tariff_association_id = repository.fetch_connector_ids_by_tariff_association_ids(
            tariff_association_ids,
        )
        return [
            TariffAssociationMapper.map_tariff_association_to_ocpi(
                tariff_association,
                evse_ids=evse_ids_by_tariff_association_id.get(tariff_association.id, []),
                connector_ids=connector_ids_by_tariff_association_id.get(tariff_association.id, []),
            )
            for tariff_association in tariff_associations
        ]
