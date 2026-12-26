"""Pure SVG views of public aggregates; no log scanning, network or file writes."""
from datetime import date, datetime, timedelta
from html import escape
from itertools import accumulate
from unicodedata import east_asian_width

from profile_io import SHANGHAI, duration, number


BACKGROUND = '#131824'
BORDER = '#252E42'
TEXT = '#EDF2FC'
MUTED = '#8B98B1'
SECONDARY = '#9AA7C0'
BLUE = '#7AA2F7'
PURPLE = '#BB9AF7'
PINK = '#F5B7D0'
GOLD = '#E0AF68'
TEAL = '#73DACA'
LEVELS = ('#1C2334', '#463868', '#7454A6', '#B687E8', PINK)
FONT = 'Segoe UI, Microsoft YaHei, PingFang SC, sans-serif'
WEEKS = 53
LEFT = 53.5
STEP = 15.5
CELL = 12.5


def fitted_size(content, width, preferred):
    """Conservative advance widths keep exact, arbitrarily long totals in bounds."""
    units = sum(1 if east_asian_width(char) in ('W', 'F') else 0.67 for char in str(content))
    return round(min(preferred, width / (units or 1)), 3)


def label(x, y, content, size=13, color=MUTED, anchor='start', weight=400, tracking=0):
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'text-anchor="{anchor}" font-weight="{weight}" letter-spacing="{tracking}">'
            f'{escape(str(content))}</text>')


def header(eyebrow, title):
    return [label(28, 29, eyebrow, 10, SECONDARY, weight=600, tracking=1.6),
            label(28, 56, title, 21, TEXT, weight=600)]


def capsule(x, y, width, content, color=SECONDARY, dot=False, height=28, size=12):
    result = [f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{height / 2}" '
              f'fill="{BACKGROUND}" stroke="{BORDER}"/>']
    if dot:
        result.append(f'<circle cx="{x + 15}" cy="{y + height / 2}" r="3" fill="{TEAL}"/>')
    inset = 26 if dot else 13
    result.append(label(x + width / 2 + (6 if dot else 0), y + height / 2 + 4, content,
                        fitted_size(content, width - inset - 13, size), color, 'middle'))
    return result


def gradient(identity, color, end, vertical=False):
    return (f'<linearGradient id="{identity}" x1="0" y1="0" '
            f'x2="{0 if vertical else 1}" y2="{1 if vertical else 0}">'
            f'<stop stop-color="{color}"/><stop offset="1" stop-color="{end}"/>'
            '</linearGradient>')


def card(title, description, graphic, width, height, identity, definitions=(), glow=False):
    definitions = [
        f'<linearGradient id="{identity}-surface" x1="0" y1="0" x2="1" y2="1">'
        '<stop stop-color="#141A27"/><stop offset="1" stop-color="#0E131E"/></linearGradient>',
        *definitions,
    ]
    decoration = []
    if glow:
        definitions += [
            f'<clipPath id="{identity}-clip"><rect x="1" y="1" width="{width - 2}" '
            f'height="{height - 2}" rx="16"/></clipPath>',
            f'<radialGradient id="{identity}-blue"><stop stop-color="{BLUE}" stop-opacity=".09"/>'
            '<stop offset="1" stop-color="#141A27" stop-opacity="0"/></radialGradient>',
            f'<radialGradient id="{identity}-pink"><stop stop-color="{PINK}" stop-opacity=".065"/>'
            '<stop offset="1" stop-color="#0E131E" stop-opacity="0"/></radialGradient>',
        ]
        decoration = [f'<g clip-path="url(#{identity}-clip)">',
                      f'<ellipse cx="220" cy="55" rx="340" ry="210" fill="url(#{identity}-blue)"/>',
                      f'<ellipse cx="825" cy="240" rx="300" ry="190" fill="url(#{identity}-pink)"/>',
                      '</g>']
    return '\n'.join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" '
        f'aria-labelledby="{identity}-title {identity}-description">',
        f'<title id="{identity}-title">{escape(title)}</title>',
        f'<desc id="{identity}-description">{escape(description)}</desc>',
        '<defs>', *definitions, '</defs>',
        f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="16" '
        f'fill="url(#{identity}-surface)" stroke="{BORDER}" stroke-width="1.2"/>',
        *decoration,
        f'<path d="M 17 1.6 H {width - 17}" fill="none" stroke="{PINK}" stroke-opacity=".22"/>',
        f'<g font-family="{FONT}">', *graphic, '</g>', '</svg>', '',
    ])


