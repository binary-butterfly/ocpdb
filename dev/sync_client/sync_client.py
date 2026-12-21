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

import argparse
import logging
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from local_store import (
    EVSE_CURSOR_KEY,
    LOCATION_CURSOR_KEY,
    SCOPE_KEY,
    SNAPSHOT_AT_KEY,
    LocalStore,
    UpdateStats,
)
from ocpdb_api_client import SNAPSHOT_PAGE_SIZE, OcpdbApiClient, Scope

logger = logging.getLogger('sync_client')

DEFAULT_BASE_URL = 'https://api.mobidata-bw.de/ocpdb'
DEFAULT_USER_AGENT = 'ocpdb-sync-client-example'
DEFAULT_DATABASE = Path('ocpdb_sync.sqlite')
RETRY_DELAY = timedelta(minutes=5)


class SyncError(Exception):
    pass


class SyncClient:
    """
    Keeps a local copy of OCPDB in sync, using the three access patterns described in docs/access_strategies.md:
    EVSE updates, location updates and full snapshots.
    """

    def __init__(
        self,
        *,
        api_client: OcpdbApiClient,
        store: LocalStore,
        scope: Scope,
        overlap: timedelta,
    ):
        self.api_client = api_client
        self.store = store
        self.scope = scope
        self.overlap = overlap

    def has_snapshot(self) -> bool:
        return self.store.get_state(SNAPSHOT_AT_KEY) is not None

    def _get_cursor(self, key: str) -> datetime:
        if not self.has_snapshot():
            raise SyncError('No snapshot yet: run a snapshot first, incremental updates need its start time as cursor.')
        if self.store.get_state(SCOPE_KEY) != self.scope.to_key():
            raise SyncError(
                'The local store was synchronized with a different scope: run a snapshot first, which replaces the '
                'local dataset with the new scope.',
            )
        cursor = self.store.get_timestamp_state(key)
        if cursor is None:
            raise SyncError(f'Missing cursor {key}.')
        return cursor

    def snapshot(self) -> UpdateStats:
        """
        Fetches the complete dataset and replaces the local one. Local locations missing in the snapshot are deleted,
        but only after all pages were fetched successfully. Both incremental cursors are reset to the start time of the
        snapshot, so EVSE and location updates continue seamlessly.
        """
        stats = UpdateStats()
        snapshot_started_at = datetime.now(tz=timezone.utc)
        logger.info('snapshot: started')

        self.store.start_snapshot()
        try:
            for locations in self.api_client.iter_locations(scope=self.scope, limit=SNAPSHOT_PAGE_SIZE):
                self.store.add_snapshot_locations(locations, stats)
            self.store.finish_snapshot(
                snapshot_started_at=snapshot_started_at,
                scope_key=self.scope.to_key(),
                stats=stats,
            )
        except BaseException:
            # Discard the partial snapshot and keep the current local state
            self.store.abort_snapshot()
            raise

        logger.info('snapshot: finished in %s, %s', datetime.now(tz=timezone.utc) - snapshot_started_at, stats)
        return stats

    def update_locations(self) -> UpdateStats:
        """
        Fetches all locations which changed since the last run, including new locations and new or removed EVSEs.
        """
        stats = UpdateStats()
        cursor = self._get_cursor(LOCATION_CURSOR_KEY)
        request_started_at = datetime.now(tz=timezone.utc)

        for locations in self.api_client.iter_locations(scope=self.scope, modified_since=cursor - self.overlap):
            self.store.upsert_locations(locations, stats)

        # The request start time becomes the new cursor: changes during the fetch are picked up by the next run
        self.store.set_cursor(LOCATION_CURSOR_KEY, request_started_at)
        logger.info('location update: %s', stats)
        return stats

    def update_evses(self) -> UpdateStats:
        """
        Fetches all EVSEs which changed since the last run, mainly realtime status changes, and replaces known EVSEs.
        """
        stats = UpdateStats()
        cursor = self._get_cursor(EVSE_CURSOR_KEY)
        request_started_at = datetime.now(tz=timezone.utc)

        for evses in self.api_client.iter_evses(scope=self.scope, modified_since=cursor - self.overlap):
            self.store.replace_evses(evses, stats)

        self.store.set_cursor(EVSE_CURSOR_KEY, request_started_at)
        logger.info('evse update: %s', stats)
        return stats

    def run(
        self,
        *,
        evse_interval: timedelta,
        location_interval: timedelta,
        snapshot_interval: timedelta,
    ) -> None:
        """
        Runs all three access patterns forever, each at its own interval. A failed run is logged and retried after
        RETRY_DELAY at the latest: as the cursors only move on success, nothing is lost.
        """
        intervals = {
            'snapshot': snapshot_interval,
            'location update': location_interval,
            'evse update': evse_interval,
        }
        tasks = {
            'snapshot': self.snapshot,
            'location update': self.update_locations,
            'evse update': self.update_evses,
        }

        # Continue with the schedule of the local store. Without a valid snapshot, everything is due now, and the
        # snapshot runs first, as incremental updates need its start time as cursor.
        now = datetime.now(tz=timezone.utc)
        next_runs: dict[str, datetime] = {name: now for name in tasks}
        if self.has_snapshot() and self.store.get_state(SCOPE_KEY) == self.scope.to_key():
            for name, key in (
                ('snapshot', SNAPSHOT_AT_KEY),
                ('location update', LOCATION_CURSOR_KEY),
                ('evse update', EVSE_CURSOR_KEY),
            ):
                next_runs[name] = self.store.get_timestamp_state(key) + intervals[name]

        while True:
            for name, task in tasks.items():
                started_at = datetime.now(tz=timezone.utc)
                if started_at < next_runs[name]:
                    continue
                try:
                    task()
                except Exception:
                    retry_delay = min(intervals[name], RETRY_DELAY)
                    logger.exception('%s failed, retrying in %s', name, retry_delay)
                    next_runs[name] = started_at + retry_delay
                    if name == 'snapshot' and not self.has_snapshot():
                        # Incremental updates cannot run without a snapshot
                        break
                    continue

                next_runs[name] = started_at + intervals[name]
                if name == 'snapshot':
                    # A snapshot covers everything the incremental updates would deliver until now
                    next_runs['location update'] = started_at + location_interval
                    next_runs['evse update'] = started_at + evse_interval
            time.sleep(1)

    def print_status(self) -> None:
        print(f'snapshot at:       {self.store.get_state(SNAPSHOT_AT_KEY)}')
        print(f'location cursor:   {self.store.get_state(LOCATION_CURSOR_KEY)}')
        print(f'evse cursor:       {self.store.get_state(EVSE_CURSOR_KEY)}')
        print(f'scope:             {self.store.get_state(SCOPE_KEY)!r} (configured: {self.scope.to_key()!r})')
        print(f'locations:         {self.store.count_locations()}')
        print(f'evses:             {self.store.count_evses()}')


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Example client which keeps a local copy of OCPDB in sync, see docs/access_strategies.md.',
    )
    parser.add_argument('--base-url', default=DEFAULT_BASE_URL, help=f'OCPDB base url (default: {DEFAULT_BASE_URL})')
    parser.add_argument('--user-agent', default=DEFAULT_USER_AGENT)
    parser.add_argument(
        '--database',
        type=Path,
        default=DEFAULT_DATABASE,
        help=f'SQLite file of the local copy (default: {DEFAULT_DATABASE})',
    )
    parser.add_argument(
        '--source-uid',
        action='append',
        default=[],
        dest='source_uids',
        help='Restrict the dataset to this source. Can be given multiple times.',
    )
    parser.add_argument(
        '--exclude-source-uid',
        action='append',
        default=[],
        dest='exclude_source_uids',
        help='Exclude this source from the dataset. Can be given multiple times.',
    )
    parser.add_argument(
        '--overlap',
        type=float,
        default=2,
        help='Overlap window in minutes, subtracted from the cursors of incremental updates (default: 2)',
    )
    parser.add_argument('--timeout', type=float, default=120, help='Request timeout in seconds (default: 120)')
    parser.add_argument('--verbose', '-v', action='store_true', help='Log every fetched page')

    subparsers = parser.add_subparsers(dest='command', required=True)
    subparsers.add_parser('snapshot', help='Fetch the complete dataset and replace the local copy')
    subparsers.add_parser('update-locations', help='Fetch locations modified since the last location update')
    subparsers.add_parser('update-evses', help='Fetch EVSEs modified since the last EVSE update')
    subparsers.add_parser('status', help='Show cursors and size of the local copy')

    run_parser = subparsers.add_parser('run', help='Run all three access patterns at their intervals')
    run_parser.add_argument(
        '--evse-interval',
        type=float,
        default=1,
        help='EVSE update interval in minutes (default: 1)',
    )
    run_parser.add_argument(
        '--location-interval',
        type=float,
        default=30,
        help='Location update interval in minutes (default: 30)',
    )
    run_parser.add_argument(
        '--snapshot-interval',
        type=float,
        default=24,
        help='Snapshot interval in hours (default: 24)',
    )

    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format='%(asctime)s %(levelname)s %(message)s',
    )
    # Keep the page logging of the client, but not the connection logging of urllib3
    logging.getLogger('urllib3').setLevel(logging.WARNING)

    store = LocalStore(args.database)
    sync_client = SyncClient(
        api_client=OcpdbApiClient(base_url=args.base_url, user_agent=args.user_agent, timeout=args.timeout),
        store=store,
        scope=Scope(source_uids=args.source_uids, exclude_source_uids=args.exclude_source_uids),
        overlap=timedelta(minutes=args.overlap),
    )

    try:
        if args.command == 'snapshot':
            sync_client.snapshot()
        elif args.command == 'update-locations':
            sync_client.update_locations()
        elif args.command == 'update-evses':
            sync_client.update_evses()
        elif args.command == 'status':
            sync_client.print_status()
        elif args.command == 'run':
            sync_client.run(
                evse_interval=timedelta(minutes=args.evse_interval),
                location_interval=timedelta(minutes=args.location_interval),
                snapshot_interval=timedelta(hours=args.snapshot_interval),
            )
    except SyncError as e:
        logger.error(str(e))
        sys.exit(1)
    except KeyboardInterrupt:
        pass
    finally:
        store.close()


if __name__ == '__main__':
    main()
