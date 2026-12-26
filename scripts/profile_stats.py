"""Publish aggregate-only profile statistics; private transcripts stay on this PC."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

from profile_io import SHANGHAI, atomic_write, duration, number
from profile_render import overview

VERSION = "4.20.0"
TOOLS = {"codex": ("Codex", "#7aa2f7"), "dsh": ("DeepSeek Harness", "#bb9af7")}
# DSH generations routed through Alibaba Bailian; collected from the same local logs by
# scripts/collect-aliyun-usage.js, not by Tokscale (it reports no token counts for them).
ALIYUN = ("aliyun-bailian", "DeepSeek (Bailian)", "#ff9e64")
FIELDS = {"input": "input", "output": "output", "cache_read": "cacheRead",
          "cache_write": "cacheWrite", "reasoning": "reasoning"}
LABELS = {"tokens": "Tokens", "time": "使用时长"}


def normalize(graph, client):
    if graph["meta"]["version"] != VERSION:
        raise ValueError(f"Expected Tokscale {VERSION}; review schema before upgrading")
    daily = []
    for row in graph["contributions"]:
        day = date.fromisoformat(row["date"]).isoformat()
        if day > datetime.now(SHANGHAI).date().isoformat():
            raise ValueError("Unexpected future date in usage history")
        if any(item["client"] != client for item in row["clients"]):
            raise ValueError("Unexpected client in filtered export")
        counts = {key: number(row["tokenBreakdown"][source]) for key, source in FIELDS.items()}
        tokens = number(row["totals"]["tokens"])
        if sum(counts.values()) != tokens:
            raise ValueError("Token breakdown does not match daily total")
        daily.append({"date": day, "tokens": tokens, **counts,
                      "active_ms": number(row["activeTimeMs"])})
    daily.sort(key=lambda row: row["date"])
    if len({row["date"] for row in daily}) != len(daily):
        raise ValueError("Duplicate date in usage history")
    if sum(row["tokens"] for row in daily) != number(graph["summary"]["totalTokens"]):
        raise ValueError("Token daily sum does not match export total")
    metrics = graph["timeMetrics"]
    active_ms = number(metrics["totalActiveTimeMs"])
    # Tokscale floors per-day active time; the total may exceed the sum by a few ms.
    if abs(sum(row["active_ms"] for row in daily) - active_ms) > 1000:
        raise ValueError("Active time daily sum does not match export total")
    return {"daily": daily, "active_ms": active_ms,
            "sessions": number(metrics["sessionCount"]),
            "max_concurrent_sessions": number(metrics["maxConcurrentSessions"])}


def normalize_dsh(graph):
    """Local DSH scan: all providers, all zstd frames (Tokscale misses both)."""
    if graph["timezone"] != "Asia/Shanghai":
        raise ValueError("Unexpected timezone in DSH usage export")
    daily = []
    for row in graph["daily"]:
        day = date.fromisoformat(row["date"]).isoformat()
        if day > datetime.now(SHANGHAI).date().isoformat():
            raise ValueError("Unexpected future date in DSH usage history")
        # reasoning is a subset of output, so it must not be added again.
        counts = {key: number(row.get(key, 0)) for key in FIELDS}
        tokens = number(row["tokens"])
        # reasoning is already inside output for DSH usage, unlike Tokscale's rows.
        if sum(v for k, v in counts.items() if k != "reasoning") > tokens:
            raise ValueError("Token breakdown exceeds the DSH daily total")
        daily.append({"date": day, "tokens": tokens, **counts, "active_ms": 0})
    daily.sort(key=lambda row: row["date"])
    if len({row["date"] for row in daily}) != len(daily):
        raise ValueError("Duplicate date in DSH usage history")
    providers = {name: number(entry["tokens"]) for name, entry in graph["providers"].items()}
    if sum(providers.values()) != sum(row["tokens"] for row in daily):
        raise ValueError("DSH provider total does not match the daily total")
    # Bailian is not DSH-branded usage: it is billed by Alibaba Cloud.
    return {"daily": daily, "active_ms": 0, "providers": providers}


def check_history(previous, current):
    """Stop rather than silently publish reduced history after a log deletion."""
    seen = 0
    for client in previous["tools"]:
        seen += compare_days(client, previous["tools"][client]["daily"],
                             current["tools"][client]["daily"])
    provider = ALIYUN[0]
    if provider in previous.get("extra_tools", {}):
        seen += compare_days(provider, previous["extra_tools"][provider]["daily"],
                             current["extra_tools"][provider]["daily"])
    if not seen and previous.get("tools"):
        raise ValueError("Usage history disappeared entirely; restore logs or review --allow-decrease")


def compare_days(client, earlier, later):
    old = {row["date"]: row for row in earlier}
    new = {row["date"]: row for row in later}
    for day, row in old.items():
        if (day not in new or new[day]["tokens"] < row["tokens"]
                or new[day]["active_ms"] < row["active_ms"]):
            raise ValueError(f"History decreased for {client} on {day}; restore logs or review --allow-decrease")
    return len(old)


def retain_codex_history(previous, scanned):
    """Keep whole published days after log rotation, accepting only proven new usage."""
    if (type(previous.get("schema_version")) is not int or previous["schema_version"] != 1
            or previous.get("timezone") != "Asia/Shanghai"
            or previous.get("source") not in (f"tokscale@{VERSION}", f"tokscale@{VERSION} + DSH logs")):
        raise ValueError("Cannot retain Codex history from an unverified source or schema")
    if not isinstance(previous.get("updated_at"), str):
        raise ValueError("Cannot retain Codex history without a snapshot time")
    stamp = datetime.fromisoformat(previous["updated_at"])
    if stamp.tzinfo is None or stamp > datetime.now(SHANGHAI):
        raise ValueError("Cannot retain Codex history with an invalid snapshot time")
    cutoff = stamp.astimezone(SHANGHAI).date().isoformat()
    published = previous["tools"]["codex"]
    fields = ("tokens", "active_ms", *FIELDS)
    old = {}
    for row in published["daily"]:
        day = date.fromisoformat(row["date"]).isoformat()
        if day in old or day > cutoff or day != row["date"]:
            raise ValueError("Invalid published Codex dates")
        values = {key: number(row[key]) for key in fields}
        if sum(values[key] for key in FIELDS) != values["tokens"]:
            raise ValueError("Invalid published Codex token breakdown")
        old[day] = row
    if not old or not scanned["daily"]:
        raise ValueError("Codex history disappeared entirely; no verified update is available")
    remainder = number(published["active_ms"]) - sum(row["active_ms"] for row in old.values())
    if abs(remainder) > 1000:
        raise ValueError("Invalid published Codex active time")
    for key in ("sessions", "max_concurrent_sessions"):
        number(published[key])
    retained = published.get("history_retention")
    if retained is not None and (not isinstance(retained, dict)
            or retained.get("policy") != "retain-published-days"
            or not isinstance(retained.get("latest_complete_snapshot_at"), str)):
        raise ValueError("Invalid retained Codex history metadata")
    full_at = retained["latest_complete_snapshot_at"] if retained else previous["updated_at"]
    full_stamp = datetime.fromisoformat(full_at)
    if full_stamp.tzinfo is None or full_stamp > stamp:
        raise ValueError("Invalid retained Codex history metadata")
    new = {row["date"]: row for row in scanned["daily"]}

    def dominates(current, earlier):
        return all(current[key] >= earlier[key] for key in fields)

    complete = (all(day in new and dominates(new[day], row) for day, row in old.items())
                and all(scanned[key] >= published[key] for key in
                        ("active_ms", "sessions", "max_concurrent_sessions")))
    if complete:
        return scanned, False

    merged = dict(old)
    advanced = False
    for day, row in sorted(new.items()):
        # Older incomplete scans cannot prove that they contain a whole published day.
        if day < cutoff:
            continue
        earlier = old.get(day)
        if earlier is not None:
            differences = [row[key] - earlier[key] for key in fields]
            if any(value < 0 for value in differences):
                if any(value > 0 for value in differences):
                    raise ValueError(f"Conflicting Codex daily totals on {day}; retained history was not changed")
                continue
            if not any(differences):
                continue
        elif not row["tokens"] and not row["active_ms"]:
            continue
        merged[day] = row
        advanced = True
    if not advanced:
        last_active = max((day for day, row in old.items() if row["tokens"] or row["active_ms"]), default=None)
        if retained and last_active and new.get(last_active) == old[last_active]:
            return None, True
        raise ValueError("Codex logs are incomplete and contain no verified new usage; kept the published snapshot")
    result = {**published, "daily": [merged[day] for day in sorted(merged)],
              "active_ms": sum(row["active_ms"] for row in merged.values()) + remainder}
    result["history_retention"] = {
        "policy": "retain-published-days",
        "retained_dates": [day for day in sorted(old) if merged[day] == old[day] and new.get(day) != old[day]],
        "latest_complete_snapshot_at": full_at,
    }
    return result, True


def badge_values(tool):
    counts = {key: sum(row[key] for row in tool["daily"]) for key in FIELDS}
    values = {
        "tokens": sum(row["tokens"] for row in tool["daily"]),
        "noncache": counts["input"] + counts["output"] + counts["reasoning"],
        "input": counts["input"] + counts["cache_read"] + counts["cache_write"],
        "output": counts["output"] + counts["reasoning"],
        "cached": counts["cache_read"],
        "time": duration(tool["active_ms"]),
    }
    return values


def render_badges(root, data, clients=None):
    # Shields.io renders its existing endpoint template; no custom SVG/layout.
    # Per tool: a token total and a session clock; no cache split.
    for client in clients or data["tools"]:
        name, color = TOOLS[client]
        values = badge_values(data["tools"][client])
        for key in ("tokens", "time"):
            value = values[key]
            atomic_write(root / "data/badges" / f"{client}-{key}.json", json.dumps({
                "schemaVersion": 1, "label": f"{name} {LABELS[key]}",
                "message": f"{value:,}" if type(value) is int else value,
                "color": color.lstrip("#")}, ensure_ascii=False, indent=2) + "\n")
    provider, name, color = ALIYUN
    # Only the total: the split endpoints are published in the JSON, not as badges.
    if clients is None and provider in data.get("extra_tools", {}):
        total = data["extra_tools"][provider]["total"]
        atomic_write(root / "data/badges/aliyun-tokens.json", json.dumps({
            "schemaVersion": 1, "label": f"{name} {LABELS['tokens']}", "message": f"{total:,}",
            "color": color.lstrip("#")}, indent=2) + "\n")
    atomic_write(root / "data/badges/updated.json", json.dumps({
        "schemaVersion": 1, "label": "AI usage updated", "message": data["updated_at"],
        "color": "7aa2f7",
    }, indent=2) + "\n")


def render_snapshot(root, data, clients=None):
    # Render before writing: malformed saved data must not replace a good card.
    image = overview(data)
    render_badges(root, data, clients)
    atomic_write(root / "assets/codex-overview.svg", image)


def collect_dsh(args, temporary):
    """Node reads the DSH logs itself: Tokscale decodes only the first zstd frame."""
    path = args.import_dir / "dsh-usage.json" if args.import_dir else None
    if not path:
        node = shutil.which("node")
        if not node:
            raise ValueError("Node.js is required to aggregate DSH usage")
        path = Path(temporary) / "dsh-usage.json"
        script = Path(__file__).resolve().parent / "collect-dsh-usage.js"
        command = [node, str(script), "--out", str(path)]
        if args.home:
            command.append(str(args.home))
        command.extend(str(extra) for extra in args.import_home or [])
        result = subprocess.run(command, capture_output=True, timeout=300,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if result.returncode:
            diagnostics = result.stderr.decode("utf-8", errors="replace").strip()
            raise ValueError(f"DSH usage collection failed ({result.returncode}): {diagnostics[-4000:]}")
    if not path.exists():
        return {}
    return normalize_dsh(json.loads(path.read_text(encoding="utf-8-sig")))


def collect(args):
    try:
        return build_snapshot(args)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Profile stats update failed: {error}") from None


def configure_scan_paths(settings, home, roaming, codex_home=None):
    codex_roots = [home / ".codex", home / ".codex-packy"]
    if codex_home:
        codex_roots.append(Path(codex_home))
    candidates = {
        "codex": [root / folder for root in codex_roots
                  for folder in ("sessions", "archived_sessions")],
        "dsh": [roaming / "dsh-desktop/harness/sessions",
                roaming / "@deepseek-ai/dsh-desktop/harness/sessions"],
    }
    extra = settings.setdefault("scanner", {}).setdefault("extraScanPaths", {})
    for client, paths in candidates.items():
        roots = extra.setdefault(client, [])
        for path in paths:
            if path.is_dir() and str(path) not in roots:
                roots.append(str(path))


def build_snapshot(args):
    retain_history = getattr(args, "retain_codex_history", False)
    if retain_history and (not args.codex_only or args.allow_decrease):
        raise ValueError("--retain-codex-history requires --codex-only and cannot use --allow-decrease")
    config = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "SakuraLoveForever/usage-config"
    environment = dict(os.environ, TOKSCALE_CONFIG_DIR=str(config), TZ="Asia/Shanghai", NO_COLOR="1")
    npx = shutil.which("npx.cmd" if os.name == "nt" else "npx")
    tools = {}
    previous = args.root / "data/ai-usage.json"
    previous_data = json.loads(previous.read_text(encoding="utf-8")) if previous.exists() else {}

    def run(arguments):
        command = [npx, "--yes", f"tokscale@{VERSION}", *arguments]
        if args.home and arguments[0] != "config":
            command.extend(["--home", str(args.home)])
        result = subprocess.run(command, env=environment, capture_output=True, timeout=300,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        diagnostics = result.stderr.decode("utf-8", errors="replace").strip()
        if result.returncode:
            raise ValueError(f"Tokscale {arguments[0]} failed ({result.returncode}): {diagnostics[-4000:]}")
        if diagnostics:
            print(diagnostics, file=sys.stderr)

    if not args.import_dir:
        if not npx:
            raise ValueError("Node.js/npm is required to run the pinned Tokscale CLI")
        run(["config", "set", "timezone", "Asia/Shanghai"])
        roaming = args.home / "AppData/Roaming" if args.home else Path(os.environ.get("APPDATA", str(Path.home() / "AppData/Roaming")))
        settings_path = config / "settings.json"
        settings = json.loads(settings_path.read_text(encoding="utf-8"))
        configure_scan_paths(settings, args.home or Path.home(), roaming,
                             os.environ.get("CODEX_HOME") if not args.home else None)
        atomic_write(settings_path, json.dumps(settings, indent=2) + "\n")

    with tempfile.TemporaryDirectory(prefix="sakura-usage-") as temporary:
        # Codex comes from Tokscale; DSH is parsed locally because Tokscale drops
        # frames of long sessions and every provider it cannot price.
        if args.import_dir:
            codex_path = args.import_dir / "codex.json"
        else:
            codex_path = Path(temporary) / "codex.json"
            run(["graph", "--client", "codex", "--output", str(codex_path), "--no-spinner"])
            # The DSH session clock is the one thing still taken from Tokscale: it derives
            # it from message timing, which the local token scan does not reconstruct.
            if not args.codex_only:
                run(["graph", "--client", "dsh", "--output", str(Path(temporary) / "dsh.json"), "--no-spinner"])
        tools = {"codex": normalize(json.loads(codex_path.read_text(encoding="utf-8-sig")), "codex")}
        partial_history = False
        if retain_history and not tools["codex"]["daily"]:
            raise ValueError("Codex history disappeared entirely; no verified update is available")
        if retain_history and previous_data:
            codex, partial_history = retain_codex_history(previous_data, tools["codex"])
            if codex is None:
                print("Codex scan unchanged; retained history snapshot was not rewritten.")
                return previous_data
            tools["codex"] = codex
        extra_tools = {}
        if not args.codex_only:
            dsh = collect_dsh(args, temporary)
            providers = dsh.get("providers", {})
            tools["dsh"] = {key: value for key, value in dsh.items() if key != "providers"}
            # The session clock still comes from Tokscale: it derives it from message timing,
            # which this local scan does not reconstruct.
            clock_path = args.import_dir / "dsh.json" if args.import_dir else Path(temporary) / "dsh.json"
            clock = json.loads(clock_path.read_text(encoding="utf-8-sig"))
            tools["dsh"]["active_ms"] = number(clock["timeMetrics"]["totalActiveTimeMs"])
            # Bailian is billed by Alibaba Cloud, so only its own total is published apart.
            extra_tools = ({ALIYUN[0]: {**tools["dsh"], "total": providers[ALIYUN[0]]}}
                           if providers.get(ALIYUN[0]) else {})
        data = {"schema_version": 1, "timezone": "Asia/Shanghai",
                "updated_at": datetime.now(SHANGHAI).isoformat(timespec="seconds"),
                "tools": tools, "extra_tools": extra_tools}
        if args.codex_only:
            data["tools"] = {**previous_data.get("tools", {}), **tools}
            data["extra_tools"] = previous_data.get("extra_tools", {})
        data["source"] = f"tokscale@{VERSION}" + (" + DSH logs" if "dsh" in data["tools"] else "")
        if previous_data and not args.allow_decrease:
            check_history(previous_data, data)
        if partial_history:
            print("Codex logs are incomplete; retained published days and session counts. "
                  "Wrapped image was not replaced.", file=sys.stderr)
        if not args.import_dir and not partial_history:
            image = Path(temporary) / "ai-usage.png"
            run(["wrapped", "--client", "codex", "--clients", "--year",
                 str(datetime.now(SHANGHAI).year), "--output", str(image), "--no-spinner"])
            if image.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
                raise ValueError("Tokscale did not produce a valid PNG")
            destination = args.root / "assets/ai-usage.png"
            destination.parent.mkdir(parents=True, exist_ok=True)
            staged = destination.with_suffix(".png.tmp")
            shutil.copyfile(image, staged)
            staged.replace(destination)
        render_snapshot(args.root, data, clients=("codex",) if args.codex_only else None)
        atomic_write(previous, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    for client, tool in tools.items():
        days = tool["daily"]
        coverage = f"{days[0]['date']} to {days[-1]['date']}" if days else "no usage recorded"
        print(f'{TOOLS[client][0]}: {sum(row["tokens"] for row in days):,} tokens; '
              f'{duration(tool["active_ms"])} active session time; {coverage}')
    for provider, tool in extra_tools.items():
        days = tool["daily"]
        coverage = f"{days[0]['date']} to {days[-1]['date']}" if days else "no usage recorded"
        print(f'{ALIYUN[1]}: {tool["total"]:,} tokens; {coverage}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    commands = parser.add_subparsers(dest="command", required=True)
    local = commands.add_parser("collect", help="Tokscale native scan + Wrapped, and Shields endpoint data")
    local.add_argument("--home", type=Path, help="Alternate home directory containing .codex/.dsh")
    local.add_argument("--import-home", action="append", type=Path,
                       help="Extra user home whose DSH logs hold more usage")
    local.add_argument("--import-dir", type=Path, help="Offline codex.json/dsh.json exports; update aggregate views without Wrapped")
    local.add_argument("--allow-decrease", action="store_true", help="Accept a reviewed historical correction")
    local.add_argument("--codex-only", action="store_true", help="Update Codex from its logs and retain other tools' saved statistics")
    local.add_argument("--retain-codex-history", action="store_true",
                       help="Retain verified published Codex days after log rotation; requires --codex-only")
    commands.add_parser("render", help="Refresh badges and the Codex overview from the saved aggregate, offline")
    args = parser.parse_args()
    if args.command == "collect":
        collect(args)
    else:
        data = json.loads((args.root / "data/ai-usage.json").read_text(encoding="utf-8"))
        render_snapshot(args.root, data)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        print(f"Profile stats update failed: {error}", file=sys.stderr)
        sys.exit(1)
