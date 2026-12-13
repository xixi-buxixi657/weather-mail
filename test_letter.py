from datetime import date, datetime
from email import policy
from email.parser import BytesParser
import unittest
from unittest.mock import patch
import os

from weather_mail import send_mail

import requests

from forecast import BJ, active_alerts, summarize
from letter import anniversary, compose, greeting

AT = datetime(2026, 12, 13, 7, 15, tzinfo=BJ)
NOW = dict(text='多云', temp='-3', feelsLike='-6', windDir='北风', windScale='3',
           humidity='52', obsTime='2026-12-13T07:10+08:00')
TODAY = dict(fxDate='2026-12-13', tempMax='2', tempMin='-6', textDay='多云', textNight='小雪',
             windScaleDay='3-4', uvIndex='2', sunrise='07:04', sunset='16:35')
TOMORROW = dict(fxDate='2026-12-14', tempMax='3', tempMin='-2', textDay='阴')


def hour(h, sky='晴', pop='0', day=13, temp='2'):
    return dict(fxTime=f'2026-12-{day}T{h:02}:00+08:00', text=sky, temp=temp, pop=pop)


def brief(**changes):
    inputs = dict(at=AT, place='海边小城', now=NOW, daily=[TODAY, TOMORROW], hourly=[],
                  warnings={'alerts': []}, history={})
    return summarize(**(inputs | changes))


def parts(msg):
    parsed = BytesParser(policy=policy.default).parsebytes(msg.as_bytes())
    return [p.get_content() for p in parsed.iter_parts()]


