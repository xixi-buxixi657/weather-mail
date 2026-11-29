"""每日天气邮件：和风天气（按经纬度）→ HTML → SMTP"""
import os
import re
import sys
import time
import smtplib
from datetime import datetime, timedelta, timezone
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from html import escape

import requests


def env(name, default=""):
    # GitHub 里未设置的 Secret 会传入空字符串，所以用 or 取默认值
    return (os.environ.get(name) or default).strip()


SMTP_USER = env("SMTP_USER")
SMTP_PASS = env("SMTP_PASS")
SMTP_HOST = env("SMTP_HOST", "smtp.163.com")
SMTP_PORT = int(env("SMTP_PORT", "465"))
MAIL_TO = [a.strip() for a in env("MAIL_TO").split(",") if a.strip()]  # 多个收件人用英文逗号分隔

QWEATHER_KEY = env("QWEATHER_KEY")
QWEATHER_HOST = env("QWEATHER_HOST").removeprefix("https://").rstrip("/")
LOCATION = env("LOCATION")            # 经度,纬度，例如 116.36,39.96
LOCATION_NAME = env("LOCATION_NAME")  # 邮件里显示的地点名，可不填

BJ_TZ = timezone(timedelta(hours=8))  # GitHub 服务器用 UTC 时间，日期要按北京时间算


def parse_location(raw):
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*[,，]\s*(-?\d+(?:\.\d+)?)", raw)
    if not m:
        sys.exit("LOCATION 格式应为 经度,纬度，例如 116.36,39.96")
    lon, lat = float(m.group(1)), float(m.group(2))
    if not (-180 <= lon <= 180 and -90 <= lat <= 90):
        sys.exit("LOCATION 超出范围，请检查经度和纬度是否写反（经度在前）")
    return f"{lon:.2f},{lat:.2f}"  # 和风天气最多支持两位小数


# ==================== 和风天气 ====================
def qw_get(path, params):
    url = f"https://{QWEATHER_HOST}{path}"
    headers = {"X-QW-Api-Key": QWEATHER_KEY}
    last_err = ""
    for _ in range(3):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=10)
            data = r.json()
            if data.get("code") == "200":
                return data
            last_err = f"HTTP {r.status_code}：{r.text[:200]}"
        except (requests.RequestException, ValueError) as e:
            last_err = str(e)
        time.sleep(3)
    raise RuntimeError(f"请求 {path} 失败：{last_err}")


def optional(label, fn):
    # 穿衣指数和分钟级降水是附加内容，失败时跳过，不影响发信
    try:
        return fn()
    except (RuntimeError, KeyError, IndexError) as e:
        print(f"{label}获取失败，已跳过：{e}")
        return None


def fetch_weather(coords):
    loc = qw_get("/geo/v2/city/lookup", {"location": coords, "number": 1})["location"][0]
    loc_id = loc["id"]
    now = qw_get("/v7/weather/now", {"location": loc_id})["now"]
    today = qw_get("/v7/weather/3d", {"location": loc_id})["daily"][0]
    dress = optional("穿衣指数", lambda: qw_get(
        "/v7/indices/1d", {"location": loc_id, "type": "3"})["daily"][0])
    rain = optional("分钟级降水", lambda: qw_get(
        "/v7/minutely/5m", {"location": coords})["summary"])
    return loc, now, today, dress, rain


# ==================== 数据整理 ====================
def pick_emoji(code):
    c = int(code)
    if c == 100: return "☀️"
    if c == 150: return "🌙"
    if c in (101, 102, 103): return "⛅"
    if c in (104, 151, 152, 153): return "☁️"
    if c in (300, 301, 350, 351): return "🌦️"
    if 302 <= c <= 304: return "⛈️"
    if 300 <= c < 400: return "🌧️"
    if 400 <= c < 500: return "❄️"
    if 500 <= c < 600: return "🌫️"
    return "🌡️"


def fallback_outfit(feels):
    if feels >= 28: return "炎热", "短袖、短裤或裙装，选浅色透气的面料。"
    if feels >= 22: return "舒适", "薄长袖或 T 恤，在空调房里备一件薄开衫。"
    if feels >= 15: return "微凉", "卫衣、薄毛衣或夹克，适合叠穿。"
    if feels >= 8:  return "较冷", "厚毛衣、大衣或薄羽绒服，可以加一条围巾。"
    return "寒冷", "厚羽绒服加保暖内衣，手套和帽子也可以安排上。"


