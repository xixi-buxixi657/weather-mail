"""Turn QWeather city forecasts into a dated, local briefing. No I/O."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from statistics import mean

BJ = timezone(timedelta(hours=8))
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Hour:
    hour: int
    temp: int
    sky: str
    pop: int | None
    wind: int


@dataclass(frozen=True)
class Brief:
    at: datetime
    place: str
    observation: str
    temp: int
    feels: int
    low: int
    high: int
    sky: str
    scene: str
    outfit: str
    layers: list[str]
    comparison: str
    alerts: list[tuple[str, str]] | None
    credits: list[str]
    risks: list[tuple[str, str]]
    outlook: list[str]
    hours: list[Hour]
    details: list[str]

    @property
    def focus(self):
        if self.alerts:
            return self.alerts[0][0]
        if self.risks:
            return self.risks[0][0]
        return self.sky


def wind_level(value):
    return max(map(int, re.findall(r"[0-9]+", str(value))), default=0)


def today_hours(rows, at):
    points = {}
    for row in rows:
        try:
            stamp = datetime.fromisoformat(row['fxTime']).astimezone(BJ)
            if stamp.date() != at.date() or stamp < at:
                continue
            pop = row.get('pop')
            points[stamp.hour] = Hour(stamp.hour, int(row['temp']), row['text'],
                                      int(pop) if pop not in (None, '') else None,
                                      wind_level(row.get('windScale')))
        except (KeyError, ValueError, TypeError):
            continue
    return sorted(points.values(), key=lambda p: p.hour)


def precipitation(hours):
    wet = [p.hour for p in hours if re.search('雨|雪|冰雹', p.sky) or (p.pop or 0) >= 40]
    spans = []
    for hour in wet:
        if spans and hour == spans[-1][1] + 1:
            spans[-1][1] = hour
        else:
            spans.append([hour, hour])
    return '、'.join(f'{a:02}时' if a == b else f'{a:02}–{b:02}时' for a, b in spans)


def active_alerts(payload, at):
    if payload is None:
        return None
    rows = payload.get('alerts')
    if not isinstance(rows, list):
        return [] if payload.get('metadata', {}).get('zeroResult') is True else None
    replaced = {old for a in rows for old in a.get('messageType', {}).get('supersedes', [])}
    levels = {'minor': 1, 'moderate': 2, 'severe': 3, 'extreme': 4}
    active = []
    for a in sorted(rows, key=lambda a: levels.get(a.get('severity'), 0), reverse=True):
        if (a.get('id') in replaced or a.get('messageType', {}).get('code') == 'cancel'
                or a.get('urgency') == 'past'):
            continue
        expiry = a.get('expireTime')
        if expiry and datetime.fromisoformat(expiry) <= at:
            continue
        event = a['eventType']['name'].removesuffix('预警')
        headline = a.get('headline') or f'{event}预警'
        body = [a.get('description'), a.get('instruction')]
        if expiry:
            body.append(datetime.fromisoformat(expiry).astimezone(BJ).strftime('有效至 %m月%d日 %H:%M'))
        active.append((headline, '\n'.join(x for x in body if x and x != headline)))
    return active


def compare(history, date, low, high):
    records = []
    yesterday = None
    for i in range(1, 8):
        row = history.get((date - DAY * i).isoformat())
        if isinstance(row, dict) and all(isinstance(row.get(k), int) for k in ('tmin', 'tmax')):
            records.append(row)
            if i == 1:
                yesterday = row
    if not records:
        return '', 0
    # Compare like with like: these are saved forecasts, not station observations.
    if yesterday:
        base = yesterday
        label = '昨天的预报'
    else:
        base = {k: round(mean(r[k] for r in records)) for k in ('tmin', 'tmax')}
        label = f'近一周有记录的 {len(records)} 天预报均值'
    dl, dh = low - base['tmin'], high - base['tmax']

    def change(d):
        return ('升' if d > 0 else '降') + f' {abs(d)}°' if d else '持平'

    text = f'和{label}相比，最低温{change(dl)}，最高温{change(dh)}。'
    if yesterday and len(records) >= 3:
        avg = mean(r['tmax'] for r in records)
        if abs(high - avg) >= 4:
            text += f'最高温比过去 {len(records)} 个记录日的平均值{"高" if high > avg else "低"} {round(abs(high - avg))}°。'
    # A cold morning matters even if the afternoon will warm up.
    return text, min(dl, dh) if min(dl, dh) <= -3 else dh


def wardrobe(feels, high, low, shift, wind, scene, hours):
    choices = [
        (28, '透气短袖、薄棉裤或裙子，配轻便的鞋'),
        (22, '短袖配薄长裤，包里放件薄开衫'),
        (16, '长袖打底、薄夹克和长裤'),
        (10, '棉质打底、针织衫，外搭风衣和长裤'),
        (3, '毛衣配短款羽绒服，穿厚长裤和袜子'),
        (-5, '保暖内衣、羊毛衫和羽绒服，配加绒裤'),
    ]
    outfit = next((text for threshold, text in choices if feels >= threshold),
                  '保暖内衣、厚毛衣和长羽绒服，配加绒裤、帽子和手套')
    layers = []
    if shift <= -3:
        layers.append('这次降温明显，围巾也戴上，护好脖子。' if feels < 12 else
                      '这次降温明显，回程多备一件能挡风的外套。' if feels < 24 else
                      '降温后体感仍热，不必加厚，带件薄衫进空调房就好。')
    elif shift >= 4:
        layers.append('白天回暖，外层选开襟的，热了方便脱。' if feels < 22 else
                      '白天升温明显，贴身这层换成轻薄透气的。')
    noon = [p.temp for p in hours if 11 <= p.hour <= 15]
    evening = [p.temp for p in hours if 18 <= p.hour <= 21]
    if noon and max(noon) >= feels + 7 and max(noon) >= 16 and feels < 22:
        layers.append(f'午间能到 {max(noon)}°，里面穿件能单穿的打底，热了把外套收起来。')
    if evening and min(evening) <= high - 7 and min(evening) < 22:
        layers.append(f'傍晚最低 {min(evening)}°，回程前记得穿好外套。')
    elif high - low >= 10 and (not noon or max(noon) < 16):
        layers.append(f'昼夜差 {high - low}°，早晚留一层，别只看最高温。')
    if wind >= 5:
        layers.append('外层选带拉链的防风款，袖口也收紧。')
    if scene == 'snow':
        layers.append('鞋换成防水、深纹底的，走到结冰的地方慢一点。')
    elif scene == 'rain':
        layers.append('选防水鞋和带帽雨衣。' if wind >= 5 else '折叠伞放进包里，鞋子选不怕湿的。')
    return outfit, layers


def watch(text, wind, high, low, uv, shift, wet):
    risks = []
    for pattern, action in [
        ('台风|龙卷风', '减少外出，留意当地应急通知。'),
        ('特大暴雨|大暴雨|暴雨|大雨', '避开低洼积水和下穿通道，别冒险涉水。'),
        ('雷暴|雷阵雨|雷电|雷雨|冰雹', '尽快进室内，别在空旷处或树下停留。'),
        ('冻雨|道路结冰|暴雪|大雪', '路面可能结冰，给路上多留些时间。'),
        ('沙尘暴|扬沙|浮尘|霾', '减少户外停留，出门做好防护。'),
        ('浓雾|大雾|雾', '能见度可能偏低，过马路多看一眼。'),
    ]:
        event = next((word for word in pattern.split('|') if word in text), None)
        if event:
            risks.append((event, action))
    if wind >= 6:
        risks.append((f'大风可达 {wind} 级', '尽量别骑车，绕开广告牌和临时搭建物。'))
    if high >= 35:
        risks.append((f'高温 {high}°', '避开午后暴晒，水杯放在手边。'))
    if low <= -10:
        risks.append((f'严寒 {low}°', '缩短在室外等车的时间，护好耳朵和手。'))
    if shift <= -6:
        risks.append((f'降温 {abs(shift)}°', '别照搬前几天的穿法。'))
    if uv >= 6:
        risks.append((f'紫外线强 UV {uv}', '出门前涂防晒，带上遮阳帽。'))
    if '雪' in text and '大雪' not in text and '暴雪' not in text:
        risks.append(('雨夹雪' if '雨夹雪' in text else '有雪', '台阶和桥面容易打滑。'))
    elif not risks and ('雨' in text or wet):
        risks.append(('可能有降水', '出门前再看一眼短时预报。'))
    return risks


def summarize(at, place, now, daily, hourly, warnings, history, minute='', indices=()):
    days = {d['fxDate']: d for d in daily}
    today = days.get(at.date().isoformat())
    if not today:
        raise ValueError('缺少北京时间当天预报，不使用其他日期代替')
    hours = today_hours(hourly, at)
    high, low, feels = int(today['tempMax']), int(today['tempMin']), int(now['feelsLike'])
    uv = int(today.get('uvIndex') or 0)
    sky = today['textDay']
    night = today.get('textNight')
    if night and night != sky:
        sky += f'，夜间{night}'
    text = ' '.join([now['text'], sky, *(p.sky for p in hours)])
    wind = max(wind_level(now['windScale']), wind_level(today.get('windScaleDay')),
               wind_level(today.get('windScaleNight')), *(p.wind for p in hours))
    wet = precipitation(hours)
    if '雪' in text or '冻雨' in text:
        scene = 'snow'
    elif '雨' in text or wet or re.search('雷暴|冰雹', text):
        scene = 'rain'
    elif re.search('阴|雾|霾|沙|尘', sky):
        scene = 'mist'
    else:
        scene = 'clear'
    comparison, shift = compare(history, at.date(), low, high)
    outfit, layers = wardrobe(feels, high, low, shift, wind, scene, hours)
    risks = watch(text, wind, high, low, uv, shift, wet)
    outlook = []
    if minute:
        outlook.append(f'未来两小时 · {minute}')
    if wet:
        outlook.append(f'今天留意降水 · {wet}')
    details = [f'{now["windDir"]} {now["windScale"]} 级   ·   湿度 {now["humidity"]}%   ·   UV {today.get("uvIndex") or "—"}']
    sun = '   ·   '.join(f'{label} {today[key]}' for key, label in
                        [('sunrise', '日出'), ('sunset', '日落'), ('moonrise', '月出')] if today.get(key))
    if sun:
        details.append(sun)
    for item in indices:
        if item['type'] == '9' and item.get('date') == today['fxDate']:
            details.append(f'感冒指数 · {item["category"]}，{item["text"]}')
    tomorrow = days.get((at.date() + DAY).isoformat())
    if tomorrow:
        details.append(f'明天 · {tomorrow["textDay"]}，{tomorrow["tempMin"]}° 至 {tomorrow["tempMax"]}°')
    obs = datetime.fromisoformat(now['obsTime']).astimezone(BJ)
    stamp = obs.strftime('%H:%M' if obs.date() == at.date() else '%m/%d %H:%M')
    credits = (warnings or {}).get('metadata', {}).get('attributions', [])
    return Brief(at, place, f'{stamp} 实况 · {now["text"]}', int(now['temp']), feels,
                 low, high, sky, scene, outfit, layers, comparison, active_alerts(warnings, at),
                 credits, risks, outlook, hours, details)
