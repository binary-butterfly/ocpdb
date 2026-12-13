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

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import InstrumentedAttribute, selectinload
from validataclass_search_queries.pagination import PaginatedResult
from validataclass_search_queries.search_queries import BaseSearchQuery

from webapp.common.sqlalchemy import Query
from webapp.models.connector_tariff_association import ConnectorTariffAssociation
from webapp.models.evse_tariff_association import EvseTariffAssociation
from webapp.models.tariff_association import TariffAssociation

from .base_repository import BaseRepository
from .exceptions import ObjectNotFoundException


class TariffAssociationRepository(BaseRepository[TariffAssociation]):
    model_cls = TariffAssociation

    def fetch_tariff_association_by_id(
        self,
        tariff_association_id: int,
        *,
        include_tariff: bool = True,
    ) -> TariffAssociation:
        query = self.session.query(TariffAssociation)
        if include_tariff:
            query = query.options(selectinload(TariffAssociation.tariff))
        result = query.filter(TariffAssociation.id == tariff_association_id).first()
        if result is None:
            raise ObjectNotFoundException(f'tariff association with id {tariff_association_id} not found')
        return result

    def fetch_tariff_associations(
        self,
        search_query: BaseSearchQuery | None = None,
        *,
        include_tariff: bool = True,
    ) -> PaginatedResult[TariffAssociation]:
        query = self.session.query(TariffAssociation)
        if include_tariff:
            query = query.options(selectinload(TariffAssociation.tariff))
        return self._search_and_paginate(query, search_query)

    def fetch_evse_ids_by_tariff_association_ids(self, tariff_association_ids: list[int]) -> dict[int, list[int]]:
        """
        A tariff association can apply to thousands of EVSEs, but just their IDs are needed. They are read directly
        from the link table, because loading them via the ORM relationship (with a join to the EVSE table and an
        EVSE object per link) is about ten times slower.
        """
        return self._fetch_linked_ids_by_tariff_association_ids(
            tariff_association_id_column=EvseTariffAssociation.tariff_association_id,
            linked_id_column=EvseTariffAssociation.evse_id,
            tariff_association_ids=tariff_association_ids,
        )

    def fetch_connector_ids_by_tariff_association_ids(self, tariff_association_ids: list[int]) -> dict[int, list[int]]:
        """
        See fetch_evse_ids_by_tariff_association_ids() for why the IDs are read directly from the link table.
        """
        return self._fetch_linked_ids_by_tariff_association_ids(
            tariff_association_id_column=ConnectorTariffAssociation.tariff_association_id,
            linked_id_column=ConnectorTariffAssociation.connector_id,
            tariff_association_ids=tariff_association_ids,
        )

    def _fetch_linked_ids_by_tariff_association_ids(
        self,
        tariff_association_id_column: InstrumentedAttribute[int],
        linked_id_column: InstrumentedAttribute[int],
        tariff_association_ids: list[int],
    ) -> dict[int, list[int]]:
        linked_ids_by_tariff_association_id: dict[int, list[int]] = defaultdict(list)
        if not tariff_association_ids:
            return linked_ids_by_tariff_association_id

        rows = self.session.execute(
            select(tariff_association_id_column, linked_id_column)
            .where(tariff_association_id_column.in_(tariff_association_ids))
            .order_by(tariff_association_id_column, linked_id_column),
        )
        for tariff_association_id, linked_id in rows:
            linked_ids_by_tariff_association_id[tariff_association_id].append(linked_id)

        return linked_ids_by_tariff_association_id

    def _filter_by_search_query(self, query: Query, search_query: BaseSearchQuery | None) -> Query:
        if search_query is None:
            return query

        for _param_name, bound_filter in search_query.get_search_filters():
            if _param_name in [
                'source_uid',
                'source_uids',
                'exclude_source_uid',
                'exclude_source_uids',
                'tariff_id',
            ]:
                continue

            query = self._apply_bound_search_filter(query, bound_filter)

        if source_uid := getattr(search_query, 'source_uid', None):
            query = query.filter(TariffAssociation.source == source_uid)

        if source_uids := getattr(search_query, 'source_uids', None):
            query = query.filter(TariffAssociation.source.in_(source_uids))

        if exclude_source_uid := getattr(search_query, 'exclude_source_uid', None):
            query = query.filter(TariffAssociation.source != exclude_source_uid)

        if exclude_source_uids := getattr(search_query, 'exclude_source_uids', None):
            query = query.filter(TariffAssociation.source.notin_(exclude_source_uids))

        if tariff_id := getattr(search_query, 'tariff_id', None):
            query = query.filter(TariffAssociation.tariff_id == tariff_id)

        return query