def build_info(loc, now, today, dress, rain):
    area = loc["name"] if loc["adm2"] == loc["name"] else f"{loc['adm2']} {loc['name']}"
    temp, feels = int(now["temp"]), int(now["feelsLike"])
    tmax, tmin = int(today["tempMax"]), int(today["tempMin"])
    uv = int(today["uvIndex"])

    if dress:
        outfit_title, outfit_text = f"穿衣指数：{dress['category']}", dress["text"]
    else:
        level, outfit_text = fallback_outfit(feels)
        outfit_title = f"体感{level}"

    alerts = []
    if rain:
        alerts.append(("🕐", "未来两小时", rain))
    sky = today["textDay"] + today["textNight"]
    if "雨" in sky:
        alerts.append(("☔", "降雨提醒", f"白天{today['textDay']}，夜间{today['textNight']}，出门记得带伞。"))
    if "雪" in sky:
        alerts.append(("❄️", "降雪提醒", "路面可能湿滑，穿防滑的鞋。"))
    if tmax - tmin >= 10:
        alerts.append(("🌡️", "温差提醒", f"今天温差 {tmax - tmin}°C，早晚记得加衣。"))
    if uv >= 6:
        alerts.append(("🕶️", "防晒提醒", f"紫外线指数 {uv}，注意涂防晒或戴墨镜。"))

    return {
        "place": LOCATION_NAME or area,
        "subplace": area if LOCATION_NAME else "",
        "area": area,
        "date": datetime.now(BJ_TZ).strftime("%Y年%m月%d日"),
        "icon": pick_emoji(now["icon"]),
        "text": now["text"],
        "temp": temp, "feels": feels, "tmax": tmax, "tmin": tmin,
        "humidity": now["humidity"],
        "wind": f"{now['windDir']} {now['windScale']}级",
        "uv": uv,
        "outfit_title": outfit_title, "outfit_text": outfit_text,
        "alerts": alerts,
    }


