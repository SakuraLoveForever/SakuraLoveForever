"""Add a gentle replay cycle to the generated rainbow chart, preserving its data."""
import math
import re
import sys
from pathlib import Path
from xml.etree import ElementTree

from profile_io import atomic_write


NS = '{http://www.w3.org/2000/svg}'
TIMING = {'dur': '20s', 'repeatCount': 'indefinite', 'calcMode': 'spline',
          'keyTimes': '0;0.15;0.9;1',
          'keySplines': '0.42 0 0.58 1;0 0 1 1;0.42 0 0.58 1'}
OPENING = re.compile(r'<(?:animate|animateTransform)\b[^>]*>')


def _numbers(value):
    try:
        values = [float(part) for part in re.split(r'[\s,]+', value.strip())]
    except ValueError as error:
        raise ValueError('Unrecognized 3D chart animation values') from error
    if not values or not all(math.isfinite(part) for part in values):
        raise ValueError('Non-finite 3D chart animation values')
    return values


def _endpoints(animation):
    values = animation.get('values', '').split(';')
    if len(values) == 2 and animation.get('dur') == '3s' and animation.get('repeatCount') == '1':
        if any(key in animation.attrib for key in ('keyTimes', 'keySplines', 'calcMode',
                                                  'begin', 'end', 'repeatDur', 'from', 'to', 'by')):
            raise ValueError('Unexpected timing on the generated chart')
        return values[0], values[1], 'original'
    if (len(values) == 4 and values[0] == values[3] and values[1] == values[2]
            and all(animation.get(key) == value for key, value in TIMING.items())):
        if any(key in animation.attrib for key in ('begin', 'end', 'repeatDur', 'from', 'to', 'by')):
            raise ValueError('Unexpected timing on the looping chart')
        return values[0], values[1], 'looping'
    raise ValueError('Unsupported 3D chart animation timing')


def _targets(root):
    if root.tag != NS + 'svg':
        raise ValueError('Expected an SVG chart')
    parents = {child: parent for parent in root.iter() for child in parent}
    animations = [node for node in root.iter() if node.tag in (NS + 'animate', NS + 'animateTransform')]
    targets, columns, sides, radar, modes = {}, set(), {}, [], set()
    for animation in animations:
        attribute = animation.get('attributeName')
        if attribute == 'fill-opacity':
            continue
        if attribute not in ('height', 'transform', 'points'):
            raise ValueError('Unexpected animation in the generated chart')
        start, finish, mode = _endpoints(animation)
        modes.add(mode)
        parent = parents[animation]
        if attribute == 'transform':
            if (animation.tag != NS + 'animateTransform' or animation.get('type') != 'translate'
                    or parent.tag != NS + 'g'):
                raise ValueError('Unrecognized column transform')
            if len(_numbers(start)) != 2 or len(_numbers(finish)) != 2:
                raise ValueError('Expected a two-coordinate column translation')
            if parent.get('transform') != f'translate({finish})':
                raise ValueError('Column transform differs from its final value')
            if parent in columns:
                raise ValueError('Duplicate column transform')
            columns.add(parent)
        elif attribute == 'height':
            if animation.tag != NS + 'animate' or parent.tag != NS + 'rect':
                raise ValueError('Unrecognized column height')
            first, last = _numbers(start), _numbers(finish)
            if len(first) != 1 or len(last) != 1 or first[0] < 0 or last[0] < first[0]:
                raise ValueError('Expected a non-negative rising column')
            if parent.get('height') != finish:
                raise ValueError('Column height differs from its final value')
            sides.setdefault(parents.get(parent), []).append((parent, animation))
        else:
            if (animation.tag != NS + 'animate' or parent.tag != NS + 'polygon'
                    or 'radar' not in parent.get('class', '').split()):
                raise ValueError('Unrecognized radar polygon')
            if len(_numbers(start)) != 10 or len(_numbers(finish)) != 10:
                raise ValueError('Expected the five-axis radar chart')
            if parent.get('points') != finish:
                raise ValueError('Radar points differ from their final values')
            radar.append(animation)
        targets[animation] = (start, finish)
    if len(radar) != 1 or not columns or len(modes) != 1:
        raise ValueError('Incomplete or mixed 3D chart animations')
    if set(sides) != columns:
        raise ValueError('Missing column side animations')
    for column_sides in sides.values():
        if len(column_sides) != 2 or len({rect for rect, _ in column_sides}) != 2:
            raise ValueError('Each column must have two animated sides')
        if len({targets[node] for _, node in column_sides}) != 1:
            raise ValueError('Column sides must animate in sync')
    return animations, targets


def _set_attribute(tag, key, value):
    pattern = re.compile(r'(\s' + re.escape(key) + r'\s*=\s*)([\"\'])(.*?)\2', re.S)
    matches = list(pattern.finditer(tag))
    if len(matches) > 1:
        raise ValueError('Duplicate animation attribute')
    if matches:
        return pattern.sub(lambda match: match[1] + match[2] + value + match[2], tag, count=1)
    end = tag.rfind('/>') if tag.endswith('/>') else len(tag) - 1
    return tag[:end] + f' {key}="{value}"' + tag[end:]


def transform(source):
    """Return a fully validated chart without reformatting its original XML."""
    try:
        original = ElementTree.fromstring(source)
        animations, targets = _targets(original)
    except ElementTree.ParseError as error:
        raise ValueError('Invalid generated SVG') from error
    matches = list(OPENING.finditer(source))
    if len(matches) != len(animations):
        raise ValueError('Cannot safely locate the generated animation tags')
    changes = {}
    for index, animation in enumerate(animations):
        if animation not in targets:
            continue
        start, finish = targets[animation]
        attributes = {'values': ';'.join((start, finish, finish, start)), **TIMING}
        tag = matches[index].group()
        for key, value in attributes.items():
            tag = _set_attribute(tag, key, value)
        changes[index] = tag
    pieces, cursor = [], 0
    for index, match in enumerate(matches):
        pieces.extend((source[cursor:match.start()], changes.get(index, match.group())))
        cursor = match.end()
    pieces.append(source[cursor:])
    result = ''.join(pieces)
    updated = ElementTree.fromstring(result)
    _targets(updated)
    before, after = list(original.iter()), list(updated.iter())
    if len(before) != len(after):
        raise ValueError('The chart structure changed during processing')
    for first, second in zip(before, after):
        expected = dict(first.attrib)
        if first in targets:
            start, finish = targets[first]
            expected.update(TIMING, values=';'.join((start, finish, finish, start)))
        if ((first.tag, first.text, first.tail, expected)
                != (second.tag, second.text, second.tail, second.attrib)):
            raise ValueError('The chart data changed during processing')
    return result


def refresh(path):
    """Write only after complete validation, preserving the upstream file on error."""
    source = path.read_bytes().decode('utf-8')
    result = transform(source)
    if result == source:
        return False
    atomic_write(path, result)
    return True


def main():
    chart = Path(__file__).resolve().parents[1] / 'profile-3d-contrib/profile-night-rainbow.svg'
    try:
        changed = refresh(chart)
    except (OSError, ValueError) as error:
        print(f'::warning::3D replay enhancement skipped; generated chart retained. {error}', file=sys.stderr)
        return 1
    print('3D chart replay refreshed.' if changed else '3D chart replay already current.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
