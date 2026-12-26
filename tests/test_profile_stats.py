#!/usr/bin/env python3
"""End-to-end checks with small, hand-counted Tokscale and DSH exports (no private logs)."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "profile_stats.py"
sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("profile_stats", SCRIPT)
PROFILE_STATS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROFILE_STATS)


def export(client, tokens=325):
    return {
        "meta": {"version": "4.20.0"},
        "summary": {"totalTokens": tokens},
        "contributions": [{
            "date": "2026-10-01", "totals": {"tokens": tokens},
            "tokenBreakdown": {"input": 100, "output": 20, "cacheRead": 200,
                               "cacheWrite": 0, "reasoning": 5},
            "clients": [{"client": client, "modelId": "private-model-name"}],
            "activeTimeMs": 120000,
        }],
        "timeMetrics": {"totalActiveTimeMs": 120000, "sessionCount": 2,
                        "maxConcurrentSessions": 2},
        "secretConversation": "must never be published",
    }


def dsh_export(days, providers, secret=None):
    """Local DSH scan output: one row per day, one entry per billing provider."""
    rows = [{"date": day, "tokens": tokens, "input": 100, "output": 20,
             "cache_read": 200, "cache_write": 0, "reasoning": 0}
            for day, tokens in days]
    graph = {"schema_version": 1, "timezone": "Asia/Shanghai", "source": "DSH session logs",
             "providers": providers, "daily": rows}
    if secret:
        graph["secretConversation"] = secret
    return graph


def codex_graph(rows, sessions=8, concurrent=3):
    graph = export("codex")
    graph["contributions"] = [{
        "date": day, "totals": {"tokens": tokens},
        "tokenBreakdown": {"input": tokens, "output": 0, "cacheRead": 0,
                           "cacheWrite": 0, "reasoning": 0},
        "clients": [{"client": "codex"}], "activeTimeMs": active,
    } for day, tokens, active in rows]
    graph["summary"]["totalTokens"] = sum(tokens for _, tokens, _ in rows)
    graph["timeMetrics"] = {"totalActiveTimeMs": sum(active for _, _, active in rows),
                            "sessionCount": sessions, "maxConcurrentSessions": concurrent}
    return graph


class ProfileStatsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.imports = self.root / "imports"
        self.imports.mkdir()
        (self.imports / "codex.json").write_text(json.dumps(export("codex")))
        (self.imports / "dsh.json").write_text(json.dumps(export("dsh")))
        self.write_dsh()

    def test_scan_paths_include_packy_history_without_replacing_existing_roots(self):
        home = self.root / "home"
        roaming = home / "AppData/Roaming"
        paths = [home / name / folder for name in (".codex", ".codex-packy")
                 for folder in ("sessions", "archived_sessions")]
        custom = self.root / "custom-codex"
        paths.append(custom / "sessions")
        desktop = roaming / "dsh-desktop/harness/sessions"
        for path in [*paths, desktop]:
            path.mkdir(parents=True)
        settings = {"scanner": {"extraScanPaths": {"codex": ["existing-history"],
                                                   "dsh": ["existing-dsh"]}}}

        PROFILE_STATS.configure_scan_paths(settings, home, roaming, custom)
        PROFILE_STATS.configure_scan_paths(settings, home, roaming, custom)

        extra = settings["scanner"]["extraScanPaths"]
        self.assertEqual(extra["codex"], ["existing-history", *map(str, paths)])
        self.assertEqual(extra["dsh"], ["existing-dsh", str(desktop)])

    def test_missing_packy_directories_are_not_added_to_scan_paths(self):
        settings = {}
        PROFILE_STATS.configure_scan_paths(settings, self.root, self.root / "roaming")
        self.assertEqual(settings["scanner"]["extraScanPaths"], {"codex": [], "dsh": []})

    def write_dsh(self, days=(("2026-10-01", 320),), bailian=5):
        providers = {"deepseek-official": {"tokens": sum(t for _, t in days) - bailian},
                     "aliyun-bailian": {"tokens": bailian}}
        (self.imports / "dsh-usage.json").write_text(
            json.dumps(dsh_export(days, providers, secret="private conversation body")))

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root),
                               *args], capture_output=True, text=True, encoding="utf-8")

    def collect(self):
        return self.run_cli("collect", "--import-dir", str(self.imports))

    def write_codex_graph(self, rows, sessions=8, concurrent=3):
        graph = codex_graph(rows, sessions, concurrent)
        (self.imports / "codex.json").write_text(json.dumps(graph))
        return graph

    def seed_retained_history(self):
        self.write_codex_graph([("2026-09-30", 700, 70000), ("2026-10-01", 900, 90000),
                                ("2026-10-02", 400, 40000)], sessions=20, concurrent=5)
        self.assertEqual(self.collect().returncode, 0)
        path = self.root / "data/ai-usage.json"
        snapshot = json.loads(path.read_text())
        snapshot["updated_at"] = "2026-10-02T13:00:00+08:00"
        path.write_text(json.dumps(snapshot), encoding="utf-8")
        return snapshot

    def collect_retaining(self):
        return self.run_cli("collect", "--codex-only", "--retain-codex-history",
                            "--import-dir", str(self.imports))

    def test_collect_publishes_aggregates_only(self):
        result = self.collect()
        self.assertEqual(result.returncode, 0, result.stderr)
        text = (self.root / "data/ai-usage.json").read_text(encoding="utf-8")
        data = json.loads(text)
        day = data["tools"]["codex"]["daily"][0]
        self.assertEqual(day["tokens"], 325)
        self.assertEqual(day["input"], 100)
        self.assertEqual(day["cache_read"], 200)
        self.assertNotIn("private-model-name", text)
        self.assertNotIn("must never be published", text)
        self.assertNotIn("private conversation body", text)
        self.assertTrue((self.root / "data/badges/codex-tokens.json").exists())
        badge = json.loads((self.root / "data/badges/codex-tokens.json").read_text())
        self.assertEqual(badge["message"], "325")
        self.assertEqual(badge["label"], "Codex Tokens")
        self.assertFalse((self.root / "assets/ai-usage.svg").exists())
        overview = (self.root / "assets/codex-overview.svg").read_text(encoding="utf-8")
        self.assertIn('325', overview)
        self.assertIn('0h 02m', overview)
        self.assertNotIn('private-model-name', overview)

    def test_dsh_totals_come_from_the_local_scan_and_bailian_is_separate(self):
        result = self.collect()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.root / "data/ai-usage.json").read_text(encoding="utf-8"))
        self.assertEqual(data["tools"]["dsh"]["daily"][0]["tokens"], 320)
        self.assertEqual(data["extra_tools"]["aliyun-bailian"]["daily"][0]["tokens"], 320)
        aliyun = json.loads((self.root / "data/badges/aliyun-tokens.json").read_text())
        self.assertEqual(aliyun["message"], "5")
        self.assertEqual(data["extra_tools"]["aliyun-bailian"]["total"], 5)

    def test_badges_are_one_total_and_clock_per_tool_with_snapshot_time(self):
        result = self.collect()
        self.assertEqual(result.returncode, 0, result.stderr)
        badges = self.root / "data/badges"
        self.assertEqual(sorted(p.name for p in badges.iterdir()),
                         ["aliyun-tokens.json", "codex-time.json", "codex-tokens.json",
                          "dsh-time.json", "dsh-tokens.json", "updated.json"])
        self.assertEqual(json.loads((badges / "codex-time.json").read_text())["message"], "0h 02m")
        snapshot = json.loads((self.root / "data/ai-usage.json").read_text())
        self.assertEqual(json.loads((badges / "updated.json").read_text())["message"],
                         snapshot["updated_at"])

    def test_bad_export_preserves_previous_snapshot_and_card(self):
        self.assertEqual(self.collect().returncode, 0)
        self.assertTrue((self.root / "data/badges/codex-tokens.json").exists())
        before = [(self.root / p).read_bytes() for p in
                  ("data/ai-usage.json", "data/badges/codex-tokens.json", "assets/codex-overview.svg")]
        graph = json.loads((self.imports / "dsh-usage.json").read_text())
        graph["providers"]["aliyun-bailian"]["tokens"] = 6
        (self.imports / "dsh-usage.json").write_text(json.dumps(graph))
        result = self.collect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("provider total", result.stderr.lower())
        after = [(self.root / p).read_bytes() for p in
                 ("data/ai-usage.json", "data/badges/codex-tokens.json", "assets/codex-overview.svg")]
        self.assertEqual(after, before)

    def test_codex_only_advances_without_reading_dsh_exports(self):
        self.assertEqual(self.collect().returncode, 0)
        snapshot = self.root / "data/ai-usage.json"
        previous = json.loads(snapshot.read_text())
        badges = self.root / "data/badges"
        preserved = {name: (badges / name).read_bytes() for name in
                     ("dsh-time.json", "dsh-tokens.json", "aliyun-tokens.json")}
        (self.imports / "dsh.json").unlink()
        (self.imports / "dsh-usage.json").write_text("invalid export")
        graph = export("codex", tokens=425)
        graph["contributions"][0]["tokenBreakdown"]["input"] = 200
        graph["contributions"][0]["activeTimeMs"] = 240000
        graph["timeMetrics"]["totalActiveTimeMs"] = 240000
        (self.imports / "codex.json").write_text(json.dumps(graph))

        result = self.run_cli("collect", "--codex-only", "--import-dir", str(self.imports))

        self.assertEqual(result.returncode, 0, result.stderr)
        current = json.loads(snapshot.read_text())
        self.assertEqual(current["tools"]["dsh"], previous["tools"]["dsh"])
        self.assertEqual(current["extra_tools"], previous["extra_tools"])
        self.assertEqual(current["tools"]["codex"]["active_ms"], 240000)
        self.assertEqual(json.loads((badges / "codex-tokens.json").read_text())["message"], "425")
        self.assertEqual(json.loads((badges / "codex-time.json").read_text())["message"], "0h 04m")
        self.assertIn('425', (self.root / "assets/codex-overview.svg").read_text(encoding="utf-8"))
        self.assertEqual(preserved, {name: (badges / name).read_bytes() for name in preserved})

    def test_codex_only_first_snapshot_can_render_and_collect_again(self):
        (self.imports / "dsh.json").unlink()
        (self.imports / "dsh-usage.json").unlink()
        for command in (("collect", "--codex-only", "--import-dir", str(self.imports)),
                        ("render",),
                        ("collect", "--codex-only", "--import-dir", str(self.imports))):
            result = self.run_cli(*command)
            self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.root / "data/ai-usage.json").read_text())
        self.assertEqual(set(data["tools"]), {"codex"})
        self.assertEqual(sorted(path.name for path in (self.root / "data/badges").iterdir()),
                         ["codex-time.json", "codex-tokens.json", "updated.json"])

    def test_codex_only_rejects_reduced_codex_time(self):
        self.assertEqual(self.collect().returncode, 0)
        snapshot = self.root / "data/ai-usage.json"
        before = snapshot.read_bytes()
        graph = export("codex")
        graph["contributions"][0]["activeTimeMs"] = 0
        graph["timeMetrics"]["totalActiveTimeMs"] = 0
        (self.imports / "codex.json").write_text(json.dumps(graph))

        result = self.run_cli("collect", "--codex-only", "--import-dir", str(self.imports))

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("History decreased for codex", result.stderr)
        self.assertEqual(snapshot.read_bytes(), before)

    def test_disappearing_history_cannot_silently_reduce_totals(self):
        self.assertEqual(self.collect().returncode, 0)
        before = (self.root / "data/ai-usage.json").read_bytes()
        graph = export("codex")
        graph["contributions"] = []
        graph["summary"]["totalTokens"] = 0
        graph["timeMetrics"]["totalActiveTimeMs"] = 0
        (self.imports / "codex.json").write_text(json.dumps(graph))
        result = self.collect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("history", result.stderr.lower())
        self.assertEqual((self.root / "data/ai-usage.json").read_bytes(), before)

    def test_time_history_cannot_decrease_when_tokens_are_unchanged(self):
        self.assertEqual(self.collect().returncode, 0)
        before = (self.root / "data/ai-usage.json").read_bytes()
        graph = export("codex")
        graph["contributions"][0]["activeTimeMs"] = 0
        graph["timeMetrics"]["totalActiveTimeMs"] = 0
        (self.imports / "codex.json").write_text(json.dumps(graph))
        result = self.collect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("history", result.stderr.lower())
        self.assertEqual((self.root / "data/ai-usage.json").read_bytes(), before)

    def test_retention_keeps_whole_old_days_and_accepts_only_recent_complete_growth(self):
        before = self.seed_retained_history()
        badges = self.root / "data/badges"
        other_badges = {name: (badges / name).read_bytes() for name in
                        ("dsh-time.json", "dsh-tokens.json", "aliyun-tokens.json")}
        self.write_codex_graph([("2026-09-29", 12, 1200), ("2026-10-01", 80, 8000),
                                ("2026-10-02", 650, 65000), ("2026-10-03", 50, 5000)],
                               sessions=6, concurrent=2)
        result = self.collect_retaining()
        self.assertEqual(result.returncode, 0, result.stderr)
        after = json.loads((self.root / "data/ai-usage.json").read_text())
        codex = after["tools"]["codex"]
        self.assertEqual(codex["daily"][:2], before["tools"]["codex"]["daily"][:2])
        self.assertEqual([(row["date"], row["tokens"]) for row in codex["daily"]],
                         [("2026-09-30", 700), ("2026-10-01", 900),
                          ("2026-10-02", 650), ("2026-10-03", 50)])
        self.assertEqual(codex["active_ms"], 230000)
        self.assertEqual(codex["sessions"], 20)
        self.assertEqual(codex["max_concurrent_sessions"], 5)
        self.assertEqual(codex["history_retention"], {
            "policy": "retain-published-days", "retained_dates": ["2026-09-30", "2026-10-01"],
            "latest_complete_snapshot_at": before["updated_at"]})
        self.assertEqual(after["tools"]["dsh"], before["tools"]["dsh"])
        self.assertEqual(after["extra_tools"], before["extra_tools"])
        self.assertEqual(other_badges, {name: (badges / name).read_bytes() for name in other_badges})
        self.assertEqual(json.loads((badges / "codex-tokens.json").read_text())["message"], "2,300")
        self.assertIn("retained published days", result.stderr)

    def test_partial_scan_without_proven_new_usage_preserves_every_artifact(self):
        self.seed_retained_history()
        rows = [("2026-10-01", 80, 8000), ("2026-10-02", 40, 4000)]
        self.write_codex_graph(rows, sessions=2, concurrent=1)
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*")
                  if p.is_file() and not p.is_relative_to(self.imports)}
        result = self.collect_retaining()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("no verified new usage", result.stderr)
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in before})

    def test_repeated_partial_scan_is_noop_but_newest_day_rollback_still_fails(self):
        self.seed_retained_history()
        self.write_codex_graph([("2026-10-01", 80, 8000), ("2026-10-02", 650, 65000)],
                               sessions=2, concurrent=1)
        self.assertEqual(self.collect_retaining().returncode, 0)
        # A later invocation can keep old missing dates while the most recent day is unchanged.
        before = {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*")
                  if p.is_file() and not p.is_relative_to(self.imports)}
        result = self.collect_retaining()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("snapshot was not rewritten", result.stdout)
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in before})
        self.write_codex_graph([("2026-10-01", 80, 8000), ("2026-10-02", 600, 60000)],
                               sessions=2, concurrent=1)
        result = self.collect_retaining()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in before})

    def test_conflicting_recent_breakdown_is_rejected_even_if_total_increases(self):
        before = self.seed_retained_history()
        self.write_codex_graph([("2026-10-01", 80, 8000), ("2026-10-02", 650, 30000)],
                               sessions=2, concurrent=1)
        result = self.collect_retaining()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Conflicting Codex daily totals", result.stderr)
        self.assertEqual(json.loads((self.root / "data/ai-usage.json").read_text()), before)
        graph = self.write_codex_graph([("2026-10-01", 80, 8000), ("2026-10-02", 650, 65000)],
                                      sessions=2, concurrent=1)
        graph["contributions"][-1]["tokenBreakdown"].update(input=350, output=300)
        (self.imports / "codex.json").write_text(json.dumps(graph))
        result = self.collect_retaining()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads((self.root / "data/ai-usage.json").read_text()), before)

    def test_recovered_full_history_replaces_retention_and_refreshes_session_totals(self):
        self.seed_retained_history()
        self.write_codex_graph([("2026-10-01", 80, 8000), ("2026-10-02", 650, 65000)],
                               sessions=2, concurrent=1)
        self.assertEqual(self.collect_retaining().returncode, 0)
        self.write_codex_graph([("2026-09-30", 700, 70000), ("2026-10-01", 900, 90000),
                                ("2026-10-02", 650, 65000), ("2026-10-03", 100, 10000)],
                               sessions=22, concurrent=6)
        result = self.collect_retaining()
        self.assertEqual(result.returncode, 0, result.stderr)
        codex = json.loads((self.root / "data/ai-usage.json").read_text())["tools"]["codex"]
        self.assertNotIn("history_retention", codex)
        self.assertEqual((codex["sessions"], codex["max_concurrent_sessions"], codex["active_ms"]),
                         (22, 6, 235000))

    def test_successive_partial_snapshots_keep_the_original_session_metric_timestamp(self):
        previous = self.seed_retained_history()
        scan = PROFILE_STATS.normalize(codex_graph([("2026-10-01", 80, 8000),
                                                    ("2026-10-02", 650, 65000)], 2, 1), "codex")
        first, partial = PROFILE_STATS.retain_codex_history(previous, scan)
        self.assertTrue(partial)
        latest = {**previous, "updated_at": "2026-10-02T14:00:00+08:00",
                  "tools": {**previous["tools"], "codex": first}}
        scan = PROFILE_STATS.normalize(codex_graph([("2026-10-01", 80, 8000),
                                                    ("2026-10-02", 750, 75000)], 3, 2), "codex")
        second, partial = PROFILE_STATS.retain_codex_history(latest, scan)
        self.assertTrue(partial)
        self.assertEqual(second["active_ms"], 235000)
        self.assertEqual(second["daily"][-1]["tokens"], 750)
        self.assertEqual(second["sessions"], 20)
        self.assertEqual(second["history_retention"]["latest_complete_snapshot_at"], previous["updated_at"])
        latest.update(updated_at="2026-10-03T01:00:00+08:00", tools={**latest["tools"], "codex": second})
        scan = PROFILE_STATS.normalize(codex_graph([("2026-10-02", 750, 75000),
                                                    ("2026-10-03", 50, 5000)], 4, 2), "codex")
        third, partial = PROFILE_STATS.retain_codex_history(latest, scan)
        self.assertTrue(partial)
        self.assertEqual(third["active_ms"], 240000)
        self.assertEqual([row["tokens"] for row in third["daily"]], [700, 900, 750, 50])

    def test_retention_rejects_unverified_history_empty_scan_and_incompatible_flags(self):
        before = self.seed_retained_history()
        path = self.root / "data/ai-usage.json"
        self.write_codex_graph([("2026-10-02", 650, 65000)], sessions=2, concurrent=1)
        for field, value in (("source", "other parser"), ("schema_version", 2),
                             ("timezone", "UTC"), ("updated_at", "2026-10-02T13:00:00")):
            with self.subTest(field=field):
                changed = {**before, field: value}
                path.write_text(json.dumps(changed))
                result = self.collect_retaining()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads(path.read_text()), changed)
        path.write_text(json.dumps(before))
        self.write_codex_graph([], sessions=0, concurrent=0)
        self.assertNotEqual(self.collect_retaining().returncode, 0)
        for flags in (("--retain-codex-history",),
                      ("--codex-only", "--retain-codex-history", "--allow-decrease")):
            result = self.run_cli("collect", *flags, "--import-dir", str(self.imports))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("requires --codex-only", result.stderr)
        self.assertEqual(json.loads(path.read_text()), before)

    def test_retained_scan_does_not_generate_or_replace_the_full_wrapped_image(self):
        self.seed_retained_history()
        image = self.root / "assets/ai-usage.png"
        image.write_bytes(b"last complete Wrapped image")
        config = self.root / "appdata/SakuraLoveForever/usage-config"
        config.mkdir(parents=True)
        (config / "settings.json").write_text("{}")
        graph = codex_graph([("2026-10-01", 80, 8000), ("2026-10-02", 650, 65000)],
                            sessions=2, concurrent=1)
        calls = []

        def fake_run(command, **kwargs):
            action = command[3]
            calls.append(action)
            if action == "graph":
                Path(command[command.index("--output") + 1]).write_text(json.dumps(graph))
            return SimpleNamespace(returncode=0, stderr=b"")

        args = SimpleNamespace(root=self.root, import_dir=None, home=self.root / "home", import_home=None,
                               codex_only=True, allow_decrease=False, retain_codex_history=True)
        environment = {**PROFILE_STATS.os.environ, "LOCALAPPDATA": str(self.root / "appdata")}
        with patch.object(PROFILE_STATS.os, "environ", environment), patch("builtins.print"):
            with patch.object(PROFILE_STATS.shutil, "which", return_value="npx.cmd"):
                with patch.object(PROFILE_STATS.subprocess, "run", side_effect=fake_run):
                    PROFILE_STATS.build_snapshot(args)
        self.assertEqual(calls, ["config", "graph"])
        self.assertEqual(image.read_bytes(), b"last complete Wrapped image")

    def test_retention_first_snapshot_needs_a_nonempty_scan_and_can_start_normally(self):
        self.write_codex_graph([], sessions=0, concurrent=0)
        result = self.collect_retaining()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "data/ai-usage.json").exists())
        self.write_codex_graph([("2026-10-01", 120, 12000)])
        result = self.collect_retaining()
        self.assertEqual(result.returncode, 0, result.stderr)
        codex = json.loads((self.root / "data/ai-usage.json").read_text())["tools"]["codex"]
        self.assertNotIn("history_retention", codex)
        self.assertEqual(codex["sessions"], 8)
        self.assertEqual(codex["daily"][0]["tokens"], 120)

    def test_invalid_saved_rows_or_retention_metadata_cannot_seed_a_new_snapshot(self):
        original = self.seed_retained_history()
        path = self.root / "data/ai-usage.json"
        self.write_codex_graph([("2026-10-02", 650, 65000)], sessions=2, concurrent=1)
        invalid = []
        for action in (lambda c: c["daily"][0].update(input=701),
                       lambda c: c["daily"].append(c["daily"][0]),
                       lambda c: c.update(active_ms=0),
                       lambda c: c.update(sessions=True),
                       lambda c: c.update(history_retention=["invalid"]),
                       lambda c: c.update(history_retention={"policy": "unknown"}),
                       lambda c: c.update(history_retention={"policy": "retain-published-days",
                                                            "latest_complete_snapshot_at": "2026-10-03T00:00:00+08:00"})):
            changed = json.loads(json.dumps(original))
            action(changed["tools"]["codex"])
            invalid.append(changed)
        for data in invalid:
            with self.subTest(codex=data["tools"]["codex"]):
                path.write_text(json.dumps(data))
                result = self.collect_retaining()
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("Traceback", result.stderr)
                self.assertEqual(json.loads(path.read_text()), data)


if __name__ == "__main__":
    unittest.main()
