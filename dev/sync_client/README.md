# OCPDB Sync Client Example

Example client which keeps a local copy of OCPDB in sync, following the strategy described in
[docs/access_strategies.md](../../docs/access_strategies.md):

1. **EVSE updates** (default: every minute) via `/api/public/v1/evses?modified_since=...` for realtime status
2. **Location updates** (default: every 30 minutes) via `/api/public/v1/locations?modified_since=...` for static
   changes, new locations and new or removed EVSEs
3. **Full snapshots** (default: once a day) via `/api/public/v1/locations` to remove deleted locations and to heal
   anything incremental updates cannot see

The client is standalone: it only needs Python 3.11+ and `requests`, and does not use any code of OCPDB itself. The
local copy is stored in a SQLite database, where every location is kept as complete JSON object including its EVSEs
and connectors.


## Files

| File                  | Description                                                                         |
|-----------------------|-------------------------------------------------------------------------------------|
| `sync_client.py`      | Command line interface and the three access patterns, including the scheduler loop. |
| `ocpdb_api_client.py` | HTTP client with retries and pagination via `next_path`.                            |
| `local_store.py`      | SQLite store for locations, an EVSE-to-location index and the cursors.              |


## Usage

```bash
pip install requests

# Initial snapshot, required before any incremental update
python sync_client.py snapshot

# Single incremental updates, e.g. for cron jobs
python sync_client.py update-evses
python sync_client.py update-locations

# Run all three patterns forever at their intervals
python sync_client.py run --evse-interval 1 --location-interval 30 --snapshot-interval 24

# Show cursors and size of the local copy
python sync_client.py status
```

Global options (to be given before the command):

| Option                       | Description                                                                         |
|------------------------------|-------------------------------------------------------------------------------------|
| `--base-url`                 | OCPDB base url, default `https://api.mobidata-bw.de/ocpdb`.                         |
| `--database`                 | SQLite file of the local copy, default `ocpdb_sync.sqlite`.                         |
| `--source-uid`               | Restrict the dataset to a source. Can be given multiple times.                      |
| `--exclude-source-uid`       | Exclude a source. Can be given multiple times.                                      |
| `--overlap`                  | Overlap window in minutes, subtracted from the cursors. Default `2`.                |
| `--user-agent`, `--timeout`  | Request settings.                                                                   |
| `-v`, `--verbose`            | Log every fetched page.                                                             |

Example for a dataset restricted to two sources:

```bash
python sync_client.py --source-uid datex2_msu --source-uid eliso snapshot
python sync_client.py --source-uid datex2_msu --source-uid eliso run
```

The scope is stored with the snapshot. Incremental updates refuse to run with a different scope, as the local copy
would mix datasets otherwise: run a new snapshot after changing the scope.


## How the rules of the access strategy are implemented

- **Request start time as cursor**: each run stores the time before its first request as new cursor, and only after
  all pages were fetched successfully. A failed run does not move the cursor, so the next run fetches everything again.
- **Overlap window**: the cursor minus `--overlap` is sent as `modified_since`. Receiving an object twice is harmless,
  as every write is an upsert.
- **Separate cursors** for EVSE and location updates, both reset to the snapshot start time by every snapshot.
- **Sorted by `id`** for stable pagination; all pages are fetched by following `next_path`.
- **EVSE updates do not create EVSEs**: unknown EVSEs are skipped, they arrive with the next location update.
- **Mind the order**: an incoming location or EVSE is only written if its `modified_at` is not older than the local
  one. If a location update contains an older state of an EVSE than a preceding EVSE update, the newer local EVSE is
  kept.
- **Delete what is missing, all or nothing**: a snapshot writes all locations and deletes missing ones in a single
  transaction. If any page fails, the transaction is rolled back and the local copy stays unchanged.
- **Scope deletions to the filter**: the same scope filters are sent with every request, and the local store only
  contains locations of this scope.
