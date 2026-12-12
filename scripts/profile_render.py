"""Pure SVG views of public aggregates; no log scanning, network or file writes."""
from datetime import date, datetime, timedelta
from html import escape
from itertools import accumulate

from profile_io import SHANGHAI, duration, number


BACKGROUND = '#161B27'
BORDER = '#2A3346'
TEXT = '#E8EDF8'
MUTED = '#B1BCD1'
BLUE = '#7AA2F7'
PURPLE = '#BB9AF7'
LEVELS = ('#30394C', '#50456A', '#786396', '#9A80C0', '#BB9AF7')
WEEKS = 53
LEFT = 64
STEP = 20


def label(x, y, content, size=15, color=MUTED, anchor='start', weight=400):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'text-anchor="{anchor}" font-weight="{weight}">{escape(str(content))}</text>')


def card(title, description, graphic, width, height, identity):
    return '\n'.join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-labelledby="{identity}-title {identity}-description">',
        f'<title id="{identity}-title">{escape(title)}</title>',
        f'<desc id="{identity}-description">{escape(description)}</desc>',
        f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="16" '
        f'fill="{BACKGROUND}" stroke="{BORDER}"/>',
        '<g font-family="Segoe UI, Microsoft YaHei, PingFang SC, sans-serif">',
        *graphic, '</g>', '</svg>', '',
    ])


def overview(snapshot):
    """A snapshot-dated 30-calendar-day chart, separate from account usage."""
    stamp = datetime.fromisoformat(snapshot['updated_at'])
    if stamp.tzinfo is None or snapshot['timezone'] != 'Asia/Shanghai':
        raise ValueError('Overview requires a timezone-aware Shanghai snapshot')
    stamp = stamp.astimezone(SHANGHAI)
    as_of = stamp.date()
    tool = snapshot['tools']['codex']
    daily = {}
    for row in tool['daily']:
        day = date.fromisoformat(row['date'])
        if day in daily or day > as_of:
            raise ValueError('Duplicate or future date in the Codex snapshot')
        daily[day] = number(row['tokens'])
    total = sum(daily.values())
    clock = duration(number(tool['active_ms']))
    first = as_of - timedelta(days=29)
    days = [first + timedelta(days=offset) for offset in range(30)]
    window_tokens = sum(daily.get(day, 0) for day in days)
    peak = max(daily.get(day, 0) for day in days) or 1
    total_text = f'{total:,}'
    font_size = min(32, round(370 / (len(total_text) * 0.62), 1))
    description = (f'本机 Codex 日志累计 {total:,} Token，会话活跃时长 {clock}。'
                   f'北京时间快照 {stamp.isoformat(timespec="seconds")}。'
                   f'柱图为 {first} 至 {as_of} 每日 Token，缺日期按零显示；'
                   '包含缓存，不与账号接口或其他工具相加。')
    graphic = [
        label(32, 35, 'Codex · 本机使用记录', 21, TEXT, weight=600),
        label(32, 59, f'快照 {stamp:%Y-%m-%d %H:%M} · 北京时间', 12),
        label(32, 112, total_text, font_size, TEXT, weight=600),
        label(32, 136, '累计 Token · 含缓存', 13),
        label(32, 177, clock, 26, BLUE, weight=600),
        label(32, 199, '会话活跃时长', 13),
        f'<path d="M 440 82 V 199" stroke="{BORDER}"/>',
        label(472, 35, '近 30 日 Token', 16, TEXT, weight=600),
        label(472, 59, f'合计 {window_tokens:,}', 13),
        f'<path d="M 472 170 H 868" stroke="{BORDER}"/>',
    ]
    for index, day in enumerate(days):
        tokens = daily.get(day, 0)
        height = max(2, round(84 * tokens / peak, 2))
        graphic.append(
            f'<rect x="{472 + index * 13.2:.1f}" y="{170 - height:.2f}" '
            f'width="9.2" height="{height}" rx="2" fill="{BLUE if tokens else LEVELS[0]}">'
            f'<title>{day} · {tokens:,}</title></rect>')
    graphic.extend([
        label(472, 190, f'{first:%m/%d}', 12),
        label(670, 190, f'{days[14]:%m/%d}', 12, anchor='middle'),
        label(868, 190, f'{as_of:%m/%d}', 12, anchor='end'),
    ])
    return card('Codex 本机使用记录', description, graphic, 900, 226, 'codex-overview')


