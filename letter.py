"""One set of letter content, with both email-safe HTML and plain text."""
from calendar import monthrange
from datetime import date
from email.message import EmailMessage
from email.utils import format_datetime
from html import escape
import re

import requests

from forecast import Brief

NAME = '大大涵'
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
        return f'在一起的第 {days} 天，纪念日快乐。'
    return f'在一起的第 {days} 天 · 距我们的纪念日还有 {remaining} 天'


def greeting(b, key, special):
    if special:
        return '又到了我们的小节日。最喜欢的，还是和你一起过的那些普通日子。'
    if b.alerts:
        return '今天最惦记的是你路上平不平安。不赶时间，先照顾好自己。'
    if key:
        try:
            response = requests.post('https://api.deepseek.com/chat/completions',
                headers={'Authorization': f'Bearer {key}'}, timeout=(3, 8), json={
                    'model': 'deepseek-flash', 'thinking': {'type': 'disabled'}, 'max_tokens': 100,
                    'messages': [
                        {'role': 'system', 'content': '给女朋友写一句自然的中文情话，像日常聊天，15到38字。'
                         '从季节或生活小细节写想念，不编造行程、共同经历或承诺。只写正文，不要称呼、'
                         '落款、天气判断、出行建议、温度、预警、数字、表情或格式。'},
                        {'role': 'user', 'content': f'{b.at.month}月，星期{"一二三四五六日"[b.at.weekday()]}，'
                         f'氛围：{b.scene}，体感：{"冷" if b.feels < 10 else "热" if b.feels > 27 else "温和"}。'},
                    ]})
            response.raise_for_status()
            text = response.json()['choices'][0]['message']['content']
            if isinstance(text, str):
                text = text.strip()
                if re.fullmatch(r'[一-鿿，。！？、；：…“”‘’～ ]{10,48}', text) and not re.search(
                        '预警|气温|天气|下雨|下雪|暴雨|出门|出行|穿衣|带伞|大大涵', text):
                    return text
        except (requests.RequestException, KeyError, IndexError, ValueError, TypeError):
            pass
        print('问候不可用，改用本地短笺')
    notes = [
        '想到你读这封信的样子，就觉得今天有件很值得期待的小事。',
        '要是今天碰到什么好玩的小事，留一件讲给我听好不好？',
        '想把今天的第一个拥抱折起来，夹在这封信里寄给你。',
        '有时候也没有什么特别的事，就是很想喊一声你的名字。',
        '你不用每天都很厉害，偶尔偷个懒也很可爱。',
        '喜欢听你讲那些细碎的小事，好像我也陪你过了一遍这一天。',
        '如果思念能写在信封上，今天这封大概要多贴几张邮票。',
        '等你有空，想听你说说今天吃到的第一口好吃的。',
    ]
    notes.append({'rain': '想和你挤在同一把伞下，把回家的路走得慢一点。',
                  'snow': '想把你的手揣进我口袋里，一起听脚底下的雪声。',
                  'mist': '把想你这件小事，写得比窗外的远山还清楚。',
                  'clear': '想和你分一块刚烤好的面包，酥酥的那半边给你。'}[b.scene])
    return notes[b.at.date().toordinal() % len(notes)]


