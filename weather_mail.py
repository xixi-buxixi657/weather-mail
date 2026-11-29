"""每日天气邮件：和风天气 → HTML（含 SVG 折线图）→ SMTP"""
import json
import math
import os
import random
import re
import smtplib
import sys
import time
from datetime import datetime, timedelta, timezone
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from html import escape
from pathlib import Path

import requests


def env(name, default=""):
    return (os.environ.get(name) or default).strip()


SMTP_USER     = env("SMTP_USER")
SMTP_PASS     = env("SMTP_PASS")
SMTP_HOST     = env("SMTP_HOST", "smtp.163.com")
SMTP_PORT     = int(env("SMTP_PORT", "465"))
MAIL_TO       = [a.strip() for a in env("MAIL_TO").split(",") if a.strip()]
QWEATHER_KEY  = env("QWEATHER_KEY")
QWEATHER_HOST = env("QWEATHER_HOST").removeprefix("https://").rstrip("/")
LOCATION      = env("LOCATION")
LOCATION_NAME = env("LOCATION_NAME")
ANNIVERSARY   = env("ANNIVERSARY")          # 格式 YYYY-MM-DD
YESTERDAY_FILE = Path("yesterday.json")     # 存在仓库根目录
BJ_TZ = timezone(timedelta(hours=8))


def parse_location(raw):
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*[,，]\s*(-?\d+(?:\.\d+)?)", raw)
    if not m:
        sys.exit("LOCATION 格式应为 经度,纬度，例如 121.82,39.10")
    lon, lat = float(m.group(1)), float(m.group(2))
    return f"{lon:.2f},{lat:.2f}"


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
            last_err = f"code={data.get('code')} {r.text[:200]}"
        except (requests.RequestException, ValueError) as e:
            last_err = str(e)
        time.sleep(3)
    raise RuntimeError(f"请求 {path} 失败：{last_err}")

def fetch_alerts(coords):
    """新版天气预警接口：按坐标查询，路径里纬度在前、经度在后"""
    lon, lat = coords.split(",")
    url = f"https://{QWEATHER_HOST}/weatheralert/v1/current/{lat}/{lon}"
    headers = {"X-QW-Api-Key": QWEATHER_KEY}
    last_err = ""
    for _ in range(3):
        try:
            r = requests.get(url, params={"localTime": "true", "lang": "zh"},
                             headers=headers, timeout=10)
            if r.status_code == 200:
                alerts = r.json().get("alerts", [])
                print(f"当前生效的天气预警：{len(alerts)} 条")
                # 转成旧接口的字段名，后面的代码不用改
                return [{
                    "typeName": a.get("eventType", {}).get("name", "天气").removesuffix("预警"),
                    "text": a.get("description") or a.get("headline", ""),
                } for a in alerts]
            last_err = f"HTTP {r.status_code}：{r.text[:200]}"
        except (requests.RequestException, ValueError) as e:
            last_err = str(e)
        time.sleep(3)
    raise RuntimeError(f"请求天气预警失败：{last_err}")



def optional(label, fn):
    try:
        return fn()
    except Exception as e:
        print(f"{label} 获取失败，已跳过：{e}")
        return None


def fetch_all(coords):
    loc      = qw_get("/geo/v2/city/lookup", {"location": coords, "number": 1})["location"][0]
    loc_id   = loc["id"]
    now      = qw_get("/v7/weather/now",  {"location": loc_id})["now"]
    daily3   = qw_get("/v7/weather/3d",   {"location": loc_id})["daily"]
    hourly   = qw_get("/v7/weather/24h",  {"location": loc_id})["hourly"]
    indices  = optional("生活指数", lambda: qw_get(
        "/v7/indices/1d", {"location": loc_id, "type": "3,9"})["daily"])
    warning  = optional("天气预警", lambda: fetch_alerts(coords))
    minutely = optional("分钟级降水", lambda: qw_get(
        "/v7/minutely/5m", {"location": coords})["summary"])
    return loc, now, daily3, hourly, indices, warning, minutely


# ==================== 昨日气温（仓库文件，按日期记录） ====================
HISTORY_DAYS = 7  # 只保留最近 7 天


