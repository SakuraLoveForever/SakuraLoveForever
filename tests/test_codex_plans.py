"""Codex tier observations use only structured quota events and retain local history."""
import json
import sys
import tempfile
import unittest
from compression import zstd
from pathlib import Path
from xml.etree import ElementTree
from datetime import date, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import codex_plans


NS = {'s': 'http://www.w3.org/2000/svg'}


def event(day, plan, limit_id='codex'):
    return {'type': 'event_msg', 'timestamp': day + 'T12:00:00Z', 'payload': {
        'type': 'token_count', 'rate_limits': {'limit_id': limit_id, 'plan_type': plan},
        'private': 'private prompt and account@example.invalid'}}


class CodexPlanTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / 'codex'
        self.sessions = self.home / 'sessions'
        self.sessions.mkdir(parents=True)
        self.state = self.root / 'private-state.json'

    def test_compressed_archived_events_filter_client_and_private_content(self):
        archive = self.home / 'archived_sessions'
        archive.mkdir()
        content = b''.join((json.dumps(row) + '\n').encode() for row in [
            event('2026-11-07', 'prolite'), event('2026-11-08', 'pro', 'spark'),
            event('2026-11-09', 'free'), event('2026-11-10', 'plus', None),
            {'type': 'response_item', 'timestamp': '2026-11-11T00:00:00Z',
             'payload': event('2026-11-11', 'pro')},
        ])
        (archive / 'rollout-one.jsonl.zst').write_bytes(zstd.compress(content) + zstd.compress(
            (json.dumps(event('2026-11-15', 'pro')) + '\n').encode()))
        (self.sessions / 'rollout-copy.jsonl').write_text(
            json.dumps(event('2026-11-07', 'prolite')) + '\n', encoding='utf-8')
        rows = codex_plans.scan(self.home)
        self.assertEqual(rows, [('2026-11-07', 'prolite'), ('2026-11-15', 'pro')])
        codex_plans.refresh(self.root, self.home, self.state)
        state = self.state.read_text(encoding='utf-8')
        svg = (self.root / 'assets/codex-plan-timeline.svg').read_text(encoding='utf-8')
        self.assertNotIn('private prompt', state + svg)
        self.assertNotIn('account@example.invalid', state + svg)
        self.assertEqual(set(json.loads(state)), {'schema_version', 'observations'})
        ElementTree.fromstring(svg)

    def test_periods_keep_shared_day_gap_and_return_to_prior_plan(self):
        rows = [('2026-08-20', 'plus'), ('2026-11-04', 'plus'),
                ('2026-11-07', 'prolite'), ('2026-11-15', 'prolite'),
                ('2026-11-15', 'pro'), ('2026-11-24', 'pro'),
                ('2026-12-01', 'plus')]
        periods = codex_plans.periods(rows)
        self.assertEqual(periods, [
            ('2026-08-20', '2026-11-04', 'plus'),
            ('2026-11-07', '2026-11-15', 'prolite'),
            ('2026-11-15', '2026-11-24', 'pro'),
            ('2026-12-01', '2026-12-01', 'plus'),
        ])
        svg = codex_plans.render(periods)
        self.assertIn('2026-11-05 — 2026-11-06', svg)
        self.assertIn('2026-11-07 — 2026-11-15', svg)
        self.assertIn('Pro 100', svg)
        self.assertIn('Pro 200', svg)
        self.assertEqual(svg.count('stroke-dasharray="2 4"'), 2)
        self.assertIn('2026-12-30 — 2027-01-02', codex_plans.render([
            ('2026-12-30', '2026-12-31', 'plus'), ('2027-01-01', '2027-01-02', 'pro')]))
        ElementTree.fromstring(svg)

    def test_refresh_retains_observations_after_source_rotation_and_is_deterministic(self):
        source = self.sessions / 'rollout-one.jsonl'
        source.write_text(json.dumps(event('2026-08-20', 'plus')) + '\n', encoding='utf-8')
        codex_plans.refresh(self.root, self.home, self.state)
        source.write_text(json.dumps(event('2026-11-24', 'pro')) + '\n', encoding='utf-8')
        codex_plans.refresh(self.root, self.home, self.state)
        svg = (self.root / 'assets/codex-plan-timeline.svg').read_bytes()
        self.assertIn(b'2026-08-20', svg)
        self.assertIn(b'2026-11-24', svg)
        codex_plans.refresh(self.root, self.home, self.state)
        self.assertEqual((self.root / 'assets/codex-plan-timeline.svg').read_bytes(), svg)

    def test_one_day_has_one_date_label_and_all_observed_tiers_are_visible(self):
        rows = [('2026-11-24', '2026-11-24', plan) for plan in ('plus', 'prolite', 'pro')]
        root = ElementTree.fromstring(codex_plans.render(rows))
        self.assertEqual(list(root.itertext()).count('11/24'), 1)
        rectangles = root.findall('.//{http://www.w3.org/2000/svg}rect')
        segments = [rect for rect in rectangles if rect.find('s:title', NS) is not None]
        self.assertEqual(len(segments), 3)
        self.assertTrue(all(float(rect.get('width')) > 0 for rect in segments))

    def test_midnight_timeline_has_shared_accessible_card_and_exact_tier_day_counts(self):
        svg = codex_plans.render([
            ('2026-11-01', '2026-11-03', 'plus'),
            ('2026-11-03', '2026-11-06', 'prolite'),
            ('2026-11-09', '2026-11-10', 'pro'),
        ])
        root = ElementTree.fromstring(svg)
        self.assertEqual(root.get('viewBox'), '0 0 900 188')
        self.assertEqual(root.find('s:g', NS).get('font-family'),
                         'Segoe UI, Microsoft YaHei, PingFang SC, sans-serif')
        for identity in root.get('aria-labelledby').split():
            self.assertIsNotNone(root.find(f'.//*[@id="{identity}"]'))
        self.assertIn('SUBSCRIPTION TIMELINE', svg)
        self.assertIn('2026-11-01 — 2026-11-10 · 10 天 · 北京时间', svg)
        for text in ('Plus · 3 天', 'Pro 100 · 4 天', 'Pro 200 · 2 天', '缺记录 · 2 天'):
            self.assertIn(text, svg)
        self.assertIn('同日切换分别计入当天', svg)
        self.assertIn('stroke-width="1.2"', svg)
        self.assertIn('stroke-opacity=".22"', svg)
        self.assertIn('fill="#0B0F18"', svg)
        segments = [rect for rect in root.findall('.//s:rect', NS) if rect.find('s:title', NS) is not None]
        self.assertEqual([node.get('fill') for node in segments],
                         ['url(#plan-plus)', 'url(#plan-prolite)', 'url(#plan-pro)'])
        self.assertEqual(len(root.findall('.//s:circle[@fill="#0B0F18"]', NS)), 2)
        self.assertEqual(len(root.findall('.//s:linearGradient', NS)), 4)
        for node in root.iter():
            self.assertNotIn(node.tag.rsplit('}', 1)[-1],
                             ('script', 'foreignObject', 'style', 'animate', 'animateTransform',
                              'animateMotion', 'animateColor', 'set'))
            self.assertFalse(any(key.lower().startswith('on') or key.endswith('href')
                                 for key in node.attrib))
            self.assertNotIn('style', node.attrib)

    def test_short_shared_day_segments_keep_visible_centres_and_hover_targets(self):
        rows = [('2026-08-20', '2026-12-10', 'plus'),
                ('2026-12-10', '2026-12-10', 'pro'),
                ('2026-12-10', '2026-12-27', 'prolite')]
        root = ElementTree.fromstring(codex_plans.render(rows))
        nodes = root.findall('.//s:circle[@fill="#0B0F18"]', NS)
        self.assertEqual(len(nodes), 2)
        distance = abs(float(nodes[1].get('cx')) - float(nodes[0].get('cx')))
        self.assertTrue(all(node.get('pointer-events') == 'none' for node in nodes))
        self.assertTrue(all(float(node.get('r')) < distance / 3 for node in nodes))
        segments = [rect for rect in root.findall('.//s:rect', NS) if rect.find('s:title', NS) is not None]
        self.assertEqual(segments[1].find('s:title', NS).text, 'Pro 200 · 2026-12-10 — 2026-12-10')
        self.assertGreater(float(segments[1].get('width')), 0)

    def test_dense_transition_dates_use_nonoverlapping_lanes_and_keep_endpoints(self):
        start = date(2026, 11, 1)
        rows = [(str(start + timedelta(days=offset)), str(start + timedelta(days=offset)),
                 list(codex_plans.PLANS)[offset % 3]) for offset in range(40)]
        root = ElementTree.fromstring(codex_plans.render(rows))
        labels = [node for node in root.findall('.//s:text', NS)
                  if node.text and len(node.text) == 5 and node.text[2] == '/']
        self.assertIn('11/01', [node.text for node in labels])
        self.assertIn('12/10', [node.text for node in labels])
        for lane in (77, 129):
            bounds = []
            for node in labels:
                if float(node.get('y')) != lane:
                    continue
                width = 5 * float(node.get('font-size')) * .67
                at = float(node.get('x'))
                anchor = node.get('text-anchor')
                left = at if anchor == 'start' else at - width if anchor == 'end' else at - width / 2
                bounds.append((left, left + width))
            bounds.sort()
            self.assertTrue(all(left >= 28 - .01 and right <= 872 + .01 for left, right in bounds))
            self.assertTrue(all(right + 9.98 <= following for (_, right), (following, _) in
                                zip(bounds, bounds[1:])))

    def test_corrupt_compressed_input_preserves_previous_output_and_state(self):
        source = self.sessions / 'rollout-one.jsonl'
        source.write_text(json.dumps(event('2026-11-24', 'pro')) + '\n', encoding='utf-8')
        codex_plans.refresh(self.root, self.home, self.state)
        svg = self.root / 'assets/codex-plan-timeline.svg'
        before = (self.state.read_bytes(), svg.read_bytes())
        (self.sessions / 'rollout-corrupt.jsonl.zst').write_bytes(b'corrupt')
        with self.assertRaises(zstd.ZstdError):
            codex_plans.refresh(self.root, self.home, self.state)
        self.assertEqual((self.state.read_bytes(), svg.read_bytes()), before)