def account_activity(daily, lifetime, as_of):
    """Three views of the same validated account buckets and reporting date."""
    first = as_of - timedelta(days=7 * (WEEKS - 1) + as_of.weekday())
    days = [first + timedelta(days=offset) for offset in range((as_of - first).days + 1)]
    peak = max(daily.get(day, 0) for day in days)
    daily_graph = []
    last_month_column = -3
    month = None
    for offset, day in enumerate(days):
        column, row = divmod(offset, 7)
        x = LEFT + column * STEP
        tokens = daily.get(day, 0)
        level = 1 + sum(tokens * 4 > peak * threshold for threshold in range(1, 4)) if tokens else 0
        daily_graph.append(f'<rect x="{x}" y="{108 + row * STEP}" width="16" height="16" '
                           f'rx="4" fill="{LEVELS[level]}"><title>{day} · {tokens:,}</title></rect>')
        if day.month != month:
            month = day.month
            # A rolling window can start and end in the same month; avoid cramped end labels.
            # Month changes can share the first columns of the rolling window.
            if column < WEEKS - 1 and column - last_month_column >= 3:
                daily_graph.append(label(x, 263, f'{month}月'))
                last_month_column = column

    starts = days[::7]
    weekly = [sum(daily.get(day, 0) for day in days[offset:offset + 7])
              for offset in range(0, len(days), 7)]
    weekly_peak = max(weekly) or 1
    weekly_graph = []
    for column, (week, tokens) in enumerate(zip(starts, weekly)):
        height = max(2, round(132 * tokens / weekly_peak))
        weekly_graph.append(f'<rect x="{LEFT + column * STEP}" y="{240 - height}" width="16" '
                            f'height="{height}" rx="4" fill="{PURPLE if tokens else LEVELS[0]}">'
                            f'<title>{week} · {tokens:,}</title></rect>')

    cumulative = list(accumulate(weekly))
    window_tokens = cumulative[-1]
    coordinates = ' '.join(f'{LEFT + column * STEP + 8},{240 - round(132 * tokens / (window_tokens or 1))}'
                           for column, tokens in enumerate(cumulative))
    cumulative_graph = [f'<polyline points="{coordinates}" fill="none" stroke="{PURPLE}" '
                        'stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>']
    interval = label(LEFT, 263, f'{first} — {as_of}')
    lifetime_label = f' · 账号累计 {lifetime:,}' if lifetime is not None else ''
    views = {
        'daily': ('每日 Token', '最近约一年 · 账号接口', daily_graph),
        'weekly': ('每周 Token', '周一开始 · 账号接口', [*weekly_graph, interval]),
        'cumulative': ('累计 Token', f'窗口内累计 {window_tokens:,}{lifetime_label}',
                       [*cumulative_graph, interval]),
    }
    result = {}
    for name, (heading, subtitle, graph) in views.items():
        title = f'Codex Token 活动 · {heading} · {subtitle}'
        graphic = [label(LEFT, 44, 'Codex · 账号活动', 23, TEXT, weight=600),
                   label(LEFT, 74, subtitle, 15),
                   label(1108, 44, heading, 16, PURPLE, 'end'), *graph]
        if name == 'daily':
            graphic.extend([label(914, 282, '少', 12)])
            for index, color in enumerate(LEVELS):
                graphic.append(f'<rect x="{940 + index * 25}" y="270" width="16" height="16" '
                               f'rx="4" fill="{color}"/>')
            graphic.append(label(1070, 282, '多', 12))
        else:
            graphic.append(label(1108, 282, '数据源：Codex 账号接口', 12, anchor='end'))
        description = (f'{first} 至 {as_of}。账号接口统计，非本机日志统计。'
                       '每日色阶以窗口内最高日用量分级，周图包含最后一个未完成周。'
                       f'窗口内累计 {window_tokens:,} Token{lifetime_label}。')
        result[name] = card(title, description, graphic, 1172, 302, f'activity-{name}')
    return result
