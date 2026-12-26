"""Offline views retain exact dates, source boundaries and readable empty states."""
import json
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from profile_render import CELL, FONT, LEVELS, STEP, account_activity, overview
from profile_stats import render_snapshot


NS = {'s': 'http://www.w3.org/2000/svg'}
EXPECTED_FONT = 'Segoe UI, Microsoft YaHei, PingFang SC, sans-serif'
EXPECTED_LEVELS = ('#1C2334', '#463868', '#7454A6', '#B687E8', '#F5B7D0')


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
                for rect in root.findall('.//s:rect', NS):
                    if rect.find('s:title', NS) is None:
                        continue
                    self.assertGreater(float(rect.attrib['height']), 0)
                    self.assertGreaterEqual(float(rect.attrib['y']), 136)
                    self.assertLessEqual(float(rect.attrib['x']) + float(rect.attrib['width']), 872)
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
            self.assertIn('#141A27', svg)
            self.assertIn('#0E131E', svg)
            root = ElementTree.fromstring(svg)
            for identity in root.attrib['aria-labelledby'].split():
                self.assertIsNotNone(root.find(f'.//*[@id="{identity}"]'))

    def test_month_labels_leave_at_least_three_columns_in_rolling_window(self):
        for as_of in (date(2026, 1, 31), date(2026, 2, 1), date(2026, 12, 12)):
            svg = account_activity({as_of: 0}, None, as_of)['daily']
            root = ElementTree.fromstring(svg)
            positions = [float(node.attrib['x']) for node in root.findall('.//s:text', NS)
                         if node.text and node.text.endswith('月')]
            self.assertTrue(all(right - left >= 3 * STEP for left, right in zip(positions, positions[1:])))
            self.assertTrue(all(53.5 <= position <= 853 for position in positions))
            self.assertNotIn('nan', svg.lower())
            self.assertNotIn('inf', svg.lower())

    def test_common_midnight_cards_have_accessible_static_geometry_and_shared_type(self):
        self.assertEqual(FONT, EXPECTED_FONT)
        self.assertEqual(LEVELS, EXPECTED_LEVELS)
        views = [overview(snapshot()), *account_activity({}, None, date(2026, 11, 15)).values()]
        for svg, height in zip(views, (260, 248, 248, 248)):
            with self.subTest(height=height, svg=svg[:80]):
                root = ElementTree.fromstring(svg)
                self.assertEqual(root.get('viewBox'), f'0 0 900 {height}')
                self.assertEqual(root.get('width'), '900')
                self.assertIsNotNone(root.find(f's:g[@font-family="{EXPECTED_FONT}"]', NS))
                self.assertIn('stroke-width="1.2"', svg)
                self.assertIn('stroke-opacity=".22"', svg)
                self.assertIn('#252E42', svg)
                self.assertIn('#F5B7D0', svg)
                self.assertTrue(root.findall('.//s:linearGradient', NS))
                for node in root.iter():
                    self.assertNotIn(node.tag.rsplit('}', 1)[-1],
                                     ('script', 'foreignObject', 'style', 'animate', 'animateTransform',
                                      'animateMotion', 'animateColor', 'set'))
                    self.assertFalse(any(key.lower().startswith('on') or key.endswith('href')
                                         for key in node.attrib))
                    self.assertNotIn('style', node.attrib)

    def test_overview_peak_is_window_scoped_and_first_tied_day_is_highlighted_once(self):
        svg = overview(snapshot([
            {'date': '2026-11-12', 'tokens': 10**15},
            {'date': '2026-11-13', 'tokens': 1_520_000_000},
            {'date': '2026-12-12', 'tokens': 1_520_000_000}]))
        root = ElementTree.fromstring(svg)
        peaks = root.findall('.//s:rect[@fill="url(#overview-peak)"]', NS)
        self.assertEqual(len(peaks), 1)
        self.assertEqual(peaks[0].find('s:title', NS).text, '2026-11-13 · 1,520,000,000')
        self.assertIn('1.52B', ''.join(root.itertext()))
        self.assertIn('2026-11-13', ''.join(root.itertext()))
        self.assertEqual(len(root.findall('.//s:path[@stroke-dasharray="3 5"]', NS)), 2)
        self.assertEqual(len(root.findall('.//s:radialGradient', NS)), 2)
        empty = ElementTree.fromstring(overview(snapshot([])))
        self.assertEqual(empty.findall('.//s:rect[@fill="url(#overview-peak)"]', NS), [])
        self.assertNotIn('1.52B', ''.join(empty.itertext()))
        self.assertIn('暂无非零用量', ''.join(empty.itertext()))

    def test_overview_long_exact_totals_and_duration_adapt_without_entering_neighbours(self):
        svg = overview(snapshot([{'date': '2026-12-12', 'tokens': 10**100}], 10**80))
        root = ElementTree.fromstring(svg)
        total = next(node for node in root.findall('.//s:text', NS) if node.text == f'{10**100:,}')
        clock = root.find('.//s:text[@x="42"][@y="213"]', NS)
        self.assertLess(float(total.get('font-size')), 10)
        self.assertLessEqual(len(total.text) * .67 * float(total.get('font-size')), 396.1)
        self.assertLessEqual(len(clock.text) * .67 * float(clock.get('font-size')), 156.1)

    def test_account_grid_has_53_weeks_seven_rows_and_five_semantic_colours(self):
        self.assertEqual(CELL, 12.5)
        self.assertEqual(STEP, 15.5)
        as_of = date(2026, 11, 15)
        daily = {as_of - timedelta(days=offset): value
                 for offset, value in enumerate((100, 76, 51, 26, 1))}
        svg = account_activity(daily, 254, as_of)['daily']
        root = ElementTree.fromstring(svg)
        cells = [node for node in root.findall('.//s:rect', NS) if node.find('s:title', NS) is not None]
        self.assertEqual(len(cells), 53 * 7)
        self.assertEqual(len({node.get('x') for node in cells}), 53)
        self.assertEqual(len({node.get('y') for node in cells}), 7)
        self.assertTrue(all(float(node.get('width')) == CELL and float(node.get('height')) == CELL
                            for node in cells))
        self.assertTrue(all(float(node.get('x')) + CELL <= 872 and
                            float(node.get('y')) + CELL <= 214 for node in cells))
        by_day = {node.find('s:title', NS).text.split(' · ')[0]: node for node in cells}
        for offset, level in enumerate((4, 4, 3, 2, 1)):
            self.assertEqual(by_day[str(as_of - timedelta(days=offset))].get('fill'), EXPECTED_LEVELS[level])
        for weekday in ('一', '三', '五', '日', '少', '多'):
            self.assertIn(weekday, [node.text for node in root.findall('.//s:text', NS)])
        self.assertIn('ACCOUNT ACTIVITY · 53 WEEKS', svg)
        self.assertIn('数据源：账号接口', svg)
        self.assertIn('Codex · 账号活动 · 每日 Token', svg)

    def test_partial_first_month_does_not_hide_the_following_complete_month(self):
        svg = account_activity({}, None, date(2027, 1, 1))['daily']
        root = ElementTree.fromstring(svg)
        months = [node for node in root.findall('.//s:text', NS) if node.text and node.text.endswith('月')]
        self.assertEqual(months[0].text, '1月')
        self.assertEqual(float(months[0].get('x')), 53.5)

    def test_published_codex_assets_match_the_midnight_render_contract(self):
        root_path = Path(__file__).resolve().parents[1]
        heights = {'codex-overview.svg': 260, 'codex-plan-timeline.svg': 188,
                   'codex-activity-daily.svg': 248, 'codex-activity-weekly.svg': 248,
                   'codex-activity-cumulative.svg': 248}
        for name, height in heights.items():
            with self.subTest(asset=name):
                root = ElementTree.parse(root_path / 'assets' / name).getroot()
                self.assertEqual(root.get('viewBox'), f'0 0 900 {height}')
                self.assertIsNotNone(root.find(f's:g[@font-family="{EXPECTED_FONT}"]', NS))
                outer = root.find('s:rect', NS)
                self.assertEqual(outer.get('rx'), '16')
                self.assertEqual(outer.get('stroke'), '#252E42')
                self.assertEqual(outer.get('stroke-width'), '1.2')
                for node in root.iter():
                    self.assertNotIn(node.tag.rsplit('}', 1)[-1],
                                     ('script', 'foreignObject', 'style', 'animate', 'animateTransform',
                                      'animateMotion', 'animateColor', 'set'))
                    self.assertNotIn('style', node.attrib)
                    self.assertFalse(any(key.lower().startswith('on') or key.endswith('href')
                                         for key in node.attrib))

    def test_account_empty_window_and_partial_week_keep_only_reported_dates(self):
        for as_of in (date(2026, 11, 9), date(2026, 11, 15)):
            views = account_activity({}, None, as_of)
            daily_titles = self.titles(views['daily'])
            self.assertEqual(daily_titles[-1], f'{as_of} · 0')
            self.assertEqual(len(self.titles(views['weekly'])), 53)
            self.assertEqual(len(daily_titles), 52 * 7 + as_of.weekday() + 1)
            self.assertIn('窗口内累计 0', views['cumulative'])


if __name__ == '__main__':
    unittest.main()