class LetterTests(unittest.TestCase):
    def test_cross_midnight_and_disjoint_showers(self):
        rows = [hour(1, '暴雨', day=14), hour(11, '小雨'), hour(8, '小雨'), hour(10, pop='70'),
                hour(7, '暴雪'), hour(16, pop=''), hour(17, '小雨')]
        b = brief(hourly=rows)
        self.assertEqual(b.outlook, ['降水 08时、10–11时 等时段'])
        for part in parts(compose(b)):
            self.assertNotIn('暴雨', part)
            self.assertNotIn('暴雪', part)
            self.assertEqual(part.count('明天 ·'), 1)

    def test_forecast_must_match_local_date(self):
        with self.assertRaises(ValueError):
            brief(daily=[TOMORROW])
        b = brief(daily=[TOMORROW, TODAY], hourly=[dict(hour(8), fxTime='2026-12-13T00:00Z')])
        self.assertEqual(b.hours[0].hour, 8)
        self.assertEqual(b.low, -6)

    def test_history_changes_layers_not_just_label(self):
        history = {'2026-12-12': {'tmax': 7, 'tmin': -1}, '2026-12-13': {'tmax': 99, 'tmin': 88}}
        cold = brief(history=history)
        self.assertIn('围巾', ''.join(cold.layers))
        self.assertNotIn('围巾', ''.join(brief().layers))
        self.assertIn('最高温降 5°', cold.comparison)
        self.assertIn('长羽绒服', cold.outfit)
        self.assertIn('防水', ''.join(cold.layers))
        self.assertFalse(brief(history={'2026-12-01': history['2026-12-12']}).comparison)
        self.assertIn('均值', brief(history={'2026-12-10': history['2026-12-12']}).comparison)

    def test_evening_rain_and_dangerous_heat_without_official_alert(self):
        b = brief(daily=[dict(TODAY, textNight='雷阵雨', tempMax='36', windScaleNight='5-7')],
                  now=dict(NOW, feelsLike='29'))
        self.assertIn('短袖', b.outfit)
        self.assertIn('雨衣', ''.join(b.layers))
        self.assertNotIn('预警', compose(b)['Subject'])
        for part in parts(compose(b)):
            self.assertIn('雷阵雨', part)
            self.assertIn('雨衣', part)
            self.assertIn('高温', part)
            self.assertIn('大风可达 7 级', part)
            self.assertNotIn('官方预警', part)

    def test_cancelled_expired_and_ranked_alerts(self):
        def alert(name, **kw):
            return dict(id=name, eventType={'name': name}, **kw)
        rows = [alert('大风', severity='minor'), alert('暴雨', severity='extreme', instruction='避开积水'),
                alert('大雾'), alert('解除', messageType={'code': 'cancel', 'supersedes': ['大雾']}),
                alert('冰雹', expireTime='2026-12-12T23:00Z')]
        b = brief(warnings={'alerts': rows})
        self.assertEqual(b.alerts, ['暴雨预警', '大风预警'])
        self.assertIn('暴雨预警', compose(b)['Subject'])
        for part in parts(compose(b)):
            self.assertIn('避开积水', part)
            self.assertNotIn('大雾', part)
            self.assertIn('另 1 条', part)
            self.assertNotIn('大风预警', part)
        self.assertEqual(active_alerts({'metadata': {'zeroResult': True}}, AT), [])

    def test_compact_alert_in_both_formats(self):
        rows = [{'id': str(i), 'eventType': {'name': event}, 'color': {'code': color},
                 'description': '官方全文' * 500, 'instruction': '长篇指引' * 100}
                for i, (event, color) in enumerate([('大风', 'blue'), ('暴雨', 'red'), ('雷电', 'yellow')])]
        msg = compose(brief(warnings={'alerts': rows}))
        self.assertIn('暴雨红色预警', msg['Subject'])
        for part in parts(msg):
            self.assertIn('暴雨红色预警 · 另 2 条', part)
            self.assertIn('避开积水', part)
            self.assertIn('https://www.nmc.cn/publish/alarm.html', part)
            self.assertNotIn('官方全文', part)
            self.assertNotIn('长篇指引', part)
            self.assertNotIn('雷电黄色预警', part)

    def test_no_false_all_clear_or_html_injection(self):
        for part in parts(compose(brief(warnings=None, place='海岸<script>'))):
            self.assertIn('预警暂时查不到', part)
            self.assertNotIn('暂无生效', part)
        plain, html = parts(compose(brief(place='海岸<script>')))
        self.assertIn('大大涵', plain)
        self.assertIn('海岸&lt;script&gt;', html)
        self.assertNotIn('<script>', html)

    @patch.dict(os.environ, SMTP_USER='from@example.org', SMTP_PASS='test',
                MAIL_TO='a@example.org,b@example.org,c@example.org,a@example.org')
    @patch('weather_mail.smtplib.SMTP_SSL')
    def test_each_copy_names_the_right_people(self, smtp):
        copies = []

        def capture(msg, from_addr, to_addrs):
            decoded = BytesParser(policy=policy.default).parsebytes(msg.as_bytes())
            copies.append((decoded, to_addrs))

        smtp.return_value.__enter__.return_value.send_message.side_effect = capture
        send_mail(compose(brief(at=AT.replace(hour=19))))
        self.assertEqual([to for _, to in copies], [[f'{letter}@example.org'] for letter in 'abc'])
        for msg, recipients in copies:
            self.assertEqual(msg['From'].addresses[0].display_name, '大大涵')
            self.assertEqual([a.display_name for a in msg['To'].addresses], ['小宝'])
            self.assertEqual(msg['To'].addresses[0].addr_spec, recipients[0])
            self.assertTrue(msg['Subject'].startswith('小宝，'))
            plain, html = parts(msg)
            self.assertIn('opacity:0">小宝，晚上好。', html)
            for text in (plain, html):
                self.assertIn('小宝，晚上好', text)
                self.assertIn('—— 大大涵', text)
                self.assertNotIn('大大涵，晚上好', text)

    def test_anniversary_in_non_leap_year(self):
        self.assertIn('纪念日快乐', anniversary('2024-02-29', date(2026, 2, 28)))
        self.assertIn('离纪念日 1 天', anniversary('2024-02-29', date(2028, 2, 28)))
        self.assertEqual(anniversary('not-a-date', AT.date()), '')

    @patch('letter.requests.post')
    def test_only_valid_greetings_survive(self, post):
        b = brief()
        local = greeting(b, '', False)
        post.side_effect = requests.Timeout()
        self.assertEqual(greeting(b, 'test', False), local)
        post.side_effect = None
        for response in ['<b>我是天气预警</b>', '今天不会下雨，出门不用带伞。', '想把这份柔软的好心情分给你一半。']:
            post.return_value.json.return_value = {'choices': [{'message': {'content': response}}]}
            self.assertEqual(greeting(b, 'test', False), response if response.startswith('想') else local)