def compact(value):
    """A short chart annotation; precise values stay in the SVG title elements."""
    if value >= 10**15:
        digits = str(value)
        return f'{digits[0]}.{digits[1:3]}e{len(digits) - 1}'
    for divisor, suffix in ((10**12, 'T'), (10**9, 'B'), (10**6, 'M'), (1000, 'K')):
        if value >= divisor:
            return f'{value / divisor:.2f}'.rstrip('0').rstrip('.') + suffix
    return str(value)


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
    peak_day = max(days, key=lambda day: daily.get(day, 0))
    peak = daily.get(peak_day, 0)
    total_text = f'{total:,}'
    peak_text = compact(peak)
    description = (f'本机 Codex 日志累计 {total:,} Token，会话活跃时长 {clock}。'
                   f'北京时间快照 {stamp.isoformat(timespec="seconds")}。'
                   f'柱图为 {first} 至 {as_of} 每日 Token，缺日期按零显示；'
                   '包含缓存，不与账号接口或其他工具相加。')
    graphic = [
        *header('LOCAL LOGS · CODEX OVERVIEW', 'Codex · 本机使用记录'),
        *capsule(628, 27, 244, f'北京时间快照 · {stamp:%Y-%m-%d %H:%M}', dot=True),
        label(28, 119, total_text, fitted_size(total_text, 396, 40), TEXT, weight=600),
        label(28, 141, '累计 Token · 含缓存', 12),
        '<rect x="28" y="160" width="184" height="72" rx="11" '
        f'fill="{BACKGROUND}" stroke="{BORDER}"/>',
        label(42, 181, '会话活跃时长', 11),
        label(42, 213, clock, fitted_size(clock, 156, 23), BLUE, weight=600),
        '<rect x="224" y="160" width="208" height="72" rx="11" '
        f'fill="{BACKGROUND}" stroke="{BORDER}"/>',
        label(238, 181, '近 30 日单日峰值', 11),
        label(238, 213, peak_text, fitted_size(peak_text, 96, 23), GOLD, weight=600),
        label(418, 213, str(peak_day) if peak else '暂无非零用量', 10, anchor='end'),
        f'<path d="M 452 85 V 232" stroke="{BORDER}"/>',
        label(472, 94, '近 30 日 Token', 14, TEXT, weight=600),
        label(472, 114, f'合计 {window_tokens:,}', fitted_size(f'合计 {window_tokens:,}', 400, 11)),
        *[f'<path d="M 472 {y} H 872" stroke="{BORDER}" stroke-opacity=".65" '
          'stroke-dasharray="3 5"/>' for y in (162, 187)],
        f'<path d="M 472 212 H 872" stroke="{BORDER}"/>',
    ]
    definitions = [gradient('overview-bars', BLUE, '#3F619E', vertical=True),
                   gradient('overview-peak', '#F2CB91', GOLD, vertical=True)]
    for index, day in enumerate(days):
        tokens = daily.get(day, 0)
        height = max(2, round(76 * tokens / (peak or 1), 2))
        highlighted = peak > 0 and day == peak_day
        fill = 'url(#overview-peak)' if highlighted else 'url(#overview-bars)' if tokens else LEVELS[0]
        at = 472 + index * 13.4
        graphic.append(
            f'<rect x="{at:.1f}" y="{212 - height:.2f}" width="9.2" height="{height}" '
            f'rx="2" fill="{fill}"><title>{day} · {tokens:,}</title></rect>')
        if highlighted:
            # End-aligned labels keep a peak at the last day within the right edge.
            center = at + 4.6
            annotation = compact(tokens)
            annotation_width = len(annotation) * 7
            anchor = 'start' if center < 472 + annotation_width / 2 else (
                'end' if center > 872 - annotation_width / 2 else 'middle')
            graphic.append(label(center, 212 - height - 8, annotation, 10, GOLD, anchor, 600))
    graphic.extend([
        label(472, 235, f'{first:%m/%d}', 11),
        label(670, 235, f'{days[14]:%m/%d}', 11, anchor='middle'),
        label(872, 235, f'{as_of:%m/%d}', 11, anchor='end'),
    ])
    return card('Codex 本机使用记录', description, graphic, 900, 260, 'codex-overview',
                definitions, glow=True)


