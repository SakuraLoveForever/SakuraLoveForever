"""Replay changes must preserve newly generated contribution data and publication."""
import contextlib
import io
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import loop_profile_3d as replay


def chart(height='38.75', points='0,-80 40,-10 18,25 -18,25 -40,-10', total='1701'):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 850">
<style>.rb-l1-top{{animation:rb-l1-top 10s linear infinite;}}@keyframes rb-l1-top{{0%{{fill:red}}100%{{fill:red}}}}</style>
<!-- The generator owns all values, styles, geometry, dates, and titles. -->
<g transform="translate(140 151.13)"><animateTransform attributeName="transform" type="translate" values="140 154.18;140 151.13" dur="3s" repeatCount="1"></animateTransform>
<rect width="18" height="18" class="rb-l1-top" style="animation-delay:-0.195s"/>
<rect width="18" height="{height}"><title>2026-12-26 · {total}</title><animate attributeName="height" values="2.6;{height}" dur="3s" repeatCount="1"/></rect>
<rect width="18" height="{height}"><animate attributeName="height" values="2.6;{height}" dur="3s" repeatCount="1"/></rect></g>
<polygon class="radar" points="{points}"><animate attributeName="points" values="0,-24.96 23.74,-7.71 14.67,20.19 -14.67,20.19 -23.74,-7.71;{points}" dur="3s" repeatCount="1"/></polygon>
<text>{total} contributions · 数据来自 GitHub</text>
<path d="M2 4" fill="red"><title>Python {total}</title><animate attributeName="fill-opacity" values="0;0.2;0.4;0.6;0.8;1;1;1;1;1" dur="3s" repeatCount="1"/></path>
</svg>'''


def animations(svg):
    return [node for node in ElementTree.fromstring(svg).iter()
            if node.tag.rsplit('}', 1)[-1] in ('animate', 'animateTransform')]


def without_targets(svg):
    return re.sub(r'<(?:animate|animateTransform)\b[^>]*>',
                  lambda match: '' if 'fill-opacity' not in match.group() else match.group(), svg)


class Profile3DLoopTests(unittest.TestCase):
    def test_columns_and_radar_replay_in_sync_with_smooth_return_and_long_hold(self):
        original = chart()
        updated = replay.transform(original)
        before, after = animations(original), animations(updated)
        self.assertEqual(len(before), len(after))
        for first, second in zip(before, after):
            if first.get('attributeName') == 'fill-opacity':
                self.assertEqual(first.attrib, second.attrib)
                continue
            start, finish = first.get('values').split(';')
            self.assertEqual(second.get('values').split(';'), [start, finish, finish, start])
            self.assertEqual(second.get('dur'), '20s')
            self.assertEqual(second.get('repeatCount'), 'indefinite')
            self.assertEqual(second.get('calcMode'), 'spline')
            self.assertEqual(second.get('keyTimes'), '0;0.15;0.9;1')
            self.assertEqual(second.get('keySplines'), '0.42 0 0.58 1;0 0 1 1;0.42 0 0.58 1')
            self.assertEqual(second.get('begin'), None)
        self.assertEqual(without_targets(original), without_targets(updated))
        self.assertNotRegex(updated, r'<(?:script|foreignObject)\b')

    def test_each_new_snapshot_keeps_its_own_heights_radar_points_and_totals(self):
        for height, total in (('38.75', '1701'), ('89.16', '2914')):
            with self.subTest(total=total):
                points = f'0,-{height} 40,-10 18,25 -18,25 -40,-10'
                original = chart(height, points, total)
                updated = replay.transform(original)
                self.assertIn(f'height="{height}"', updated)
                self.assertIn(f'points="{points}"', updated)
                self.assertIn(f'>{total} contributions', updated)
                self.assertEqual(without_targets(original), without_targets(updated))

    def test_reprocessing_is_byte_identical_including_single_quotes_and_crlf(self):
        for original in (chart(), chart().replace('"', "'").replace('\n', '\r\n')):
            with self.subTest(crlf='\r\n' in original):
                first = replay.transform(original)
                self.assertEqual(replay.transform(first), first)
                self.assertEqual(without_targets(first), without_targets(original))

    def test_current_generated_chart_is_supported_and_deterministic_without_writing_it(self):
        original = (ROOT / 'profile-3d-contrib/profile-night-rainbow.svg').read_bytes()
        first = replay.transform(original.decode('utf-8'))
        self.assertEqual(replay.transform(first), first)
        self.assertEqual(without_targets(first), without_targets(original.decode('utf-8')))
        self.assertEqual((ROOT / 'profile-3d-contrib/profile-night-rainbow.svg').read_bytes(), original)

    def test_partial_or_changed_upstream_animation_structure_is_rejected_as_a_whole(self):
        original = chart()
        side = '<animate attributeName="height" values="2.6;38.75" dur="3s" repeatCount="1"/>'
        changed = [original.replace(side, '', 1),
                   original.replace(side, '', 1).replace(side, side + side, 1),
                   original.replace('class="radar"', 'class="different"'),
                   original.replace('dur="3s"', 'dur="4s"', 1),
                   original.replace('type="translate"', 'type="scale"'),
                   original.replace('values="2.6;38.75"', 'values="2.6;38.76"', 1),
                   original.replace('values="2.6;38.75"', 'values="2.6;nan"', 1),
                   original.replace('values="2.6;38.75"', 'values="2.6;inf"', 1),
                   original.replace('attributeName="points"', 'attributeName="d"'),
                   original.replace('dur="3s"', 'begin="2s" dur="3s"', 1),
                   original.replace('dur="3s"', 'calcMode="linear" dur="3s"', 1),
                   original.replace('0,-80 40,-10 18,25 -18,25 -40,-10', '0,-80 40,-10'),
                   original.replace('</svg>', '<!-- <animate values="0;1"> --></svg>'),
                   '<svg/>', '<html>API error</html>', '<svg']
        for source in changed:
            with self.subTest(source=source[:100]):
                with self.assertRaises(ValueError):
                    replay.transform(source)

    def test_mixed_replay_and_upstream_timing_is_rejected_without_touching_file(self):
        original = chart()
        complete = replay.transform(original)
        raw_tag = replay.OPENING.search(original).group()
        loop_tag = replay.OPENING.search(complete).group()
        mixed = original.replace(raw_tag, loop_tag)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'profile.svg'
            path.write_bytes(mixed.encode())
            with patch.object(replay, 'atomic_write') as writer:
                with self.assertRaises(ValueError):
                    replay.refresh(path)
                writer.assert_not_called()
            self.assertEqual(path.read_bytes(), mixed.encode())

    def test_refresh_is_atomic_and_second_call_does_not_rewrite(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'profile.svg'
            path.write_bytes(chart().encode())
            self.assertTrue(replay.refresh(path))
            before = path.read_bytes()
            with patch.object(replay, 'atomic_write') as writer:
                self.assertFalse(replay.refresh(path))
                writer.assert_not_called()
            self.assertEqual(path.read_bytes(), before)
            path.write_bytes(chart().encode())
            original = path.read_bytes()
            with patch.object(Path, 'replace', side_effect=OSError('write unavailable')):
                with self.assertRaises(OSError):
                    replay.refresh(path)
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(path.with_suffix('.svg.tmp').exists())

    def test_command_failure_preserves_the_fresh_upstream_chart_for_publication(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / 'profile-3d-contrib/profile-night-rainbow.svg'
            path.parent.mkdir()
            original = chart().replace('class="radar"', 'class="changed-upstream-format"').encode()
            path.write_bytes(original)
            with patch.object(replay, '__file__', str(root / 'scripts/loop_profile_3d.py')):
                with contextlib.redirect_stderr(io.StringIO()) as error:
                    self.assertEqual(replay.main(), 1)
            self.assertEqual(path.read_bytes(), original)
            self.assertIn('::warning::', error.getvalue())

    def test_workflow_applies_replay_after_generation_and_retry_before_publication(self):
        workflow = (ROOT / '.github/workflows/profile-3d.yml').read_text(encoding='utf-8')
        generate = workflow.index('      - name: Generate 3D contribution charts')
        retry = workflow.index('      - name: Retry generation after an API failure')
        enhance = workflow.index('      - name: Add smooth replay to the rainbow chart')
        publish = workflow.index('      - name: Commit & Push')
        self.assertLess(generate, retry)
        self.assertLess(retry, enhance)
        self.assertLess(enhance, publish)
        self.assertEqual(workflow[enhance:publish],
                         '      - name: Add smooth replay to the rainbow chart\n'
                         '        continue-on-error: true\n'
                         '        run: python3 scripts/loop_profile_3d.py\n')
        self.assertIn('cron: "0 */6 * * *"', workflow)
        self.assertIn("if: steps.generate.outcome == 'failure'", workflow)
        self.assertEqual(workflow.count('uses: yoshi389111/github-profile-3d-contrib@latest'), 2)
        self.assertIn('cancel-in-progress: false', workflow)
        self.assertIn('git add -- profile-3d-contrib', workflow[publish:])


if __name__ == '__main__':
    unittest.main()
