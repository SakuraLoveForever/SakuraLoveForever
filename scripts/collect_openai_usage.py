#!/usr/bin/env python3
"""Read the selected OpenAI project's last 30 complete UTC days of model token use."""

import argparse
import json
import os
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


API_URL = "https://api.openai.com/v1/organization/usage/completions"
DAYS = 30
SECONDS_PER_DAY = 86400


class UsageError(Exception):
    """An operator-facing error that contains no request or response content."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_page(opener, query, admin_key):
    request = Request(API_URL + "?" + urlencode(query), method="GET",
                      headers={"Authorization": f"Bearer {admin_key}", "Accept": "application/json"})
    try:
        with opener(request, timeout=30) as response:
            page = json.load(response)
    except HTTPError as error:
        error.close()
        raise UsageError(f"OpenAI Usage API returned HTTP {error.code}.") from None
    except (URLError, OSError):
        raise UsageError("OpenAI Usage API request failed; check the network connection.") from None
    except ValueError:
        raise UsageError("OpenAI Usage API returned invalid JSON.") from None
    if (not isinstance(page, dict) or not isinstance(page.get("data"), list)
            or type(page.get("has_more")) is not bool):
        raise UsageError("OpenAI Usage API returned an invalid page.")
    return page


def collect(admin_key, project_id, now, opener):
    end = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=DAYS)
    first, last = int(start.timestamp()), int(end.timestamp())
    query = {"start_time": first, "end_time": last, "bucket_width": "1d", "limit": DAYS,
             "project_ids[]": project_id, "group_by[]": "project_id"}
    totals = {"input_tokens": 0, "output_tokens": 0}
    dates, cursors = set(), set()
    while True:
        page = fetch_page(opener, query, admin_key)
        for bucket in page["data"]:
            if not isinstance(bucket, dict):
                raise UsageError("OpenAI Usage API returned an invalid daily bucket.")
            time = bucket.get("start_time")
            results = bucket.get("results")
            if (type(time) is not int or not first <= time < last
                    or time % SECONDS_PER_DAY or bucket.get("end_time") != time + SECONDS_PER_DAY
                    or time in dates or not isinstance(results, list)):
                raise UsageError("OpenAI Usage API returned an invalid or duplicate daily bucket.")
            dates.add(time)
            for result in results:
                if not isinstance(result, dict) or result.get("project_id") != project_id:
                    raise UsageError("OpenAI Usage API response does not match the requested project scope.")
                for field in totals:
                    value = result.get(field)
                    if type(value) is not int or value < 0:
                        raise UsageError(f"OpenAI Usage API returned an invalid {field} count.")
                    totals[field] += value
        if not page["has_more"]:
            break
        cursor = page.get("next_page")
        if not isinstance(cursor, str) or not cursor or cursor in cursors or not page["data"]:
            raise UsageError("OpenAI Usage API returned invalid pagination.")
        cursors.add(cursor)
        query["page"] = cursor

    # The API includes cache reads and cache writes in input_tokens already.
    return {"schema_version": 1, "timezone": "UTC", "start_date": start.date().isoformat(),
            "end_date_exclusive": end.date().isoformat(), **totals,
            "total_tokens": sum(totals.values())}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            json.dump(value, out, indent=2)
            out.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None, *, environ=None, now=None, opener=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="Repository root in which to update data/ (defaults to this checkout).")
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    admin_key = env.get("OPENAI_ADMIN_KEY", "").strip()
    project_id = env.get("OPENAI_PROJECT_ID", "").strip()
    try:
        if not admin_key or any(not 33 <= ord(char) <= 126 for char in admin_key):
            raise UsageError("Set OPENAI_ADMIN_KEY to an OpenAI organization Admin API key.")
        if not re.fullmatch(r"proj_[A-Za-z0-9_-]+", project_id):
            raise UsageError("Set OPENAI_PROJECT_ID to the project ID (proj_...).")
        if opener is None:
            opener = build_opener(NoRedirect()).open
        snapshot = collect(admin_key, project_id, now or datetime.now(UTC), opener)
        total = snapshot["total_tokens"]
        write_json(args.output_root / "data/openai-usage.json", snapshot)
        write_json(args.output_root / "data/badges/openai-tokens.json", {
            "schemaVersion": 1, "label": f"OpenAI API ({DAYS}d)",
            "message": f"{total:,} tokens", "color": "10a37f",
        })
    except UsageError as error:
        print(error, file=sys.stderr)
        return 1
    except OSError:
        print("Could not write the OpenAI usage data; check output permissions.", file=sys.stderr)
        return 1
    print(f"OpenAI API: {total:,} tokens ({snapshot['start_date']} to "
          f"{snapshot['end_date_exclusive']}, end date excluded, UTC).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