# ==================== 邮件内容 ====================
def build_html(i):
    e = {k: escape(str(v)) for k, v in i.items() if k != "alerts"}  # 外部数据统一转义
    alerts_html = "".join(
        f'<div style="margin-top:12px;font-size:14px;line-height:1.6;color:#475569;">'
        f'{icon} <b>{escape(title)}：</b>{escape(body)}</div>'
        for icon, title, body in i["alerts"]
    )
    subplace_html = (
        f'<div style="font-size:12px;font-weight:400;color:#E2E8F0;margin-top:2px;">{e["subplace"]}</div>'
        if e["subplace"] else ""
    )
    card = "background-color:#FFFFFF;border-radius:18px;padding:16px 8px;"
    return f"""<!DOCTYPE html>
<html><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="color-scheme" content="light dark">
</head>
<body style="margin:0;padding:0;background-color:#F2F4F8;font-family:-apple-system,BlinkMacSystemFont,'SF Pro Display','PingFang SC','HarmonyOS Sans SC',sans-serif;">
<table width="100%" border="0" cellspacing="0" cellpadding="0" style="background-color:#F2F4F8;padding:16px 12px;">
<tr><td align="center">
<table width="100%" border="0" cellspacing="0" cellpadding="0" style="max-width:440px;width:100%;">

  <tr><td style="background:linear-gradient(145deg,#2B5876 0%,#4E4376 100%);background-color:#3B4E76;border-radius:24px;padding:28px 24px;color:#FFFFFF;">
    <table width="100%" border="0" cellspacing="0" cellpadding="0">
      <tr>
        <td style="font-size:16px;font-weight:600;color:#FFFFFF;">📍 {e['place']}{subplace_html}</td>
        <td align="right" valign="top" style="font-size:13px;color:#E2E8F0;">{e['date']}</td>
      </tr>
      <tr><td colspan="2" align="center" style="padding:24px 0 8px 0;">
        <div style="font-size:56px;line-height:1;">{e['icon']}</div>
        <div style="font-size:68px;font-weight:700;line-height:1.1;margin-top:8px;color:#FFFFFF;">{e['temp']}°</div>
        <div style="font-size:18px;font-weight:500;color:#F1F5F9;margin-top:4px;">{e['text']}</div>
      </td></tr>
      <tr><td colspan="2" align="center" style="padding-top:16px;">
        <span style="background-color:rgba(255,255,255,0.18);border-radius:50px;padding:6px 16px;font-size:13px;color:#FFFFFF;display:inline-block;">
          最高 {e['tmax']}° &nbsp;|&nbsp; 最低 {e['tmin']}° &nbsp;|&nbsp; 体感 {e['feels']}°
        </span>
      </td></tr>
    </table>
  </td></tr>

  <tr><td height="14"></td></tr>

  <tr><td>
    <table width="100%" border="0" cellspacing="0" cellpadding="0"><tr>
      <td width="31%" align="center" style="{card}">
        <div style="font-size:20px;">💧</div>
        <div style="font-size:12px;color:#8A94A6;margin-top:4px;">湿度</div>
        <div style="font-size:16px;font-weight:700;color:#1E293B;margin-top:2px;">{e['humidity']}%</div>
      </td>
      <td width="3.5%"></td>
      <td width="31%" align="center" style="{card}">
        <div style="font-size:20px;">🌬️</div>
        <div style="font-size:12px;color:#8A94A6;margin-top:4px;">风力</div>
        <div style="font-size:15px;font-weight:700;color:#1E293B;margin-top:2px;">{e['wind']}</div>
      </td>
      <td width="3.5%"></td>
      <td width="31%" align="center" style="{card}">
        <div style="font-size:20px;">☀️</div>
        <div style="font-size:12px;color:#8A94A6;margin-top:4px;">紫外线</div>
        <div style="font-size:16px;font-weight:700;color:#1E293B;margin-top:2px;">UV {e['uv']}</div>
      </td>
    </tr></table>
  </td></tr>

  <tr><td height="14"></td></tr>

  <tr><td style="background-color:#FFFFFF;border-radius:22px;padding:22px 20px;">
    <div style="font-size:16px;font-weight:700;color:#1E293B;padding-bottom:12px;border-bottom:1px solid #F1F5F9;">👔 今日穿搭建议</div>
    <div style="font-size:13px;color:#64748B;font-weight:600;margin-top:14px;">{e['outfit_title']}</div>
    <div style="font-size:15px;color:#0F172A;line-height:1.6;margin-top:6px;background-color:#F8FAFC;padding:10px 12px;border-radius:10px;border-left:4px solid #4E4376;">{e['outfit_text']}</div>
    {alerts_html}
  </td></tr>

  <tr><td align="center" style="padding:24px 0 12px 0;font-size:12px;color:#94A3B8;">
    Have a lovely day! ✨ 数据来源：和风天气
  </td></tr>

</table>
</td></tr>
</table>
</body></html>"""


def build_text(i):
    # 纯文本备用版本：不显示 HTML 的客户端会用它，也能降低被判为垃圾邮件的概率
    lines = [
        f"{i['place']} {i['date']}",
        f"{i['text']} {i['temp']}°C（体感 {i['feels']}°C），今日 {i['tmin']}~{i['tmax']}°C",
        f"湿度 {i['humidity']}%  {i['wind']}  紫外线 {i['uv']}",
        f"{i['outfit_title']}：{i['outfit_text']}",
    ]
    lines += [f"{title}：{body}" for _, title, body in i["alerts"]]
    return "\n".join(lines)


def send_mail(subject, html, text):
    msg = MIMEMultipart("alternative")
    msg["From"] = formataddr(("天气小助手", SMTP_USER))  # 163 要求发件地址与登录账号一致
    msg["To"] = ", ".join(MAIL_TO)
    msg["Subject"] = Header(subject, "utf-8")
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as s:
        s.login(SMTP_USER, SMTP_PASS)
        s.sendmail(SMTP_USER, MAIL_TO, msg.as_string())


def main():
    required = ("QWEATHER_KEY", "QWEATHER_HOST", "LOCATION", "SMTP_USER", "SMTP_PASS", "MAIL_TO")
    missing = [n for n in required if not env(n)]
    if missing:
        sys.exit(f"缺少 Secret：{', '.join(missing)}")

    coords = parse_location(LOCATION)
    info = build_info(*fetch_weather(coords))
    print(f"天气数据对应地区：{info['area']}")

    subject = f"{info['icon']} 早安！{info['place']} {info['tmin']}~{info['tmax']}°C，{info['text']}"
    send_mail(subject, build_html(info), build_text(info))
    print(f"已发送，共 {len(MAIL_TO)} 位收件人")


if __name__ == "__main__":
    main()
