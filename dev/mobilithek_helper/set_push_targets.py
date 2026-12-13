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

Sets the push target of Mobilithek subscriptions, so that the Mobilithek pushes realtime data to the OCPDB DATEX II
endpoint. Subscriptions which already push to the given URL are skipped. Push targets can just be set for ACTIVE
subscriptions, so REQUESTED ones have to be set again after the data provider approved them.

The input is a CSV with the columns source, realtime_subscription_id and push_url, where push_url is
<OCPDB base URL>/api/server/v1/datex/v3.5/<source uid>/realtime?key=<api_key of the source>.

Usage: python dev/mobilithek_helper/set_push_targets.py <push target csv> [<source uid> ...]
Without source uids, all rows of the CSV are processed.
"""

import csv
import sys
from pathlib import Path

from mobilithek_client import MobilithekClient


def set_push_targets(input_path: Path, source_uids: list[str]):
    client = MobilithekClient()
    with input_path.open(encoding='utf-8') as input_file:
        rows = list(csv.DictReader(input_file))
    if source_uids:
        rows = [row for row in rows if row['source'] in source_uids]

    for row in rows:
        source_uid = row['source']
        subscription_id = row['realtime_subscription_id']
        push_url = row['push_url']

        configuration = client.get_delivery_configuration(subscription_id)
        if configuration.get('deliveryMode') == 'PUSH' and configuration.get('consumerEndpointUrl') == push_url:
            print(f'{source_uid}: subscription {subscription_id} already set')
            continue

        try:
            client.set_push_target(subscription_id, push_url)
        except ValueError as e:
            print(f'{source_uid}: subscription {subscription_id} failed: {e}')
            continue

        configuration = client.get_delivery_configuration(subscription_id)
        verified = configuration.get('deliveryMode') == 'PUSH' and configuration.get('consumerEndpointUrl') == push_url
        print(f'{source_uid}: subscription {subscription_id} set, verified: {verified}')


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(f'Usage: {sys.argv[0]} <push target csv> [<source uid> ...]')
    set_push_targets(Path(sys.argv[1]), sys.argv[2:])
