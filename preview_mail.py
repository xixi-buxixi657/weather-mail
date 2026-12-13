"""Offline WebKit photo album. Install requests, playwright and playwright install webkit.
Run: python preview_mail.py. Only writes into mail-postcards/ next to this file.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from email import policy
from email.parser import BytesParser
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright

from forecast import BJ, DAY, summarize
from letter import RECIPIENT, SENDER, compose

OUT = Path(__file__).resolve().parent / 'mail-postcards'
MODES = {'light': '浅色', 'dark': '深色'}
GROUPS = ('春天', '夏天', '秋天', '冬天', '极端天气', '预警状态', '特殊日子与数据缺失')


@dataclass(frozen=True)
class Case:
    name: str
    date: str
    day: str
    night: str
    low: int
    high: int
    temp: int
    feels: int
    wind: int = 3
    uv: int = 3
    change: int = 0
    wet: tuple = ()
    start: str = '07:15'
    place: str = '海边小城'
    anniversary: str = '2024-05-20'
    warning: str = ''
    missing: str = ''
    now: str = ''


CASES = (
    Case('春晴 · 午暖晚凉', '04-08', '晴', '晴', 8, 23, 11, 10, uv=5, change=5),
    Case('春雨 · 分段阵雨', '04-15', '阵雨', '多云', 10, 17, 12, 11, wet=(8, 9, 16, 17)),
    Case('春雾 · 低能见度', '03-19', '大雾', '阴', 6, 14, 8, 7),
    Case('初春 · 雨夹雪', '03-03', '雨夹雪', '阴', -2, 4, 0, -3, change=-4, wet=(9, 10, 11)),
    Case('盛夏 · 晴热防晒', '07-08', '晴', '晴', 24, 33, 27, 29, uv=9),
    Case('夏雨 · 午后雷阵雨', '07-21', '雷阵雨', '多云', 22, 31, 25, 26, wet=(14, 15, 16), now='晴'),
    Case('夏阴 · 闷热无雨', '08-02', '阴', '多云', 24, 29, 26, 28),
    Case('高原 · 六月飞雪', '06-04', '小雪', '多云', -4, 5, -1, -5, wet=(8, 9), place='雪山垭口'),
    Case('秋晴 · 昼夜温差', '10-09', '晴', '晴', 6, 24, 9, 8, uv=5),
    Case('秋雨 · 大风降温', '10-16', '中雨', '小雨', 7, 13, 10, 6, 6, change=-8, wet=(8, 9, 10, 18, 19)),
    Case('秋霾 · 减少户外停留', '11-07', '霾', '阴', 4, 12, 6, 5),
    Case('深秋 · 夜间初雪', '11-23', '多云', '小雪', -3, 5, 1, -1, wet=(20, 21, 22)),
    Case('冬晴 · 严寒', '12-13', '晴', '晴', -16, -6, -13, -19, 5),
    Case('冬雨 · 湿冷', '12-22', '小雨', '阴', 3, 9, 5, 3, wet=(9, 10, 11)),
    Case('冬阴 · 北风', '01-12', '阴', '多云', -7, 1, -4, -9, 5),
    Case('冬雪 · 全天小雪', '02-02', '小雪', '小雪', -8, -2, -6, -9, wet=tuple(range(8, 23))),
    Case('酷暑 · 高温与强紫外线', '07-31', '晴', '晴', 29, 40, 32, 36, uv=11, change=5),
    Case('台风 · 特大暴雨', '08-27', '特大暴雨', '台风', 23, 27, 25, 24, 10, wet=tuple(range(8, 24))),
    Case('冻雨 · 道路结冰', '01-23', '冻雨', '小雪', -5, 1, -2, -6, wet=(8, 9, 10, 18)),
    Case('沙尘暴 · 大风', '03-26', '沙尘暴', '扬沙', 5, 17, 8, 3, 8, change=-7),
    Case('单条预警 · 暴雪', '01-17', '暴雪', '大雪', -13, -4, -10, -15, 6,
         wet=tuple(range(8, 18)), warning='snow'),
    Case('多条预警 · 红色优先', '06-25', '暴雨', '雷阵雨', 20, 26, 21, 22, 7,
         wet=(8, 9, 10, 11, 12, 18, 19), warning='multi'),
    Case('预警已解除 · 不再置顶', '08-18', '多云', '晴', 21, 28, 23, 24, warning='cancel'),
    Case('预警查询失败 · 提醒核实', '09-09', '大雨', '阴', 15, 21, 17, 16, wet=(12, 13), warning='offline'),
    Case('纪念日 · 专属短笺', '05-20', '晴', '多云', 15, 25, 18, 18),
    Case('首次发送 · 无历史与纪念日', '04-28', '多云', '晴', 12, 21, 14, 13, missing='history', anniversary=''),
    Case('午后 · 昨日缺失用周均', '10-27', '晴', '多云', 2, 13, 12, 11, start='14:10', change=-5,
         missing='yesterday', place='海边小城 · 大学校园东区'),
    Case('深夜 · 缺少小时预报', '12-31', '晴', '多云', -6, 1, -4, -7, start='23:45', missing='extra'),
)


def alerts(at, kind):
    if kind == 'offline':
        return None
    rows = []

    def issue(event, color, severity, advice):
        rows.append({'id': event, 'eventType': {'name': event}, 'severity': severity,
                     'headline': f'示例气象台发布{event}{color}预警信号',
                     'description': f'【演示数据】预计未来数小时有{event}天气，请注意防范。',
                     'instruction': advice, 'expireTime': (at + timedelta(hours=6)).isoformat()})

    if kind == 'snow':
        issue('暴雪', '橙色', 'severe', '路面积雪可能影响交通，请尽量减少不必要的出行。')
    if kind in ('multi', 'cancel'):
        issue('大风', '蓝色', 'minor', '户外远离临时搭建物。')
    if kind == 'multi':
        issue('暴雨', '红色', 'extreme', '1. 不要穿过积水路段。\n2. 留意本地交通和应急部门通知。')
        issue('雷电', '黄色', 'moderate', '雷电活动时请到安全的室内避雨。')
    if kind == 'cancel':
        rows.append({'messageType': {'code': 'cancel', 'supersedes': ['大风']}})
    return {'alerts': rows, 'metadata': {'attributions': ['演示数据 · 非实际天气预警'] if rows else []}}


def render_letter(c):
    at = datetime.fromisoformat(f'2026-{c.date}T{c.start}').replace(tzinfo=BJ)
    date = at.date()
    sun = [('07:02', '16:45'), ('05:48', '18:12'), ('04:46', '19:20'), ('06:12', '17:28')]
    sunrise, sunset = sun[date.month % 12 // 3]
    now = dict(obsTime=(at - timedelta(minutes=5)).isoformat(), text=c.now or (c.night if at.hour >= 19 else c.day),
               temp=c.temp, feelsLike=c.feels, windDir='北风' if c.temp < 15 else '南风', windScale=str(c.wind),
               humidity='86' if c.wet or c.day in ('大雾', '阴') else '48')
    today = dict(fxDate=date.isoformat(), textDay=c.day, textNight=c.night, tempMin=c.low, tempMax=c.high,
                 uvIndex=c.uv, windScaleDay=str(c.wind), sunrise=sunrise, sunset=sunset)
    days = [today, dict(fxDate=(date + DAY).isoformat(), textDay='多云', tempMin=c.low + 1, tempMax=c.high + 1)]
    history = {(date - i * DAY).isoformat(): dict(tmin=c.low - c.change, tmax=c.high - c.change)
               for i in range(1, 8) if not (i == 1 and c.missing == 'yesterday')}
    hours, minute = [], ''
    if c.missing != 'extra':
        for hour in range(at.hour + 1, 24):
            frac = (hour - at.hour) / max(1, 14 - at.hour) if hour <= 14 else (24 - hour) / 10
            temp = round(c.temp + frac * (c.high - c.temp)) if hour <= 14 else round(c.low + frac * (c.high - c.low))
            sky = c.day if hour < 18 else c.night
            if hour in c.wet:
                if not any(ch in sky for ch in '雨雪'):
                    sky = c.day
            elif c.wet and any(ch in sky for ch in '雨雪'):
                sky = '阴'
            hours.append(dict(fxTime=at.replace(hour=hour, minute=0).isoformat(), text=sky, temp=temp,
                              pop=85 if hour in c.wet else 0, windScale=str(c.wind)))
        minute = '可能有降水' if any(at.hour < h <= at.hour + 2 for h in c.wet) else '暂无降水'
    info = summarize(at, c.place, now, days, hours, alerts(at, c.warning),
                     {} if c.missing == 'history' else history, minute)
    # Decode exactly what a MIME client receives. No API key, SMTP or local history.
    msg = compose(info, ann=c.anniversary)
    decoded = BytesParser(policy=policy.default).parsebytes(msg.as_bytes())
    return str(decoded['Subject']), decoded.get_body(preferencelist=('html',)).get_content()


def album(items):
    cards = []
    for i, (title, subject) in enumerate(items, 1):
        if i % 4 == 1:
            g = i // 4
            cards.append(f'<h2 id="g{g}">{GROUPS[g]}</h2>')
        links = ''.join(f'<a href="{mode}/{i:02}.png" target="_blank">{label}原图'
                        f'<img src="thumb/{mode}-{i:02}.png" loading="lazy" alt="{title} {label}"></a>'
                        for mode, label in MODES.items())
        cards.append(f'<article><h3>{i:02}　{title}</h3><p>{escape(subject)}</p><div>{links}</div></article>')
    nav = ''.join(f'<a href="#g{i}">{name}</a>' for i, name in enumerate(GROUPS))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{SENDER}写给{RECIPIENT}的天气信 · 场景相册</title>
<style>
body{{margin:auto;max-width:1350px;padding:24px 3%;font:16px/1.6 system-ui,'Microsoft YaHei',sans-serif;color:#203552;background:#edf2f6}}
h1,h2,h3,p{{margin:0 0 10px}} h2{{grid-column:1/-1;margin:20px 0 0;scroll-margin-top:70px}}
nav{{display:flex;gap:18px;overflow:auto;white-space:nowrap;position:sticky;top:0;background:#edf2f6;padding:12px 0}}
a{{color:#285b76;text-decoration:none;font-weight:600}}a:hover{{text-decoration:underline}}
main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,535px),1fr));gap:20px}}
article{{background:white;border-radius:18px;padding:18px}}p{{color:#5c6978;font-size:14px}}
div{{display:grid;grid-template-columns:1fr 1fr;gap:10px;text-align:center;font-size:14px}}
img{{width:100%;display:block;border-radius:10px;margin-top:8px}}@media(max-width:520px){{h1{{font-size:23px}}article{{padding:10px}}}}
</style><h1>{SENDER}写给{RECIPIENT}的天气信 · 场景相册</h1>
<p>示例天气与日期 · WebKit 440 px · 每组左浅右深，点击查看 3 倍清晰度的完整邮件。预警仅供排版演示。</p>
<nav>{nav}</nav><main>{''.join(cards)}</main></html>"""


def main():
    for folder in (*MODES, 'thumb'):
        (OUT / folder).mkdir(parents=True, exist_ok=True)
    (OUT / '.gitignore').write_text('*' + chr(10), encoding='utf-8')
    items = []
    with sync_playwright() as p:
        browser = p.webkit.launch()
        page = browser.new_page(viewport={'width': 440, 'height': 320}, device_scale_factor=3,
                                is_mobile=True, offline=True)
        for i, case in enumerate(CASES, 1):
            subject, html = render_letter(case)
            items.append((case.name, subject))
            for mode in MODES:
                page.emulate_media(color_scheme=mode)
                page.set_content(html)
                if page.evaluate('document.documentElement.scrollWidth') > 440:
                    raise ValueError(f'{i}: {mode} 横向溢出')
                page.screenshot(path=OUT / mode / f'{i:02}.png', full_page=True)
                page.screenshot(path=OUT / 'thumb' / f'{mode}-{i:02}.png', full_page=True, scale='css')
        (OUT / 'index.html').write_text(album(items), encoding='utf-8')
        browser.close()
    print(f'{len(items)} scenarios, {len(items)*len(MODES)} full-resolution images: {OUT}')


if __name__ == '__main__':
    main()
