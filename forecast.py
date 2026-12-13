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
    alerts: list[str] | None
    credits: list[str]
    risks: list[tuple[str, str]]
    outlook: list[str]
    hours: list[Hour]
    tomorrow: str

    @property
    def focus(self):
        if self.alerts:
            return self.alerts[0]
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
    severity = {'minor': 1, 'moderate': 2, 'severe': 3, 'extreme': 4}
    colors = {'blue': '蓝色', 'yellow': '黄色', 'orange': '橙色', 'red': '红色'}
    rank = {color: i for i, color in enumerate(colors.values(), 1)}
    active = []
    for a in rows:
        if (a.get('id') in replaced or a.get('messageType', {}).get('code') == 'cancel'
                or a.get('urgency') == 'past'):
            continue
        expiry = a.get('expireTime')
        if expiry and datetime.fromisoformat(expiry) <= at:
            continue
        event = a['eventType']['name'].removesuffix('预警')
        color = colors.get((a.get('color') or {}).get('code'))
        if not color:
            match = re.search(r'(红色|橙色|黄色|蓝色)预警', a.get('headline') or '')
            color = match[1] if match else ''
        level = severity.get(a.get('severity'), rank.get(color, 0))
        label = f'{event.removesuffix(color)}{color}预警'
        active.append((level, rank.get(color, 0), label))
    return [a[2] for a in sorted(active, key=lambda a: a[:2], reverse=True)]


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
        label = '比昨天'
    else:
        base = {k: round(mean(r[k] for r in records)) for k in ('tmin', 'tmax')}
        label = '比近一周预报均值'
    dl, dh = low - base['tmin'], high - base['tmax']
    # Emphasize the colder morning when only the daily low drops sharply.
    use_low = dl <= -3 and dl < dh
    shift = dl if use_low else dh
    change = ('升' if shift > 0 else '降') + f' {abs(shift)}°' if shift else '持平'
    text = f'{label} · {"最低" if use_low else "最高"}温{change}' if shift else ''
    return text, shift


def wardrobe(feels, high, low, shift, wind, scene, hours):
    choices = [(28, '透气短袖 + 薄棉裤'), (22, '短袖 + 薄长裤，带件开衫'),
               (16, '长袖 + 薄夹克 + 长裤'), (10, '针织衫 + 风衣 + 长裤'),
               (3, '毛衣 + 短羽绒服 + 厚长裤'), (-5, '羊毛衫 + 羽绒服 + 加绒裤')]
    outfit = next((text for threshold, text in choices if feels >= threshold),
                  '保暖内衣 + 长羽绒服 + 加绒裤')
    extras = []
    if scene == 'snow':
        extras.append('穿防水防滑鞋')
    elif scene == 'rain':
        extras.append('带雨衣' if wind >= 5 else '带伞')
    if shift <= -3 and feels < 12:
        extras.append('加条围巾')
    elif feels <= -5:
        extras.append('戴手套和帽子')
    elif shift <= -3 and feels < 22:
        extras.append('备一件防风外套')
    elif wind >= 5 and feels < 22:
        extras.append('外层要挡风')
    elif (shift >= 4 or high - low >= 10) and feels < 22:
        extras.append('外层选开襟款')
    evening = [p.temp for p in hours if 18 <= p.hour <= 21]
    if evening and min(evening) <= high - 7 and min(evening) < 22:
        extras.append(f'傍晚 {min(evening)}°，留件外套')
    return outfit, extras[:2]


def watch(text, wind, high, low, uv, shift, wet):
    risks = []
    for pattern, action in [
        ('台风|龙卷风', '尽量留在室内，留意应急通知'),
        ('特大暴雨|大暴雨|暴雨|大雨', '避开积水和下穿通道'),
        ('雷暴|雷阵雨|雷电|雷雨|冰雹', '到室内避雨，不在树下停留'),
        ('冻雨|道路结冰|暴雪|大雪', '当心结冰，少走桥面'),
        ('沙尘暴|扬沙|浮尘|霾', '减少户外停留'),
        ('浓雾|大雾|雾', '能见度低，路上慢一点'),
    ]:
        event = next((word for word in pattern.split('|') if word in text), None)
        if event:
            risks.append((event, action))
    if wind >= 6:
        risks.append((f'大风可达 {wind} 级', '避开广告牌，尽量别骑车'))
    if high >= 35:
        risks.append((f'高温 {high}°', '避开午后暴晒，带好水'))
    if low <= -10:
        risks.append((f'严寒 {low}°', '护好耳朵，少在户外等车'))
    if uv >= 6 and high < 35:
        risks.append((f'紫外线强 UV {uv}', '涂好防晒，带遮阳帽'))
    if not risks:
        if '雪' in text:
            risks.append(('有雪', '台阶易滑，慢点走'))
        elif '雨' in text or wet:
            risks.append(('可能有降水', ''))
        elif shift <= -6:
            risks.append((f'降温 {abs(shift)}°', ''))
    return risks


def summarize(at, place, now, daily, hourly, warnings, history, minute=''):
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
    if wet:
        spans = wet.split('、')
        outlook.append('降水 ' + '、'.join(spans[:2]) + (' 等时段' if len(spans) > 2 else ''))
    elif minute and not re.search('无降|没有降|不会有降', minute):
        outlook.append(f'两小时内 · {minute}')
    tomorrow = days.get((at.date() + DAY).isoformat())
    next_day = ''
    if tomorrow:
        next_day = f'明天 · {tomorrow["textDay"]} {tomorrow["tempMin"]}°–{tomorrow["tempMax"]}°'
    obs = datetime.fromisoformat(now['obsTime']).astimezone(BJ)
    stamp = obs.strftime('%H:%M' if obs.date() == at.date() else '%m/%d %H:%M')
    credits = (warnings or {}).get('metadata', {}).get('attributions', [])
    return Brief(at, place, f'{stamp} {now["text"]}', int(now['temp']), feels,
                 low, high, sky, scene, outfit, layers, comparison, active_alerts(warnings, at),
                 credits, risks, outlook, hours, next_day)
