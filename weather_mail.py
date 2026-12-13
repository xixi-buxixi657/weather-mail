"""Daily letter: QWeather → forecast → MIME → SMTP → saved forecast."""
import argparse
from datetime import datetime
from email.utils import formataddr, make_msgid
import json
import os
from pathlib import Path
import re
import smtplib
import ssl
import time

import requests

from forecast import BJ, DAY, summarize
from letter import RECIPIENT, SENDER, compose

HISTORY = Path('yesterday.json')


def env(name, default=''):
    return os.getenv(name, '').strip() or default


def parse_location(raw):
    match = re.fullmatch(r'(-?\d+(?:\.\d+)?)\s*[,，]\s*(-?\d+(?:\.\d+)?)', raw)
    if not match:
        raise SystemExit('LOCATION 格式应为 经度,纬度')
    lon, lat = map(float, match.groups())
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        raise SystemExit('LOCATION 超出经纬度范围')
    return f'{lon:.2f},{lat:.2f}'


def load_history():
    try:
        data = json.loads(HISTORY.read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_today(history, b):
    date = b.at.date()
    history[date.isoformat()] = {'tmax': b.high, 'tmin': b.low}
    dates = [(date - DAY * i).isoformat() for i in reversed(range(7))]
    data = {key: history[key] for key in dates if key in history}
    HISTORY.write_text(json.dumps(data, indent=2), encoding='utf-8')


def fetch(session, host, label, path, params, field=None, *, optional=False):
    # Do not include request URLs, responses or coordinates in public Actions logs.
    for attempt in range(3):
        if attempt:
            time.sleep(2 ** attempt)
        try:
            r = session.get(f'https://{host}{path}', params=params, timeout=(4, 10), allow_redirects=False)
            if r.status_code != 200:
                error = f'HTTP {r.status_code}'
                if r.status_code < 500 and r.status_code != 429:
                    break
                continue
            data = r.json()
            if not field:
                return data
            if data.get('code') == '200':
                return data[field]
            error = '接口未返回成功状态'
        except (requests.RequestException, ValueError, KeyError) as exc:
            error = type(exc).__name__
    if optional:
        print(f'{label}不可用：{error}')
        return None
    raise SystemExit(f'{label}获取失败：{error}')


def fetch_brief(history):
    coords = parse_location(env('LOCATION'))
    lon, lat = coords.split(',')
    host = env('QWEATHER_HOST').removeprefix('https://').rstrip('/')
    with requests.Session() as client:
        client.headers['X-QW-Api-Key'] = env('QWEATHER_KEY')
        locations = fetch(client, host, '地点', '/geo/v2/city/lookup',
                          {'location': coords, 'number': 1}, 'location')
        if not locations:
            raise SystemExit('坐标未匹配到城市')
        loc = locations[0]
        place = env('LOCATION_NAME') or ' '.join(dict.fromkeys([loc['adm2'], loc['name']]))
        city = {'location': loc['id']}
        now = fetch(client, host, '实况', '/v7/weather/now', city, 'now')
        daily = fetch(client, host, '日预报', '/v7/weather/3d', city, 'daily')
        hourly = fetch(client, host, '小时预报', '/v7/weather/24h', city, 'hourly', optional=True)
        minute = fetch(client, host, '分钟降水', '/v7/minutely/5m', {'location': coords},
                       'summary', optional=True)
        warnings = fetch(client, host, '预警', f'/weatheralert/v1/current/{lat}/{lon}',
                         {'localTime': 'true', 'lang': 'zh'}, optional=True)
    return summarize(datetime.now(BJ), place, now, daily, hourly or [], warnings, history,
                     minute or '')


def send_mail(msg):
    sender = env('SMTP_USER')
    recipients = [address.strip() for address in env('MAIL_TO').split(',') if address.strip()]
    if not recipients:
        raise SystemExit('MAIL_TO 没有有效收件人')
    msg['From'] = formataddr((SENDER, sender))
    with smtplib.SMTP_SSL(env('SMTP_HOST', 'smtp.163.com'), int(env('SMTP_PORT', '465')),
                          timeout=30, context=ssl.create_default_context()) as smtp:
        smtp.login(sender, env('SMTP_PASS'))
        refused = 0
        for address in dict.fromkeys(recipients):
            # Each recipient sees only their own address in the delivered message.
            del msg['To'], msg['Message-ID']
            msg['To'] = formataddr((RECIPIENT, address))
            msg['Message-ID'] = make_msgid(domain=sender.rsplit('@', 1)[-1])
            try:
                smtp.send_message(msg, from_addr=sender, to_addrs=[address])
            except smtplib.SMTPRecipientsRefused:
                refused += 1
        if refused:
            raise SystemExit(f'{refused} 个地址被拒收，请检查邮箱设置，勿重复群发')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true', help='获取天气并组装邮件，不发送、不写历史')
    args = parser.parse_args()
    required = ['QWEATHER_KEY', 'QWEATHER_HOST', 'LOCATION']
    if not args.dry_run:
        required.extend(['SMTP_USER', 'SMTP_PASS', 'MAIL_TO'])
    missing = [name for name in required if not env(name)]
    if missing:
        raise SystemExit('缺少 Secret：' + ', '.join(missing))
    history = load_history()
    brief = fetch_brief(history)
    msg = compose(brief, env('ANNIVERSARY'), env('DEEPSEEK_API_KEY'))
    if args.dry_run:
        msg.as_bytes()
        print('天气信已生成，未发信、未写入历史')
        return
    send_mail(msg)
    save_today(history, brief)
    print('天气信已发送，预报已保存')


if __name__ == '__main__':
    main()
