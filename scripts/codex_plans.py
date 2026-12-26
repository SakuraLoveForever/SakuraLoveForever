"""Render dated Codex plan observations from local rollout logs."""
import argparse
import json
import os
import sys
from collections import defaultdict
from compression import zstd
from datetime import date, datetime, timedelta
from pathlib import Path

from profile_io import SHANGHAI, atomic_write
from profile_render import (BACKGROUND, BORDER, SECONDARY, card, capsule,
                            fitted_size, gradient, header, label)


PLANS = {'plus': ('Plus', '#7AA2F7'), 'prolite': ('Pro 100', '#BB9AF7'),
         'pro': ('Pro 200', '#E0AF68')}
LEFT, RIGHT, TRACK = 28, 872, 100
GAP_COLOR = '#8B98B1'


def scan(home):
    observations = set()
    for folder in ('sessions', 'archived_sessions'):
        for path in (home / folder).rglob('rollout-*'):
            if path.name.endswith('.jsonl.zst'):
                source = zstd.open(path, 'rb')
            elif path.name.endswith('.jsonl'):
                source = path.open('rb')
            else:
                continue
            with source:
                for line in source:
                    if b'"plan_type"' not in line or b'"token_count"' not in line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        # The active rollout can end in a write still in progress.
                        continue
                    payload = event.get('payload', {})
                    if event.get('type') != 'event_msg' or payload.get('type') != 'token_count':
                        continue
                    limits = payload.get('rate_limits') or {}
                    plan = limits.get('plan_type')
                    if limits.get('limit_id') != 'codex' or plan not in PLANS:
                        continue
                    day = datetime.fromisoformat(event['timestamp']).astimezone(SHANGHAI).date()
                    observations.add((day.isoformat(), plan))
    return sorted(observations)


def periods(observations):
    """Join same-plan readings, retaining gaps and overlapping transition dates."""
    days = defaultdict(set)
    for day, plan in observations:
        days[day].add(plan)
    result = []
    for day, plans in sorted(days.items()):
        # On a transition day extend the prior tier before starting the other tier.
        prior = result[-1][2] if result else None
        ordered = sorted(plans, key=lambda plan: (plan != prior, list(PLANS).index(plan)))
        for plan in ordered:
            if result and result[-1][2] == plan:
                result[-1] = (result[-1][0], day, plan)
            else:
                result.append((day, day, plan))
    return result


