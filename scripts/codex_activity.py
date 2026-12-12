"""Render the Codex Profile's account token activity for the GitHub README."""
import json
import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path
from threading import Timer

from profile_io import SHANGHAI, atomic_write, number
from profile_render import account_activity


def read_usage():
    """Read account aggregates over the official app-server stdio transport."""
    with subprocess.Popen(
        ['codex', 'app-server', '--stdio'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    ) as process:
        def send(message):
            process.stdin.write(json.dumps(message) + '\n')
            process.stdin.flush()

        def receive(request_id):
            for line in process.stdout:
                response = json.loads(line)
                if response.get('id') == request_id:
                    if 'error' in response:
                        raise ValueError('Codex app-server refused the request')
                    return response['result']
            raise ValueError('Codex app-server closed or timed out')

        timeout = Timer(30, process.kill)
        timeout.start()
        try:
            send({'method': 'initialize', 'id': 0, 'params': {'clientInfo': {
                'name': 'github_profile_activity', 'title': 'GitHub Profile Activity', 'version': '1.0.0',
            }}})
            receive(0)
            send({'method': 'initialized'})
            send({'method': 'account/usage/read', 'id': 1})
            return receive(1)
        finally:
            timeout.cancel()
            process.kill()


def read_buckets(usage):
    buckets = usage['dailyUsageBuckets']
    if not isinstance(buckets, list) or not buckets:
        raise ValueError('Daily usage buckets are unavailable')
    daily = {}
    for bucket in buckets:
        day = date.fromisoformat(bucket['startDate'])
        if day in daily:
            raise ValueError('Duplicate daily usage bucket')
        daily[day] = number(bucket['tokens'])
    summary = usage.get('summary')
    lifetime = summary.get('lifetimeTokens') if summary is not None else None
    return daily, number(lifetime) if lifetime is not None else None


def refresh(root, usage, as_of):
    daily, lifetime = read_buckets(usage)
    views = account_activity(daily, lifetime, as_of)
    for name, image in views.items():
        atomic_write(root / 'assets' / f'codex-activity-{name}.svg', image)


def main():
    try:
        usage = read_usage()
        refresh(Path(__file__).resolve().parents[1], usage, datetime.now(SHANGHAI).date())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # Keep account payloads and app-server diagnostics out of the sync log.
        print('Codex activity sync failed. Check Codex CLI, ChatGPT sign-in, and network.', file=sys.stderr)
        return 1
    print('Refreshed Codex account activity charts.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
