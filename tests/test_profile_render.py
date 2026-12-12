"""Offline views retain exact dates, source boundaries and readable empty states."""
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from profile_render import account_activity, overview
from profile_stats import render_snapshot


NS = {'s': 'http://www.w3.org/2000/svg'}


def snapshot(daily=None, active=3_720_000, stamp='2026-12-12T11:09:13+08:00'):
    return {'timezone': 'Asia/Shanghai', 'updated_at': stamp,
            'tools': {'codex': {'daily': daily if daily is not None else [
                {'date': '2026-11-12', 'tokens': 1000},
                {'date': '2026-11-13', 'tokens': 7},
                {'date': '2026-12-12', 'tokens': 11}], 'active_ms': active},
                'dsh': {'private': 'not part of the Codex chart'}},
            'extra_tools': {'openai': 'not part of the Codex chart'}}


class ProfileRenderTests(unittest.TestCase):
    def titles(self, svg):
        root = ElementTree.fromstring(svg)
        return [r.find('s:title', NS).text for r in root.findall('.//s:rect', NS)
                if r.find('s:title', NS) is not None]

    def test_overview_uses_exact_cumulative_and_thirty_natural_days(self):
        svg = overview(snapshot())
        texts = ''.join(ElementTree.fromstring(svg).itertext())
        self.assertIn('1,018', texts)
        self.assertIn('1h 02m', texts)
        self.assertIn('本机', texts)
        self.assertNotIn('not part of the Codex chart', svg)
        titles = self.titles(svg)
        self.assertEqual(len(titles), 30)
        self.assertEqual(titles[0], '2026-11-13 · 7')
        self.assertEqual(titles[1], '2026-11-14 · 0')
        self.assertEqual(titles[-1], '2026-12-12 · 11')
        self.assertNotIn('2026-11-12 · 1,000', titles)
        self.assertEqual(svg, overview(json.loads(json.dumps(snapshot()))))

    def test_overview_anchors_to_snapshot_in_shanghai_not_machine_clock(self):
        svg = overview(snapshot([], 0, '2026-12-11T20:00:00+00:00'))
        self.assertIn('2026-12-12 04:00', svg)
        self.assertEqual(self.titles(svg)[-1], '2026-12-12 · 0')

    def test_empty_short_and_large_histories_have_finite_bounded_geometry(self):
        for rows in ([], [{'date': '2026-12-12', 'tokens': 0}],
                     [{'date': '2026-12-12', 'tokens': 10**30}]):
            with self.subTest(rows=rows):
                svg = overview(snapshot(rows, 0))
                root = ElementTree.fromstring(svg)
                self.assertEqual(len(self.titles(svg)), 30)
                self.assertNotIn('nan', svg.lower())
                self.assertNotIn('inf', svg.lower())
                for rect in root.findall('.//s:rect', NS)[1:]:
                    self.assertGreater(float(rect.attrib['height']), 0)
                    self.assertGreaterEqual(float(rect.attrib['y']), 86)
                    self.assertLessEqual(float(rect.attrib['x']) + float(rect.attrib['width']), 868)
                if rows and rows[0]['tokens']:
                    self.assertIn(f'{10**30:,}', ''.join(root.itertext()))

    def test_invalid_codex_snapshot_does_not_replace_card_or_badges(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            card = root / 'assets/codex-overview.svg'
            badge = root / 'data/badges/codex-tokens.json'
            card.parent.mkdir()
            badge.parent.mkdir(parents=True)
            card.write_bytes(b'previous chart')
            badge.write_bytes(b'previous badge')
            invalid = [snapshot([{'date': '2026-12-13', 'tokens': 1}]),
                       snapshot([{'date': '2026-12-12', 'tokens': -1}]),
                       snapshot([{'date': '2026-12-12', 'tokens': True}]),
                       snapshot([{'date': '2026-12-12', 'tokens': 1}] * 2),
                       snapshot(stamp='2026-12-12T11:09:13')]
            for data in invalid:
                with self.subTest(data=data), self.assertRaises(ValueError):
                    render_snapshot(root, data)
                self.assertEqual(card.read_bytes(), b'previous chart')
                self.assertEqual(badge.read_bytes(), b'previous badge')

    def test_account_views_preserve_buckets_week_sums_and_lifetime(self):
        views = account_activity({date(2026, 11, 8): 7, date(2026, 11, 9): 11,
                                  date(2026, 11, 11): 13}, 501, date(2026, 11, 12))
        self.assertIn('2026-11-08 · 7', self.titles(views['daily']))
        self.assertIn('2026-11-10 · 0', self.titles(views['daily']))
        self.assertIn('2026-11-02 · 7', self.titles(views['weekly']))
        self.assertIn('2026-11-09 · 24', self.titles(views['weekly']))
        self.assertIn('窗口内累计 31 · 账号累计 501', views['cumulative'])
        for svg in views.values():
            self.assertIn('#161B27', svg)
            root = ElementTree.fromstring(svg)
            for identity in root.attrib['aria-labelledby'].split():
                self.assertIsNotNone(root.find(f'.//*[@id="{identity}"]'))

    def test_month_labels_leave_at_least_three_columns_in_rolling_window(self):
        for as_of in (date(2026, 1, 31), date(2026, 2, 1), date(2026, 12, 12)):
            svg = account_activity({as_of: 0}, None, as_of)['daily']
            root = ElementTree.fromstring(svg)
            positions = [float(node.attrib['x']) for node in root.findall('.//s:text', NS)
                         if node.text and node.text.endswith('月')]
            self.assertTrue(all(right - left >= 60 for left, right in zip(positions, positions[1:])))
            self.assertNotIn('nan', svg.lower())
            self.assertNotIn('inf', svg.lower())


if __name__ == '__main__':
    unittest.main()