def render(rows):
    first, last = date.fromisoformat(rows[0][0]), date.fromisoformat(rows[-1][1])
    stop = last + timedelta(days=1)
    days = (stop - first).days

    def x(day):
        return LEFT + (RIGHT - LEFT) * (day - first).days / days

    graphic = [*header('SUBSCRIPTION TIMELINE', 'Codex 套餐时间线'),
               *capsule(550, 27, 322,
                        f'{first} — {last} · {days} 天 · 北京时间', size=11),
               f'<rect x="{LEFT}" y="92" width="{RIGHT - LEFT}" height="16" rx="8" '
               f'fill="#0B0F18" stroke="{BORDER}"/>']
    definitions = [gradient(f'plan-{plan}', color, end) for (plan, (_, color)), end in zip(
        PLANS.items(), ('#5075C7', '#8664BF', '#AA7943'))]
    edges = []
    dates = [(date.fromisoformat(begin), date.fromisoformat(end)) for begin, end, _ in rows]

    def boundary(day, index, after=False):
        # Tiers sharing a transition date divide its width in observation order.
        touching = [row for row, (begin, end) in enumerate(dates) if begin <= day <= end]
        fraction = (touching.index(index) + int(after)) / len(touching)
        return x(day) + (RIGHT - LEFT) / days * fraction

    for index, (begin, end, plan) in enumerate(rows):
        start, finish = dates[index]
        left, right = boundary(start, index), boundary(finish, index, after=True)
        name, color = PLANS[plan]
        graphic.append(f'<rect x="{left:.4f}" y="94.5" width="{right - left:.4f}" height="11" '
                       f'rx="5.5" fill="url(#plan-{plan})"><title>{name} · {begin} — {end}</title></rect>')
        edges.extend((start, finish))
        if index + 1 < len(rows):
            next_start = date.fromisoformat(rows[index + 1][0])
            if finish + timedelta(days=1) < next_start:
                gap_start = finish + timedelta(days=1)
                gap_end = next_start - timedelta(days=1)
                graphic.append(f'<path d="M {x(gap_start):.2f} {TRACK} H {x(next_start):.2f}" '
                               f'fill="none" stroke="{GAP_COLOR}" stroke-width="2" stroke-dasharray="2 4">'
                               f'<title>缺记录 · {gap_start} — {gap_end}</title></path>')

    # Hollow nodes make transitions visible while preserving each segment's date width.
    nodes = [(index, boundary(dates[index][0], index))
             for index in range(1, len(rows)) if rows[index][2] != rows[index - 1][2]]
    for index, at in nodes:
        plan = rows[index][2]
        if plan != rows[index - 1][2]:
            color = PLANS[plan][1]
            distance = min((abs(at - other) for _, other in nodes if other != at), default=20)
            # Tiny shared-day tiers retain their visible centre and hover target.
            radius = min(3, distance * .24)
            graphic.extend([
                f'<circle cx="{at:.4f}" cy="{TRACK}" r="{radius * 1.8:.4f}" fill="none" '
                f'stroke="{color}" stroke-width="{min(1, radius / 3):.4f}" '
                'stroke-opacity=".22" pointer-events="none"/>',
                f'<circle cx="{at:.4f}" cy="{TRACK}" r="{radius:.4f}" fill="#0B0F18" '
                f'stroke="{color}" stroke-width="{min(1.5, radius / 2):.4f}" pointer-events="none"/>',
            ])

    # Keep endpoint labels and place close transition labels on the upper lane.
    candidates = set(edges)
    current = first.replace(day=1)
    while current <= last:
        if current >= first:
            candidates.add(current)
        current = (current.replace(day=28) + timedelta(days=4)).replace(day=1)
    occupied = {129: [], 77: []}
    endpoints = [first] if first == last else [first, last]
    for day in [*endpoints, *sorted(candidates - {first, last})]:
        at = LEFT if day == first else RIGHT if day == last else x(day)
        anchor = 'start' if day == first else 'end' if day == last else 'middle'
        # Use complete label bounds, including start/end alignment, in both lanes.
        width = 5 * 11 * .67
        position = at if day in endpoints else max(LEFT + width / 2, min(RIGHT - width / 2, at))
        left = position if anchor == 'start' else position - width if anchor == 'end' else position - width / 2
        right = left + width
        y = next((lane for lane in occupied
                  if all(right + 10 <= begin or left >= end + 10 for begin, end in occupied[lane])), None)
        if y is None:
            continue
        occupied[y].append((left, right))
        tick_start, tick_stop = (110, 116) if y == 129 else (90, 85)
        graphic.append(f'<path d="M {at:.2f} {tick_start} V {tick_stop}" stroke="#49556C"/>')
        graphic.append(label(round(position, 2), y, day.strftime('%m/%d'), 11, SECONDARY, anchor))

    def span_days(intervals):
        """Count distinct calendar dates in retained observation spans."""
        count = 0
        previous = None
        for begin, end in sorted(intervals):
            if previous is None or begin > previous:
                count += (end - begin).days + 1
            elif end > previous:
                count += (end - previous).days
            previous = max(previous, end) if previous is not None else end
        return count

    counts = {plan: span_days([dates[index] for index, row in enumerate(rows) if row[2] == plan])
              for plan in PLANS}
    entries = [(f'{name} · {counts[plan]} 天', color) for plan, (name, color) in PLANS.items()]
    entries.append((f'缺记录 · {days - span_days(dates)} 天', GAP_COLOR))
    for index, (content, color) in enumerate(entries):
        at = LEFT + index * 214
        size = fitted_size(content, 157, 12)
        text_width = sum(1 if char in '天缺记录' else .67 for char in content) * size
        centre = at + 107
        marker = centre - text_width / 2 - 12
        graphic.append(f'<rect x="{at}" y="148" width="202" height="25" rx="12.5" '
                       f'fill="{BACKGROUND}" stroke="{BORDER}"/>')
        if index < 3:
            graphic.append(f'<circle cx="{marker:.2f}" cy="160.5" r="3" fill="{color}"/>')
        else:
            graphic.append(f'<path d="M {marker - 6:.2f} 160.5 H {marker + 6:.2f}" stroke="{color}" '
                           'stroke-width="2" stroke-dasharray="2 3"/>')
        graphic.append(label(centre, 165, content, size, color, 'middle'))
    description = ('本机日志记录的套餐观测日期。蓝色 Plus，紫色 Pro 100，'
                   '金色 Pro 200，灰色虚线为不同套餐之间缺少记录的日期。观测范围可能包含同套餐的无活动日。'
                   '各套餐天数按含首尾观测区间合计，同日切换分别计入当天。观测区间不代表账单周期。')
    return card('Codex 套餐时间线', description, graphic, 900, 188, 'plan', definitions)


def refresh(root, home, state):
    previous = json.loads(state.read_text(encoding='utf-8'))['observations'] if state.exists() else []
    observations = sorted({(row['date'], row['plan']) for row in previous} | set(scan(home)))
    if not observations:
        raise ValueError('No Codex plan observations')
    rows = periods(observations)
    image = render(rows)
    atomic_write(state, json.dumps({'schema_version': 1, 'observations': [
        {'date': day, 'plan': plan} for day, plan in observations]}, indent=2) + '\n')
    atomic_write(root / 'assets/codex-plan-timeline.svg', image)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--home', type=Path, default=Path.home() / '.codex', help='Codex log directory')
    local = Path(os.environ.get('LOCALAPPDATA', str(Path.home() / '.local/share')))
    parser.add_argument('--state', type=Path, default=local / 'SakuraLoveForever/codex-plan-observations.json')
    args = parser.parse_args()
    try:
        rows = refresh(args.root, args.home, args.state)
    except (OSError, ValueError, KeyError, zstd.ZstdError):
        print('Codex plan timeline failed. Check local logs and retained observations.', file=sys.stderr)
        return 1
    print(f'Refreshed Codex plan timeline ({rows[0][0]} to {rows[-1][1]}).')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
