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
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS locations (
    id TEXT PRIMARY KEY,
    modified_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evses (
    uid TEXT PRIMARY KEY,
    location_id TEXT NOT NULL REFERENCES locations (id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_evses_location_id ON evses (location_id);
CREATE TABLE IF NOT EXISTS snapshot_location_ids (
    id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

EVSE_CURSOR_KEY = 'evse_cursor'
LOCATION_CURSOR_KEY = 'location_cursor'
SNAPSHOT_AT_KEY = 'snapshot_at'
SCOPE_KEY = 'scope'


def parse_timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result


def is_older(incoming: dict[str, Any], local: dict[str, Any]) -> bool:
    """
    True if the incoming object is an older state than the local one, based on `modified_at`.
    """
    incoming_modified_at = parse_timestamp(incoming.get('modified_at'))
    local_modified_at = parse_timestamp(local.get('modified_at'))
    if incoming_modified_at is None or local_modified_at is None:
        return False
    return incoming_modified_at < local_modified_at


@dataclass(kw_only=True)
class UpdateStats:
    received: int = 0
    written: int = 0
    skipped_older: int = 0
    skipped_unknown: int = 0
    deleted: int = 0

    def __str__(self) -> str:
        return (
            f'received {self.received}, written {self.written}, skipped as older {self.skipped_older}, '
            f'skipped as unknown {self.skipped_unknown}, deleted {self.deleted}'
        )


class LocalStore:
    """
    Local copy of the OCPDB dataset in a SQLite database. Locations are stored as complete JSON objects, including
    their EVSEs and connectors. The evses table is an index to find the location of an EVSE.
    """

    def __init__(self, path: Path):
        self.connection = sqlite3.connect(path)
        self.connection.execute('PRAGMA foreign_keys = ON')
        self.connection.executescript(SCHEMA)
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    # State

    def get_state(self, key: str) -> str | None:
        row = self.connection.execute('SELECT value FROM state WHERE key = ?', (key,)).fetchone()
        return row[0] if row else None

    def get_timestamp_state(self, key: str) -> datetime | None:
        return parse_timestamp(self.get_state(key))

    def _set_state(self, key: str, value: str) -> None:
        self.connection.execute(
            'INSERT INTO state (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value',
            (key, value),
        )

    def set_cursor(self, key: str, value: datetime) -> None:
        self._set_state(key, value.isoformat())
        self.connection.commit()

    # Reading

    def get_location(self, location_id: str) -> dict[str, Any] | None:
        row = self.connection.execute('SELECT data FROM locations WHERE id = ?', (location_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def count_locations(self) -> int:
        return self.connection.execute('SELECT COUNT(*) FROM locations').fetchone()[0]

    def count_evses(self) -> int:
        return self.connection.execute('SELECT COUNT(*) FROM evses').fetchone()[0]

    # Writing

    def _write_location(self, location: dict[str, Any]) -> None:
        location_id = location['id']
        self.connection.execute(
            'INSERT INTO locations (id, modified_at, data) VALUES (?, ?, ?) '
            'ON CONFLICT (id) DO UPDATE SET modified_at = excluded.modified_at, data = excluded.data',
            (location_id, location.get('modified_at'), json.dumps(location)),
        )
        # Rebuild the EVSE index of this location, as EVSEs might have been added or removed
        self.connection.execute('DELETE FROM evses WHERE location_id = ?', (location_id,))
        self.connection.executemany(
            'INSERT INTO evses (uid, location_id) VALUES (?, ?) '
            'ON CONFLICT (uid) DO UPDATE SET location_id = excluded.location_id',
            [(evse['uid'], location_id) for evse in location.get('evses', [])],
        )

    def upsert_locations(self, locations: list[dict[str, Any]], stats: UpdateStats) -> None:
        """
        Upserts a page of locations from a location update. A location update can contain an older state of an EVSE
        than an EVSE update which ran shortly before, so newer local EVSEs are kept.
        """
        for location in locations:
            stats.received += 1
            local_location = self.get_location(location['id'])
            if local_location is not None:
                if is_older(location, local_location):
                    stats.skipped_older += 1
                    continue
                local_evses = {evse['uid']: evse for evse in local_location.get('evses', [])}
                location['evses'] = [
                    local_evses[evse['uid']]
                    if evse['uid'] in local_evses and is_older(evse, local_evses[evse['uid']])
                    else evse
                    for evse in location.get('evses', [])
                ]
            self._write_location(location)
            stats.written += 1
        self.connection.commit()

    def replace_evses(self, evses: list[dict[str, Any]], stats: UpdateStats) -> None:
        """
        Replaces known EVSEs inside their locations. Unknown EVSEs are ignored: EVSE objects do not contain their
        location, and new EVSEs always update their location as well, so they arrive with the next location update.
        """
        for evse in evses:
            stats.received += 1
            row = self.connection.execute('SELECT location_id FROM evses WHERE uid = ?', (evse['uid'],)).fetchone()
            if row is None:
                stats.skipped_unknown += 1
                continue
            location = self.get_location(row[0])
            if location is None:
                stats.skipped_unknown += 1
                continue

            location_evses = location.get('evses', [])
            for index, local_evse in enumerate(location_evses):
                if local_evse['uid'] != evse['uid']:
                    continue
                if is_older(evse, local_evse):
                    stats.skipped_older += 1
                else:
                    location_evses[index] = evse
                    stats.written += 1
                break

            # The location keeps its own modified_at, so a later location update is not skipped as older
            self.connection.execute(
                'UPDATE locations SET data = ? WHERE id = ?',
                (json.dumps(location), location['id']),
            )
        self.connection.commit()

    # Snapshot

    def start_snapshot(self) -> None:
        self.connection.execute('DELETE FROM snapshot_location_ids')
        self.connection.commit()

    def add_snapshot_locations(self, locations: list[dict[str, Any]], stats: UpdateStats) -> None:
        """
        Collects the location ids of a running snapshot. The locations themselves are written at the end in the same
        transaction as the deletion, so a failed snapshot does not change the local dataset.
        """
        self.connection.executemany(
            'INSERT OR IGNORE INTO snapshot_location_ids (id) VALUES (?)',
            [(location['id'],) for location in locations],
        )
        for location in locations:
            stats.received += 1
            self._write_location(location)
            stats.written += 1
        # No commit: everything is committed or rolled back together in finish_snapshot / abort_snapshot

    def finish_snapshot(
        self,
        *,
        snapshot_started_at: datetime,
        scope_key: str,
        stats: UpdateStats,
    ) -> None:
        """
        Deletes every local location which was not part of the snapshot and resets both incremental cursors to the
        start time of the snapshot. Commits the complete snapshot at once.
        """
        cursor = self.connection.execute(
            'DELETE FROM locations WHERE id NOT IN (SELECT id FROM snapshot_location_ids)',
        )
        stats.deleted = cursor.rowcount
        self.connection.execute('DELETE FROM snapshot_location_ids')
        self._set_state(EVSE_CURSOR_KEY, snapshot_started_at.isoformat())
        self._set_state(LOCATION_CURSOR_KEY, snapshot_started_at.isoformat())
        self._set_state(SNAPSHOT_AT_KEY, snapshot_started_at.isoformat())
        self._set_state(SCOPE_KEY, scope_key)
        self.connection.commit()

    def abort_snapshot(self) -> None:
        self.connection.rollback()
        self.connection.execute('DELETE FROM snapshot_location_ids')
        self.connection.commit()