def load_history():
    if not YESTERDAY_FILE.exists():
        return {}
    try:
        data = json.loads(YESTERDAY_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    # 旧格式 {"tmax":..,"tmin":..} 没有日期，无法判断是哪天的，直接丢弃
    if not isinstance(data, dict) or "tmax" in data:
        return {}
    return data


def load_yesterday():
    y = (datetime.now(BJ_TZ).date() - timedelta(days=1)).isoformat()
    rec = load_history().get(y)
    if isinstance(rec, dict) and "tmax" in rec and "tmin" in rec:
        print(f"找到昨日（{y}）气温记录：最高 {rec['tmax']}°，最低 {rec['tmin']}°")
        return rec
    print(f"没有昨日（{y}）的气温记录，本次不做对比")
    return None


def save_today(tmax, tmin):
    history = load_history()
    history[datetime.now(BJ_TZ).date().isoformat()] = {"tmax": tmax, "tmin": tmin}
    history = {d: history[d] for d in sorted(history)[-HISTORY_DAYS:]}
    YESTERDAY_FILE.write_text(
        json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")


# ==================== 辅助函数 ====================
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


def greeting(now_text, tmax, tmin, feels):
    diff = tmax - tmin
    rain_greetings = [
        "今天有雨，出门前记得看看伞放哪了 ☂️",
        "雨天路滑，慢慢走，不着急 🌧️",
        "下雨天最适合窝在室内，如果要出门记得带伞哦",
        "今天是个雨天，小心别把鞋弄湿啦 👟",
    ]
    snow_greetings = [
        "今天有雪！路上小心滑，慢点走 ❄️",
        "下雪了，穿防滑的鞋，别摔跤 ⛄",
    ]
    hot_greetings = [
        "今天挺热的，多喝水，注意防晒 ☀️",
        "天气炎热，出门记得涂防晒霜哦",
        "热热热！有条件的话开空调，注意补水 🥤",
    ]
    cold_greetings = [
        "今天比较冷，多穿一件，别冻着了 🧥",
        "天冷了，围巾手套都可以安排上 🧣",
        "冷空气来了，穿暖和一点出门哦",
    ]
    diff_greetings = [
        f"今天温差有 {diff}°C，早晚记得加件衣服 🌡️",
        f"昼夜温差大（{diff}°C），洋葱式穿衣最稳妥",
    ]
    fine_greetings = [
        "今天天气不错，心情也要晴朗哦 ☀️",
        "阳光明媚的一天，出去走走吧 🌤️",
        "好天气！记得抬头看看蓝天 😊",
    ]
    if "雪" in now_text: return random.choice(snow_greetings)
    if "雨" in now_text: return random.choice(rain_greetings)
    if feels >= 28:      return random.choice(hot_greetings)
    if feels <= 8:       return random.choice(cold_greetings)
    if diff >= 10:       return random.choice(diff_greetings)
    return random.choice(fine_greetings)


def smart_subject(today, warning_list, now_text):
    tmax, tmin = int(today["tempMax"]), int(today["tempMin"])
    place = LOCATION_NAME or "今日"
    sky   = today["textDay"]

    # 优先级：预警 > 大雨/暴雪 > 大温差 > 高温/低温 > 普通
    if warning_list:
        w = warning_list[0]
        return f"⚠️ 【{w['typeName']}预警】{place} {tmin}~{tmax}°C"
    if "暴雨" in now_text or "大雨" in now_text:
        return f"☔ 今天有大雨，记得带伞！{place} {tmin}~{tmax}°C"
    if "雨" in sky:
        return f"🌧️ 今天有雨，出门带伞 | {place} {tmin}~{tmax}°C，{sky}"
    if "雪" in sky:
        return f"❄️ 今天有雪，注意路滑 | {place} {tmin}~{tmax}°C"
    if tmax - tmin >= 12:
        return f"🌡️ 今日温差大 {tmax - tmin}°C，注意增减衣物 | {place} {tmin}~{tmax}°C"
    if tmax >= 35:
        return f"🥵 高温预警！{place} 最高 {tmax}°C，注意防暑"
    if tmin <= 0:
        return f"🥶 今天最低 {tmin}°C，穿厚一点！{place} {tmin}~{tmax}°C"
    return f"{pick_emoji(today['iconDay'])} {place} {tmin}~{tmax}°C，{sky}"


def days_to_anniversary(ann_str):
    if not ann_str:
        return None
    try:
        ann = datetime.strptime(ann_str, "%Y-%m-%d").date()
        today = datetime.now(BJ_TZ).date()
        # 找下一个到来的纪念日（可能是今年或明年）
        this_year = ann.replace(year=today.year)
        if this_year < today:
            this_year = ann.replace(year=today.year + 1)
        delta = (this_year - today).days
        if delta == 0:
            return "🎉 今天就是你们的纪念日！"
        return f"💕 距离你们的纪念日还有 {delta} 天"
    except Exception:
        return None


# ==================== SVG 折线图 ====================
def build_svg_chart(hourly):
    """
    从 24 小时预报里取 08:00 ~ 23:00，每隔3小时取一个点，共 6 个点：
    08, 11, 14, 17, 20, 23
    """
    target_hours = [8, 11, 14, 17, 20, 23]
    points = []
    for h in target_hours:
        for item in hourly:
            # fxTime 格式：2026-01-01T08:00+08:00
            try:
                dt = datetime.fromisoformat(item["fxTime"])
                if dt.hour == h:
                    points.append({
                        "hour": h,
                        "temp": int(item["temp"]),
                        "pop":  int(item.get("pop", 0)),   # 降水概率
                        "text": item.get("text", ""),
                    })
                    break
            except Exception:
                continue

    if len(points) < 2:
        return ""   # 数据不足时跳过图表

    # SVG 画布尺寸
    W, H        = 400, 160
    pad_l       = 32    # 左侧留给温度标签
    pad_r       = 12
    pad_top     = 28    # 顶部留给温度数值
    pad_bot     = 32    # 底部留给时间标签
    chart_w     = W - pad_l - pad_r
    chart_h     = H - pad_top - pad_bot

    n     = len(points)
    temps = [p["temp"] for p in points]
    pops  = [p["pop"]  for p in points]
    t_min, t_max = min(temps), max(temps)
    t_range = max(t_max - t_min, 2)   # 防止所有温度相同导致除零

    def tx(i):
        return pad_l + i * chart_w / (n - 1)

    def ty(temp):
        # 温度高 → y 小（靠上）
        return pad_top + (1 - (temp - t_min) / t_range) * chart_h * 0.85 + chart_h * 0.05

    def py(pop):
        # 降水概率柱子从底部向上
        bar_max = chart_h * 0.4   # 最高占图表高度 40%
        return H - pad_bot - pop / 100 * bar_max

    # 降水概率柱子（半透明蓝色）
    bars = []
    bar_w = chart_w / n * 0.5
    for i, p in enumerate(points):
        if p["pop"] > 0:
            bh = p["pop"] / 100 * chart_h * 0.4
            bars.append(
                f'<rect x="{tx(i) - bar_w/2:.1f}" y="{H - pad_bot - bh:.1f}" '
                f'width="{bar_w:.1f}" height="{bh:.1f}" '
                f'fill="#6BAED6" fill-opacity="0.35" rx="3"/>'
            )

    # 温度折线
    coord_pairs = " ".join(f"{tx(i):.1f},{ty(p['temp']):.1f}" for i, p in enumerate(points))
    # 折线下方填充
    first_x, first_y = tx(0), ty(points[0]["temp"])
    last_x,  last_y  = tx(n-1), ty(points[-1]["temp"])
    fill_path = (
        f"M{first_x:.1f},{H - pad_bot} "
        f"L{first_x:.1f},{first_y:.1f} "
        + " ".join(f"L{tx(i):.1f},{ty(p['temp']):.1f}" for i, p in enumerate(points))
        + f" L{last_x:.1f},{H - pad_bot} Z"
    )

    circles   = []
    temp_labels = []
    pop_labels  = []
    time_labels = []

    for i, p in enumerate(points):
        x, y = tx(i), ty(p["temp"])
        circles.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#FFFFFF" stroke="#4A90E2" stroke-width="2"/>'
        )
        # 温度数值（点上方）
        label_y = max(y - 7, pad_top - 2)
        temp_labels.append(
            f'<text x="{x:.1f}" y="{label_y:.1f}" text-anchor="middle" '
            f'font-size="11" fill="#1E293B" font-weight="600">{p["temp"]}°</text>'
        )
        # 降水概率（柱子顶部，>0 才显示）
        if p["pop"] > 0:
            pop_labels.append(
                f'<text x="{x:.1f}" y="{py(p["pop"]) - 3:.1f}" text-anchor="middle" '
                f'font-size="10" fill="#4A7FB5">{p["pop"]}%</text>'
            )
        # 时间标签
        time_labels.append(
            f'<text x="{x:.1f}" y="{H - pad_bot + 14:.1f}" text-anchor="middle" '
            f'font-size="11" fill="#8A94A6">{p["hour"]:02d}:00</text>'
        )

    # 左侧 y 轴刻度（最高和最低温）
    y_axis = (
        f'<text x="{pad_l - 4}" y="{ty(t_max) + 4:.1f}" text-anchor="end" '
        f'font-size="10" fill="#94A3B8">{t_max}°</text>'
        f'<text x="{pad_l - 4}" y="{ty(t_min) + 4:.1f}" text-anchor="end" '
        f'font-size="10" fill="#94A3B8">{t_min}°</text>'
    )

    svg = f"""<svg width="100%" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" style="display:block;">
  <defs>
    <linearGradient id="tempGrad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#4A90E2" stop-opacity="0.25"/>
      <stop offset="100%" stop-color="#4A90E2" stop-opacity="0.02"/>
    </linearGradient>
  </defs>
  <!-- 背景格线 -->
  <line x1="{pad_l}" y1="{pad_top}" x2="{pad_l}" y2="{H-pad_bot}" stroke="#E2E8F0" stroke-width="1"/>
  <line x1="{pad_l}" y1="{H-pad_bot}" x2="{W-pad_r}" y2="{H-pad_bot}" stroke="#E2E8F0" stroke-width="1"/>
  <!-- 降水概率柱 -->
  {''.join(bars)}
  <!-- 温度填充 -->
  <path d="{fill_path}" fill="url(#tempGrad)"/>
  <!-- 温度折线 -->
  <polyline points="{coord_pairs}" fill="none" stroke="#4A90E2" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>
  <!-- 数据点 -->
  {''.join(circles)}
  <!-- 标签 -->
  {y_axis}
  {''.join(temp_labels)}
  {''.join(pop_labels)}
  {''.join(time_labels)}
</svg>"""
    return svg


# ==================== 组装数据 ====================
def build_info(loc, now, daily3, hourly, indices, warning, minutely):
    today  = daily3[0]
    area   = loc["name"] if loc["adm2"] == loc["name"] else f"{loc['adm2']} {loc['name']}"
    temp   = int(now["temp"])
    feels  = int(now["feelsLike"])
    tmax   = int(today["tempMax"])
    tmin   = int(today["tempMin"])
    uv     = int(today["uvIndex"])

    # 穿衣指数
    dress = None
    cold_risk = None
    if indices:
        for idx in indices:
            if idx["type"] == "3":
                dress = idx
            if idx["type"] == "9":
                cold_risk = idx

    if dress:
        outfit_title = f"穿衣指数：{dress['category']}"
        outfit_text  = dress["text"]
    else:
        level_map = {28: ("炎热", "短袖、短裤或裙装，选浅色透气的面料。"),
                     22: ("舒适", "薄长袖或 T 恤，空调房备一件薄开衫。"),
                     15: ("微凉", "卫衣、薄毛衣或夹克，适合叠穿。"),
                     8:  ("较冷", "厚毛衣、大衣或薄羽绒服，可以加条围巾。")}
        outfit_title, outfit_text = "寒冷", "厚羽绒服加保暖内衣，手套和帽子都安排上。"
        for threshold, (lvl, txt) in sorted(level_map.items(), reverse=True):
            if feels >= threshold:
                outfit_title, outfit_text = f"体感{lvl}", txt
                break

    # 昨日对比
    yesterday = load_yesterday()
    if yesterday:
        diff_max = tmax - yesterday["tmax"]
        diff_min = tmin - yesterday["tmin"]
        def fmt(d): return (f"+{d}" if d > 0 else str(d))
        compare_str = f"最高温 {fmt(diff_max)}°，最低温 {fmt(diff_min)}°（与昨日相比）"
    else:
        compare_str = None

    # 逐小时降雨时段（找今天第一个和最后一个降雨时刻）
    rain_window = None
    rain_hours  = []
    for h in hourly:
        try:
            dt = datetime.fromisoformat(h["fxTime"])
            if "雨" in h.get("text", "") or int(h.get("pop", 0)) >= 40:
                rain_hours.append(dt.hour)
        except Exception:
            continue
    if rain_hours:
        rain_window = f"{min(rain_hours):02d}:00 ~ {max(rain_hours):02d}:00 降雨概率较高"

    # 日出日落
    sunrise  = today.get("sunrise",  "")
    sunset   = today.get("sunset",   "")
    moonrise = today.get("moonrise", "")

    # 明天天气（简短预告）
    tomorrow = daily3[1] if len(daily3) > 1 else None
    tmr_str  = None
    if tomorrow:
        tmr_diff = int(tomorrow["tempMax"]) - tmax
        sign = "↑" if tmr_diff > 0 else "↓" if tmr_diff < 0 else "→"
        tmr_str = f"{tomorrow['textDay']}，{tomorrow['tempMin']}~{tomorrow['tempMax']}°C（最高温{sign}{abs(tmr_diff)}°）"

    # 纪念日
    ann_str = days_to_anniversary(ANNIVERSARY)

    return {
        "place":        LOCATION_NAME or area,
        "area":         area,
        "date":         datetime.now(BJ_TZ).strftime("%Y年%m月%d日"),
        "weekday":      ["周一","周二","周三","周四","周五","周六","周日"][datetime.now(BJ_TZ).weekday()],
        "icon":         pick_emoji(now["icon"]),
        "text":         now["text"],
        "temp":         temp,
        "feels":        feels,
        "tmax":         tmax,
        "tmin":         tmin,
        "humidity":     now["humidity"],
        "wind":         f"{now['windDir']} {now['windScale']}级",
        "uv":           uv,
        "outfit_title": outfit_title,
        "outfit_text":  outfit_text,
        "cold_risk":    cold_risk,
        "warning":      warning or [],
        "minutely":     minutely,
        "rain_window":  rain_window,
        "compare":      compare_str,
        "sunrise":      sunrise,
        "sunset":       sunset,
        "moonrise":     moonrise,
        "tomorrow":     tmr_str,
        "anniversary":  ann_str,
        "greeting":     greeting(now["text"], tmax, tmin, feels),
        "hourly":       hourly,
        "today_raw":    today,
    }


# ==================== HTML ====================
def build_html(i, svg_chart):
    e = {k: escape(str(v)) for k, v in i.items()
         if k not in ("warning", "hourly", "today_raw")}

    # 预警横幅
    warning_html = ""
    for w in i["warning"]:
        warning_html += (
            f'<tr><td style="background-color:#FF3B30;border-radius:14px;'
            f'padding:12px 16px;margin-bottom:10px;">'
            f'<span style="font-size:14px;font-weight:700;color:#FFFFFF;">'
            f'⚠️ {escape(w.get("typeName",""))}预警：{escape(w.get("text","")[:60])}</span>'
            f'</td></tr>'
            f'<tr><td height="10"></td></tr>'
        )

    # 昨日对比
    compare_html = ""
    if i["compare"]:
        compare_html = (
            f'<tr><td colspan="2" style="padding-top:8px;font-size:13px;color:rgba(255,255,255,0.8);">'
            f'📊 {escape(i["compare"])}</td></tr>'
        )

    # 降雨信息
    rain_html = ""
    rain_items = []
    if i["minutely"]:
        rain_items.append(f'🕐 未来两小时：{escape(i["minutely"])}')
    if i["rain_window"]:
        rain_items.append(f'☔ 今日降雨：{escape(i["rain_window"])}')
    if rain_items:
        rain_html = "".join(
            f'<div style="margin-top:10px;font-size:14px;line-height:1.6;color:#475569;">{item}</div>'
            for item in rain_items
        )

    # 感冒指数
    cold_html = ""
    if i["cold_risk"]:
        cold_html = (
            f'<tr><td height="14"></td></tr>'
            f'<tr><td style="background-color:#FFF7ED;border-radius:18px;padding:16px 20px;">'
            f'<span style="font-size:14px;color:#C2410C;font-weight:700;">🤧 感冒指数：{escape(i["cold_risk"]["category"])}</span>'
            f'<div style="font-size:13px;color:#78350F;margin-top:6px;line-height:1.6;">{escape(i["cold_risk"]["text"])}</div>'
            f'</td></tr>'
        )

    # SVG 图表区域
    chart_html = ""
    if svg_chart:
        chart_html = (
            f'<tr><td height="14"></td></tr>'
            f'<tr><td style="background-color:#FFFFFF;border-radius:22px;padding:18px 16px;">'
            f'<div style="font-size:15px;font-weight:700;color:#1E293B;margin-bottom:12px;">📈 今日温度 &amp; 降水概率（08:00 ~ 23:00）</div>'
            f'{svg_chart}'
            f'<div style="font-size:11px;color:#94A3B8;margin-top:8px;">蓝色柱子为降水概率，折线为气温变化</div>'
            f'</td></tr>'
        )

    # 明日预告
    tmr_html = ""
    if i["tomorrow"]:
        tmr_html = (
            f'<tr><td height="10"></td></tr>'
            f'<tr><td style="font-size:13px;color:#64748B;padding:0 4px;">'
            f'🔮 明日：{escape(i["tomorrow"])}</td></tr>'
        )

    # 纪念日
    ann_html = ""
    if i["anniversary"]:
        ann_html = (
            f'<div style="margin-top:10px;font-size:13px;color:#BE185D;">'
            f'{escape(i["anniversary"])}</div>'
        )

    # 日出日落
    sun_html = ""
    sun_parts = []
    if i["sunrise"]:  sun_parts.append(f'🌅 日出 {escape(i["sunrise"])}')
    if i["sunset"]:   sun_parts.append(f'🌇 日落 {escape(i["sunset"])}')
    if i["moonrise"]: sun_parts.append(f'🌙 月出 {escape(i["moonrise"])}')
    if sun_parts:
        sun_html = (
            f'<tr><td height="14"></td></tr>'
            f'<tr><td style="background-color:#FFFFFF;border-radius:18px;padding:14px 20px;">'
            f'<table width="100%" border="0" cellspacing="0" cellpadding="0"><tr>'
            + "".join(
                f'<td align="center" style="font-size:13px;color:#475569;">{p}</td>'
                for p in sun_parts
            )
            + f'</tr></table></td></tr>'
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

  <!-- 预警横幅（有预警时才显示） -->
  {warning_html}

  <!-- 主天气卡片 -->
  <tr><td style="background:linear-gradient(145deg,#2B5876 0%,#4E4376 100%);background-color:#3B4E76;border-radius:24px;padding:28px 24px;color:#FFFFFF;">
    <table width="100%" border="0" cellspacing="0" cellpadding="0">
      <tr>
        <td style="font-size:16px;font-weight:600;color:#FFFFFF;">📍 {e['place']}</td>
        <td align="right" valign="top" style="font-size:13px;color:#E2E8F0;">{e['date']} {e['weekday']}</td>
      </tr>
      <tr><td colspan="2" align="center" style="padding:20px 0 8px 0;">
        <div style="font-size:52px;line-height:1;">{e['icon']}</div>
        <div style="font-size:64px;font-weight:700;line-height:1.1;margin-top:8px;color:#FFFFFF;">{e['temp']}°</div>
        <div style="font-size:17px;font-weight:500;color:#F1F5F9;margin-top:4px;">{e['text']}</div>
      </td></tr>
      <tr><td colspan="2" align="center" style="padding-top:12px;">
        <span style="background-color:rgba(255,255,255,0.18);border-radius:50px;padding:6px 16px;font-size:13px;color:#FFFFFF;display:inline-block;">
          最高 {e['tmax']}° &nbsp;|&nbsp; 最低 {e['tmin']}° &nbsp;|&nbsp; 体感 {e['feels']}°
        </span>
      </td></tr>
      {compare_html}
    </table>
  </td></tr>

  <tr><td height="14"></td></tr>

  <!-- 气象指标三宫格 -->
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

  <!-- 折线图 -->
  {chart_html}

  <!-- 穿衣建议 -->
  <tr><td height="14"></td></tr>
  <tr><td style="background-color:#FFFFFF;border-radius:22px;padding:22px 20px;">
    <div style="font-size:16px;font-weight:700;color:#1E293B;padding-bottom:12px;border-bottom:1px solid #F1F5F9;">👔 今日穿搭建议</div>
    <div style="font-size:13px;color:#64748B;font-weight:600;margin-top:14px;">{e['outfit_title']}</div>
    <div style="font-size:15px;color:#0F172A;line-height:1.6;margin-top:6px;background-color:#F8FAFC;padding:10px 12px;border-radius:10px;border-left:4px solid #4E4376;">{e['outfit_text']}</div>
    {rain_html}
    {ann_html}
  </td></tr>

  <!-- 感冒指数 -->
  {cold_html}

  <!-- 明日预告 -->
  <tr><td height="14"></td></tr>
  <tr><td style="background-color:#FFFFFF;border-radius:18px;padding:16px 20px;">
    <div style="font-size:15px;font-weight:700;color:#1E293B;margin-bottom:8px;">📅 明日预告</div>
    <div style="font-size:14px;color:#475569;line-height:1.6;">{e['tomorrow'] if i['tomorrow'] else '暂无数据'}</div>
  </td></tr>

  <!-- 日出日落 -->
  {sun_html}

  <!-- 底部落款 -->
  <tr><td height="14"></td></tr>
  <tr><td style="background-color:#FFFFFF;border-radius:18px;padding:16px 20px;">
    <div style="font-size:14px;color:#475569;line-height:1.8;">{e['greeting']}</div>
    <div style="font-size:13px;color:#94A3B8;margin-top:8px;padding-top:8px;border-top:1px solid #F1F5F9;">
      大大涵提醒你穿衣服啦 ✨ &nbsp;·&nbsp; 数据来源：和风天气
    </div>
  </td></tr>
  {tmr_html}

</table>
</td></tr>
</table>
</body></html>"""


def build_text(i):
    lines = [
        f"{i['place']} {i['date']} {i['weekday']}",
        f"{i['text']} {i['temp']}°C（体感 {i['feels']}°C），今日 {i['tmin']}~{i['tmax']}°C",
        f"湿度 {i['humidity']}%  {i['wind']}  紫外线 {i['uv']}",
        f"{i['outfit_title']}：{i['outfit_text']}",
    ]
    if i["compare"]:    lines.append(i["compare"])
    if i["rain_window"]:lines.append(f"降雨时段：{i['rain_window']}")
    if i["tomorrow"]:   lines.append(f"明日：{i['tomorrow']}")
    if i["anniversary"]:lines.append(i["anniversary"])
    lines.append(i["greeting"])
    lines.append("大大涵提醒你穿衣服啦")
    return "\n".join(lines)


def send_mail(subject, html, text):
    msg = MIMEMultipart("alternative")
    msg["From"]    = formataddr(("大大涵提醒你穿衣服啦", SMTP_USER))
    msg["To"]      = ", ".join(MAIL_TO)
    msg["Subject"] = Header(subject, "utf-8")
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as s:
        s.login(SMTP_USER, SMTP_PASS)
        s.sendmail(SMTP_USER, MAIL_TO, msg.as_string())


def main():
    required = ("QWEATHER_KEY", "QWEATHER_HOST", "LOCATION", "SMTP_USER", "SMTP_PASS", "MAIL_TO")
    missing  = [n for n in required if not env(n)]
    if missing:
        sys.exit(f"缺少 Secret：{', '.join(missing)}")

    coords = parse_location(LOCATION)
    loc, now, daily3, hourly, indices, warning, minutely = fetch_all(coords)
    info = build_info(loc, now, daily3, hourly, indices, warning, minutely)

    svg_chart = build_svg_chart(hourly)
    html      = build_html(info, svg_chart)
    text      = build_text(info)
    subject   = smart_subject(daily3[0], info["warning"], now["text"])

    send_mail(subject, html, text)
    print(f"已发送至 {', '.join(MAIL_TO)}")

    # 保存今日气温，供明天做对比
    save_today(info["tmax"], info["tmin"])
    print(f"已保存今日气温：最高 {info['tmax']}°，最低 {info['tmin']}°")


if __name__ == "__main__":
    main()