def account_activity(daily, lifetime, as_of):
    """Three views of the same validated account buckets and reporting date."""
    first = as_of - timedelta(days=7 * (WEEKS - 1) + as_of.weekday())
    days = [first + timedelta(days=offset) for offset in range((as_of - first).days + 1)]
    peak = max(daily.get(day, 0) for day in days)
    daily_graph = []
    month_candidates = []
    month = None
    for offset, day in enumerate(days):
        column, row = divmod(offset, 7)
        x = LEFT + column * STEP
        tokens = daily.get(day, 0)
        level = 1 + sum(tokens * 4 > peak * threshold for threshold in range(1, 4)) if tokens else 0
        daily_graph.append(f'<rect x="{x}" y="{108 + row * STEP}" width="{CELL}" height="{CELL}" '
                           f'rx="3" fill="{LEVELS[level]}"><title>{day} · {tokens:,}</title></rect>')
        if day.month != month:
            month = day.month
            if column < WEEKS - 1:
                month_candidates.append((column, month, offset == 0 and day.day != 1))
    for row, weekday in ((0, '一'), (2, '三'), (4, '五'), (6, '日')):
        daily_graph.append(label(28, 118 + row * STEP, weekday, 10))

    # Keep full month starts first. A short opening month must not displace
    # the following complete month just because its label was encountered first.
    months = []
    for column, month, partial in sorted(month_candidates, key=lambda item: (item[2], item[0])):
        if all(abs(column - prior[0]) >= 3 for prior in months):
            months.append((column, month))
    month_labels = [label(LEFT + column * STEP, 98, f'{month}月', 12)
                    for column, month in sorted(months)]

    starts = days[::7]
    weekly = [sum(daily.get(day, 0) for day in days[offset:offset + 7])
              for offset in range(0, len(days), 7)]
    weekly_peak = max(weekly) or 1
    weekly_graph = []
    for column, (week, tokens) in enumerate(zip(starts, weekly)):
        height = max(2, round(104 * tokens / weekly_peak, 2))
        weekly_graph.append(f'<rect x="{LEFT + column * STEP}" y="{214 - height}" width="{CELL}" '
                            f'height="{height}" rx="3" fill="{PURPLE if tokens else LEVELS[0]}">'
                            f'<title>{week} · {tokens:,}</title></rect>')

    cumulative = list(accumulate(weekly))
    window_tokens = cumulative[-1]
    coordinates = ' '.join(f'{LEFT + column * STEP + CELL / 2},{214 - round(104 * tokens / (window_tokens or 1), 2)}'
                           for column, tokens in enumerate(cumulative))
    cumulative_graph = [f'<polyline points="{coordinates}" fill="none" stroke="{PURPLE}" '
                        'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>']
    lifetime_label = f' · 账号累计 {lifetime:,}' if lifetime is not None else ''
    views = {
        'daily': ('每日 Token', '最近约一年 · 账号接口', daily_graph),
        'weekly': ('每周 Token', '周一开始 · 账号接口', weekly_graph),
        'cumulative': ('累计 Token', f'窗口内累计 {window_tokens:,}{lifetime_label}', cumulative_graph),
    }
    result = {}
    for name, (heading, subtitle, graph) in views.items():
        title = f'Codex Token 活动 · {heading} · {subtitle}'
        graphic = [*header('ACCOUNT ACTIVITY · 53 WEEKS', f'Codex · 账号活动 · {heading}'),
                   *capsule(716, 27, 156, '数据源：账号接口', dot=True, size=11)]
        if name == 'cumulative':
            graphic.append(label(28, 78, subtitle, fitted_size(subtitle, 844, 12)))
        graphic.extend(month_labels)
        if name != 'daily':
            graphic += [f'<path d="M {LEFT} {y} H 872" stroke="{BORDER}" '
                        'stroke-dasharray="3 5"/>' for y in (136, 175)]
            graphic.append(f'<path d="M {LEFT} 214 H 872" stroke="{BORDER}"/>')
        graphic.extend(graph)
        graphic.append(label(28, 235, f'{first} — {as_of}', 11))
        if name == 'daily':
            graphic.append(label(728, 235, '少', 11))
            for index, color in enumerate(LEVELS):
                graphic.append(f'<rect x="{750 + index * 18}" y="225" width="{CELL}" '
                               f'height="{CELL}" rx="3" fill="{color}"/>')
            graphic.append(label(852, 235, '多', 11))
        else:
            graphic.append(label(872, 235, '周一开始 · 包含最后一个未完成周', 11, anchor='end'))
        description = (f'{first} 至 {as_of}。账号接口统计，非本机日志统计。'
                       '每日色阶以窗口内最高日用量分级，周图包含最后一个未完成周。'
                       f'窗口内累计 {window_tokens:,} Token{lifetime_label}。')
        result[name] = card(title, description, graphic, 900, 248, f'activity-{name}')
    return result
