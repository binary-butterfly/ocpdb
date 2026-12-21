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

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

LOCATIONS_PATH = '/api/public/v1/locations'
EVSES_PATH = '/api/public/v1/evses'

# The EVSE endpoint allows at most 1000 items per page
EVSE_PAGE_SIZE = 1000
LOCATION_UPDATE_PAGE_SIZE = 1000
SNAPSHOT_PAGE_SIZE = 10000


def format_timestamp(value: datetime) -> str:
    """
    Formats a timestamp as the API expects it. Fractions of a second are truncated, which just widens the requested
    time range a little, so nothing gets lost.
    """
    return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


@dataclass(kw_only=True)
class Scope:
    """
    Filters which restrict the synchronized dataset. They are applied to every request, so snapshots and incremental
    updates always cover the same part of the dataset.
    """

    source_uids: list[str] = field(default_factory=list)
    exclude_source_uids: list[str] = field(default_factory=list)

    def to_params(self) -> dict[str, str]:
        params: dict[str, str] = {}
        if self.source_uids:
            params['source_uids'] = ','.join(self.source_uids)
        if self.exclude_source_uids:
            params['exclude_source_uids'] = ','.join(self.exclude_source_uids)
        return params

    def to_key(self) -> str:
        """
        Stable representation, used to detect a local store which was synchronized with a different scope.
        """
        return '&'.join(f'{key}={value}' for key, value in sorted(self.to_params().items()))


class OcpdbApiClient:
    """
    Minimal client for the OCPDB public API v1. It just knows how to fetch all pages of a paginated list endpoint.
    """

    def __init__(
        self,
        *,
        base_url: str,
        user_agent: str,
        timeout: float = 120,
    ):
        self.base_url = base_url.rstrip('/')
        # `next_path` contains the full path including a possible prefix like /ocpdb, so it has to be combined with
        # the origin and not with the base url
        split_url = urlsplit(self.base_url)
        self.origin = f'{split_url.scheme}://{split_url.netloc}'
        self.timeout = timeout

        self.session = requests.Session()
        self.session.headers['User-Agent'] = user_agent
        self.session.headers['Accept'] = 'application/json'
        retry = Retry(
            total=5,
            backoff_factor=2,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=['GET'],
            respect_retry_after_header=True,
        )
        self.session.mount('http://', HTTPAdapter(max_retries=retry))
        self.session.mount('https://', HTTPAdapter(max_retries=retry))

    def iter_pages(self, path: str, params: dict[str, Any]) -> Iterator[list[dict[str, Any]]]:
        """
        Yields the items of every page of a paginated endpoint. Follows `next_path` until it is missing. Raises on any
        error, so a caller never mistakes a partially fetched result for a complete one.
        """
        url: str = f'{self.base_url}{path}'
        request_params: dict[str, Any] | None = params
        page_count = 0
        item_count = 0

        while True:
            response = self.session.get(url, params=request_params, timeout=self.timeout)
            response.raise_for_status()
            data = response.json()

            items = data.get('items', [])
            page_count += 1
            item_count += len(items)
            logger.debug(
                'fetched page %s of %s with %s items (%s / %s)',
                page_count,
                path,
                len(items),
                item_count,
                data.get('total_count'),
            )
            yield items

            next_path = data.get('next_path')
            if not next_path:
                return
            # next_path already contains all query parameters
            url = f'{self.origin}{next_path}'
            request_params = None

    def iter_locations(
        self,
        *,
        scope: Scope,
        modified_since: datetime | None = None,
        limit: int = LOCATION_UPDATE_PAGE_SIZE,
    ) -> Iterator[list[dict[str, Any]]]:
        params: dict[str, Any] = {'sorted_by': 'id', 'limit': limit, **scope.to_params()}
        if modified_since is not None:
            params['modified_since'] = format_timestamp(modified_since)
        return self.iter_pages(LOCATIONS_PATH, params)

    def iter_evses(
        self,
        *,
        scope: Scope,
        modified_since: datetime,
    ) -> Iterator[list[dict[str, Any]]]:
        params: dict[str, Any] = {
            'sorted_by': 'id',
            'limit': EVSE_PAGE_SIZE,
            'modified_since': format_timestamp(modified_since),
            **scope.to_params(),
        }
        return self.iter_pages(EVSES_PATH, params)
