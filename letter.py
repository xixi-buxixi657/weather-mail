"""One set of letter content, with both email-safe HTML and plain text."""
from calendar import monthrange
from datetime import date
from email.message import EmailMessage
from email.utils import format_datetime
from html import escape
import re

import requests

from forecast import Brief

SENDER = '大大涵'
RECIPIENT = '小宝'
SEASONS = (
    ('冬', '#30486c', '#978bae', '#eaf0f6'),
    ('春', '#315c56', '#89a98c', '#eef4ed'),
    ('夏', '#17516a', '#67b9b7', '#e7f5f5'),
    ('秋', '#773e3a', '#d68a5f', '#fbefe5'),
)


def anniversary(value, today):
    if not value:
        return ''
    try:
        start = date.fromisoformat(value)
    except ValueError:
        return ''
    if today < start:
        return ''
    days = (today - start).days + 1
    for year in (today.year, today.year + 1):
        event = date(year, start.month, min(start.day, monthrange(year, start.month)[1]))
        if event >= today:
            break
    remaining = (event - today).days
    if not remaining:
        return f'第 {days} 天 · 纪念日快乐'
    return f'相爱第 {days} 天 · 离纪念日 {remaining} 天'


def greeting(b, key, special):
    if special:
        return '喜欢和你一起，把普通日子过成纪念日。'
    if b.alerts:
        return '慢一点没关系，我最盼你平安到家。'
    if key:
        try:
            response = requests.post('https://api.deepseek.com/chat/completions',
                headers={'Authorization': f'Bearer {key}'}, timeout=(3, 8), json={
                    'model': 'deepseek-flash', 'thinking': {'type': 'disabled'}, 'max_tokens': 80,
                    'messages': [
                        {'role': 'system', 'content': '写给女朋友的一句话，像日常聊天，中文十到十八字。'
                         '从生活细节写想念，不编造经历或承诺。只写正文，不要称呼、落款、天气判断、'
                         '出行建议、温度、预警、数字、表情或格式。'},
                        {'role': 'user', 'content': f'{b.at.month}月，星期{"一二三四五六日"[b.at.weekday()]}，'
                         f'氛围：{b.scene}，体感：{"冷" if b.feels < 10 else "热" if b.feels > 27 else "温和"}。'},
                    ]})
            response.raise_for_status()
            text = response.json()['choices'][0]['message']['content']
            if isinstance(text, str):
                text = text.strip()
                if re.fullmatch(r'[一-鿿，。！？、；：…“”‘’～ ]{8,22}', text) and not re.search(
                        f'预警|气温|天气|下雨|下雪|暴雨|出门|出行|穿衣|带伞|{SENDER}|{RECIPIENT}', text):
                    return text
        except (requests.RequestException, KeyError, IndexError, ValueError, TypeError):
            pass
        print('问候不可用，改用本地短笺')
    notes = ('想把第一个拥抱，夹在信里寄给你。', '有空的话，讲件小事给我听吧。',
             '想把面包最酥的那一角留给你。', '今天也想听你笑出声。',
             '偶尔偷个懒也好，我陪你。', '没什么事，就是想喊喊你的名字。',
             '你讲的小事，我每一件都爱听。', '今天的想念，要多贴一张邮票。')
    return notes[b.at.date().toordinal() % len(notes)]


ALERT_URL = 'https://www.nmc.cn/publish/alarm.html'