def landscape(month, scene):
    season, ink, horizon, paper = SEASONS[month % 12 // 3]
    sky, sun = {'clear': (horizon, '#ffe1a6'), 'snow': ('#99b9d5', '#f1faff'),
                'rain': ('#6687a4', '#c8d7e5'), 'mist': ('#a8a5b5', '#f5e9d9')}[scene]
    layers = [f'radial-gradient(ellipse 71% 26% at 8% 114%,{ink} 99%,transparent 100%)',
              'radial-gradient(ellipse 74% 35% at 104% 111%,rgba(245,250,255,.23) 99%,transparent 100%)',
              'radial-gradient(ellipse 65% 27% at 67% 111%,rgba(225,233,255,.16) 99%,transparent 100%)']
    if scene == 'snow':
        layers.extend(f'radial-gradient(circle at {x}% {y}%,#fff 1px,transparent 2px)'
                      for x, y in [(55, 18), (72, 28), (62, 55), (94, 45), (77, 70), (90, 21)])
    if scene == 'rain':
        layers.append('repeating-linear-gradient(114deg,transparent 0 17px,rgba(230,246,255,.06) 18px 19px)')
    layers.extend([f'radial-gradient(circle at 82% 48%,{sun} 26px,rgba(255,255,255,.12) 27px 37px,transparent 38px)',
                   f'linear-gradient(113deg,{ink} 20%,{sky} 120%)'])
    return season, ink, paper, ','.join(layers)


def hour_table(hours, ink):
    if not hours:
        return '', ''
    # At most four columns, including the first remaining hour and the evening.
    points = [hours[round(i * (len(hours) - 1) / 3)] for i in range(4)] if len(hours) > 4 else hours
    cells, lines = [], []
    for p in points:
        pop = f'{p.pop}%' if p.pop is not None else '—'
        lines.append(f'{p.hour:02}时  {p.temp}°  {p.sky}  {pop}')
        cells.append(f'<td align="center" style="vertical-align:top;font-size:14px;line-height:1.6">'
                     f'{p.hour:02}时<div class="accent" style="color:{ink};font-weight:700;font-size:21px">'
                     f'{p.temp}°</div>{escape(p.sky)}<br>{pop}</td>')
    title = '今天接下来 · 气温与降水概率'
    return (title + '\n' + '\n'.join(lines), f'<b>{title}</b>'
            '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" '
            'style="table-layout:fixed;margin-top:12px"><tr>' + ''.join(cells) + '</tr></table>')


def compose(b: Brief, ann='', key=''):
    season, ink, paper, art = landscape(b.at.month, b.scene)
    when = f'{b.at.month}月{b.at.day}日  周{"一二三四五六日"[b.at.weekday()]}'
    together = anniversary(ann, b.at.date())
    note = greeting(b, key, '纪念日快乐' in together)
    hello = '早安' if b.at.hour < 12 else '下午好' if b.at.hour < 18 else '晚上好'
    title = f'{NAME}，{hello}'
    range_text = f'{b.low}° 至 {b.high}°'
    subject = f'{"【" + b.focus + "】" if b.alerts else NAME + "，" + b.focus}｜{b.place} {range_text} · {when}'
    preview = f'{b.focus} · 体感 {b.feels}°，{b.outfit}。'
    plain = [title, f'{when}  {b.place}', f'{b.observation} {b.temp}°，体感 {b.feels}°',
             f'今天 {b.sky}，{range_text}']
    cards = []

    def card(content, alert=False):
        color, bg, cls = ('#892e26', '#ffebe4', 'alert') if alert else ('#252d3b', '#fffefd', 'card')
        cards.append(f'<tr><td style="padding-top:12px"><div class="{cls}" style="background-color:{bg};'
                     f'color:{color};padding:19px 20px;border-radius:20px;font-size:16px;line-height:1.65">'
                     f'{content}</div></td></tr>')

    def section(label, lines, alert=False):
        plain.extend(['', label, *lines])
        heading = escape(label)
        paras = ''.join('<div style="margin-top:7px">' + escape(line).replace('\n', '<br>') + '</div>'
                        for line in lines if line)
        card(f'<b style="font-size:17px">{heading}</b>{paras}', alert)

    if b.alerts is None:
        section('官方预警暂时查不到', ['出门前请查看当地气象台的最新消息。'], True)
    for headline, body in b.alerts or []:
        section('官方预警 · ' + headline, [body], True)
    hero = f"""<tr><td style="padding-top:12px"><div style="background-color:{ink};background-image:{art};
        border-radius:24px;padding:22px 22px 39px;color:#ffffff;line-height:1.55">
        <div style="font-size:14px;letter-spacing:1px">{season}日来信　/　{when}　·　{escape(b.place)}</div>
        <div style="font-size:26px;font-weight:650;margin-top:18px">{title}</div>
        <div style="font-size:54px;font-weight:600;line-height:1.2;margin-top:5px">{b.temp}°<span
        style="font-size:16px;letter-spacing:0;font-weight:400">　体感 {b.feels}°</span></div>
        <div style="font-size:14px;margin:3px 0 9px">{escape(b.observation)}</div>
        <div style="font-size:16px;font-weight:600">{escape(b.sky)}　{range_text}</div></div></td></tr>"""
    cards.append(hero)
    if b.risks or b.outlook:
        section('出门前看一眼', [f'{name} · {action}' for name, action in b.risks] + b.outlook)
    section('今天这样穿', [b.outfit + '。', *b.layers, b.comparison])
    plain_hours, html_hours = hour_table(b.hours, ink)
    if html_hours:
        plain.extend(['', plain_hours])
        card(html_hours)
    extras = list(b.details)
    if b.alerts == []:
        extras.append(f'{b.at:%H:%M} 查询 · 暂无生效的官方预警')
    plain.extend(['', *extras])
    card('<div style="font-size:14px;line-height:1.9">' + '<br>'.join(map(escape, extras)) + '</div>')
    plain.extend(['', note, together])
    card(f'<div class="accent" style="color:{ink};font-family:Georgia,STSong,serif;font-size:18px;'
         f'line-height:1.8">{escape(note)}</div>' + (f'<div style="margin-top:12px;font-size:14px">'
         f'{escape(together)}</div>' if together else ''))
    credit = f'和风天气 · 北京时间 {b.at:%H:%M} 整理'
    plain.extend(['', credit, *b.credits])
    footer = '<br>'.join(escape(x) for x in [credit, *b.credits])
    html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="x-apple-disable-message-reformatting"><meta name="format-detection" content="telephone=no,date=no,address=no">
<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">
<style>:root{{color-scheme:light dark}} a[x-apple-data-detectors]{{color:inherit!important}}
@media (prefers-color-scheme:dark){{body,.paper{{background-color:#121923!important;color:#bbc8d9!important}}
.card{{background-color:#202b39!important;color:#eef1f6!important}}.accent{{color:#c6e4ef!important}}
.alert{{background-color:#512b2b!important;color:#ffe5da!important}}}}</style></head>
<body style="margin:0;padding:0;background-color:{paper};font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;-webkit-text-size-adjust:100%">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{escape(preview)}</div>
<div class="paper" style="background-color:{paper};color:#515e6e;padding:2px 12px 24px;overflow-wrap:anywhere">
<table role="presentation" align="center" width="100%" cellspacing="0" cellpadding="0" border="0"
style="max-width:520px;table-layout:fixed;margin:0 auto">{''.join(cards)}
<tr><td align="center" style="font-size:12px;line-height:1.7;padding:18px 8px 0;word-break:break-word">{footer}</td></tr>
</table></div></body></html>"""
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['Date'] = format_datetime(b.at)
    msg.set_content('\n'.join(plain), cte='base64')
    msg.add_alternative(html, subtype='html', cte='base64')
    return msg