def landscape(month, scene):
    """Decorative layers only: if mail strips gradients the solid ink stays."""
    season, ink, horizon, paper = SEASONS[month % 12 // 3]
    sky, sun = {'clear': (horizon, '#ffe3a2'), 'snow': ('#a6bfd9', '#f6fbff'),
                'rain': ('#6685a4', '#cfdeea'), 'mist': ('#a1a3b4', '#f5e9d9')}[scene]
    layers = []

    def dot(x, y, size, color):
        layers.append(f'radial-gradient(circle at {x}% {y}%,{color} {size}px,transparent {size+1}px)')

    def hill(x, y, width, height, color):
        layers.append(f'radial-gradient(ellipse {width}% {height}% at {x}% {y}%,{color} 99%,transparent 100%)')

    if scene == 'snow':
        for x, y in [(55, 18), (73, 22), (62, 55), (94, 45), (77, 70), (90, 21), (68, 39)]:
            dot(x, y, 1, '#fff')
    if scene == 'rain':
        layers.append('repeating-linear-gradient(114deg,transparent 0 18px,rgba(230,246,255,.07) 19px 20px)')
    hill(4, 117, 76, 30, ink)
    hill(108, 119, 71, 51, 'rgba(22,39,57,.45)')
    hill(57, 110, 43, 32, 'rgba(255,248,231,.28)')
    hill(108, 89, 41, 32, 'rgba(248,249,255,.32)')
    if scene in ('rain', 'mist'):
        hill(80, 49, 17, 3, 'rgba(231,243,254,.65)')
        hill(93, 42, 16, 2, 'rgba(231,243,254,.4)')
    dot(81, 39, 25, sun)
    dot(81, 39, 36, 'rgba(255,242,213,.14)')
    dot(81, 39, 49, 'rgba(255,242,213,.08)')
    layers.append(f'linear-gradient(110deg,{ink} 27%,{sky} 100%)')
    return season, ink, paper, ','.join(layers)


def warning(b):
    if b.alerts is None:
        return '预警暂时查不到', '出门前请核实当地预警'
    if not b.alerts:
        return '', ''
    first, count = b.alerts[0], len(b.alerts)
    title = first + (f' · 另 {count - 1} 条' if count > 1 else '')
    # Use advice for the top event only, never a truncated official instruction.
    for event, advice in [('暴雨', '避开积水和下穿通道'), ('暴雪', '路面易结冰，尽量少出门'),
                          ('雷电', '到室内避雨，不在树下停留'), ('大风', '远离广告牌和临时搭建物'),
                          ('高温', '避开午后暴晒，及时补水'), ('台风', '留在室内，远离门窗')]:
        if event in first:
            return title, advice
    return title, '请按当地气象台指引做好防护'


def timeline(hours):
    if len(hours) > 4:
        hours = [hours[round(i * (len(hours) - 1) / 3)] for i in range(4)]
    cells, lines = [], []
    for point in hours:
        hour = f'{point.hour:02}时'
        pop = f' {point.pop}%' if point.pop else ''
        sky = point.sky + pop
        lines.append(f'{hour} {point.temp}° {sky}')
        probability = f'<div style="font-size:13px">{pop}</div>' if pop else ''
        cells.append(f'<td align="center" valign="top" style="font-size:13px;padding:0 2px">{hour}'
                     f'<div style="font-size:21px;font-weight:650;line-height:1.6">{point.temp}°</div>'
                     f'<div style="font-size:13px">{escape(point.sky)}</div>{probability}</td>')
    if not cells:
        return '', ''
    return '  /  '.join(lines), ('<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
            'style="table-layout:fixed"><tr>' + ''.join(cells) + '</tr></table>')


def compose(b: Brief, ann='', key=''):
    season, ink, paper, art = landscape(b.at.month, b.scene)
    when = f'{b.at.month}月{b.at.day}日 周{"一二三四五六日"[b.at.weekday()]}'
    together = anniversary(ann, b.at.date())
    note = greeting(b, key, '纪念日快乐' in together)
    hello = '早安' if b.at.hour < 12 else '下午好' if b.at.hour < 18 else '晚上好'
    title = f'{RECIPIENT}，{hello}'
    span = f'{b.low}° ~ {b.high}°'
    warning_title, action = warning(b)
    subject = f'{RECIPIENT}，{b.focus}｜{span} · {b.place} · {when}'
    preview = f'{title}。{action + "。" if action else ""}体感 {b.feels}°，{b.outfit}。'
    signature = f'—— {SENDER}'
    plain = [title, f'{when} {b.place} · {b.observation} {b.temp}°，体感 {b.feels}°', f'{b.sky} {span}']
    alert_html = ''
    if warning_title:
        plain.extend([warning_title, action, f'中央气象台：{ALERT_URL}'])
        alert_html = f"""<div class="alert" style="background-color:#ffede4;color:#92341f;padding:12px 16px;
            border-radius:15px;margin-bottom:16px;line-height:1.55;font-size:15px">
            <b>{escape(warning_title)}</b>　<a style="color:inherit;font-size:13px" href="{ALERT_URL}">查看预警</a>
            <div style="font-size:14px">{escape(action)}</div></div>"""
    # One safety line. Suppress advice duplicated by the alert directly above it.
    reminder = ''
    if not b.alerts and b.risks:
        event, tip = b.risks[0]
        if tip:
            hazards = [name for name, _ in b.risks if name not in b.sky][:2]
            reminder = ' · '.join(filter(None, ['、'.join(hazards), tip]))
    details = '，'.join(b.layers)
    travel = ' · '.join(b.outlook)
    plain.extend([b.outfit, details, b.comparison, reminder, travel])
    hours, hour_html = timeline(b.hours)
    plain.extend([hours, b.tomorrow, note, signature, together])
    credit = f'和风天气 · {b.at:%H:%M} 北京时间'
    plain.extend([credit, *b.credits])
    credits = [f'<a style="color:inherit" href="{escape(c)}">数据来源</a>'
               if c.startswith('https://') else escape(c) for c in b.credits]
    footer = '<br>'.join([credit, *credits])

    def line(value, size=14, margin=5):
        return (f'<div style="font-size:{size}px;margin-top:{margin}px">{escape(value)}</div>'
                if value else '')

    def strip(content):
        if not content:
            return ''
        return (f'<div class="tint" style="background-color:{paper};color:{ink};padding:12px 6px;'
                f'border-radius:16px;margin-top:16px">{content}</div>')

    html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting"><meta name="format-detection" content="telephone=no,date=no,address=no">
<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">
<style>:root{{color-scheme:light dark}} a[x-apple-data-detectors]{{color:inherit!important}}
@media(prefers-color-scheme:dark){{body,.paper{{background-color:#101825!important;color:#a7bacd!important}}
.card{{background-color:#202c3b!important;color:#f0f4f8!important}}.muted{{color:#b7c8da!important}}
.tint{{background-color:#2c3c50!important;color:#e2eefb!important}}.accent{{color:#c7e1fa!important}}
.alert{{background-color:#542f2b!important;color:#ffe3d6!important}}.rule{{border-color:#3f5064!important}}}}
</style></head><body style="margin:0;background-color:{paper};font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(preview)}</div>
<div class="paper" style="background-color:{paper};padding:14px 12px;color:#546477;overflow-wrap:anywhere">
<table role="presentation" align="center" width="100%" cellspacing="0" cellpadding="0" border="0"
style="max-width:480px;table-layout:fixed;margin:0 auto"><tr><td>
<div style="background-color:{ink};background-image:{art};color:white;border-radius:24px 24px 0 0;padding:19px 21px 31px;line-height:1.45">
<div style="font-size:13px;letter-spacing:.6px">{season}日来信　/　{when}　·　{escape(b.place)}</div>
<div style="font-size:23px;font-weight:650;margin-top:12px">{title}</div>
<div style="font-size:46px;font-weight:600;line-height:1.3">{b.temp}°<span style="font-size:16px;font-weight:400">　体感 {b.feels}°</span></div>
<div style="font-size:15px">{escape(b.sky)}　<span style="white-space:nowrap">{span}</span></div></div>
<div class="card" style="background-color:#fffefd;padding:18px 19px;border-radius:0 0 24px 24px;color:#233146;font-size:16px;line-height:1.55">
{alert_html}<div class="muted" style="color:#546477;font-size:14px">今天穿什么　{escape(b.comparison)}</div>
<div class="accent" style="color:{ink};font-size:18px;font-weight:650;margin-top:5px">{escape(b.outfit)}</div>
{line(details, 15)}{line(reminder, 15)}
<div class="accent" style="color:{ink}">{line(travel, 14, 7)}</div>{strip(hour_html)}
<div class="muted" style="color:#546477;text-align:center">{line(b.tomorrow, 14, 10)}</div>
<div class="rule" style="border-top:1px dashed #ccd5db;margin-top:15px;padding-top:14px;text-align:center">
<div class="accent" style="font:17px/1.6 Georgia,STSong,serif;color:{ink}">{escape(note)}</div>
<div class="muted" style="color:#546477">{line(signature, 14, 4)}{line(together, 13, 6)}</div></div></div>
</td></tr><tr><td style="text-align:center;font-size:12px;line-height:1.55;padding:12px 5px;word-break:break-word">{footer}</td></tr>
</table></div></body></html>"""
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['Date'] = format_datetime(b.at)
    msg.set_content('\n'.join(filter(None, plain)), cte='base64')
    msg.add_alternative(html, subtype='html', cte='base64')
    return msg
