# 给大大涵的天气信

每天按北京时间 **06:30** 在 GitHub Actions 排队，实际送达可能延迟。以生成时的北京时间选取当日预报、未过时的逐小时数据和预警；不是全天候实时报警服务。需要即时预警请开启当地官方通知。

- 先看官方预警，再看今天出门要注意的事、具体穿搭和降水时段。预报中的高温、严寒、大风、雷雨等是出行提示，不能代替官方预警。查询失败会明确标出。
- 穿搭以当下体感选基础单品，结合风、雨雪、午间和回程温度、历史升降温调整。`yesterday.json` 保存最近七个自然日成功发送时的**预报**，不是气象站实测；昨天缺失时使用近一周其他有效记录的均值。更换城市时请清空旧记录。
- 四季配色叠加晴、多云阴雾、雨、雪场景。单栏表格、内联样式、纯色底和纯文本备份，不依赖外链图片、脚本、SVG 或网络字体。Apple Mail 支持的深色样式单独设置，建议在目标 iPhone 上用真实邮件检查浅色、深色和放大字体。
- 纪念日按在一起首日计第 1 天；2 月 29 日在平年按 2 月 28 日。问候默认本地生成；可选 [DeepSeek](https://api-docs.deepseek.com/zh-cn/) 只写短笺，不生成天气结论、穿搭或页面，失败退回本地。纪念日和有官方预警时使用专用短笺。

## GitHub 配置

仓库 Settings → Secrets and variables → Actions → Secrets。仓库、提交历史和运行日志可公开查看，勿将地址、坐标、日期、密钥写入代码或日志。历史文件只提交日期和预报高低温。

| Secret | 用途 |
|---|---|
| `SMTP_USER`、`SMTP_PASS` | 必填，发信邮箱和 SMTP 授权码 |
| `MAIL_TO` | 必填，收件邮箱，多个用英文逗号分隔，彼此可见 |
| `QWEATHER_HOST`、`QWEATHER_KEY` | 必填，[和风天气](https://dev.qweather.com/docs/) 专属 API Host 和 API Key |
| `LOCATION` | 必填，经度,纬度；使用北京时间的地点 |
| `LOCATION_NAME` | 可选，信中显示的地点，默认区县 |
| `ANNIVERSARY` | 可选，`YYYY-MM-DD` |
| `SMTP_HOST`（端口 `SMTP_PORT` 仅本地） | 可选，默认 `smtp.163.com`、`465`，SSL |
| `DEEPSEEK_API_KEY` | 仅本地可选，启用后只发送月份、星期、天气氛围和冷暖分类，会消耗 API 额度；演练也可能调用 |

## 运行

- Actions → 每日天气邮件 → Run workflow：**会额外发一封真实邮件并写入历史**。目前工作流未传入 `DEEPSEEK_API_KEY`，线上默认用本地短笺；如需启用，在发送步骤的 `env` 下加 `DEEPSEEK_API_KEY: ${{ secrets.DEEPSEEK_API_KEY }}` 并保存同名 Secret。修改时间请编辑 `.github/workflows/daily_mail.yml` 的 UTC cron。
- 本地使用 Python 3.12：`python -m pip install -r requirements.txt`，`python -m unittest -v test_letter` 离线检查。设置上述天气环境变量后，`python weather_mail.py --dry-run` 演练；去掉参数才会发送。
- 地点、实况、当天预报不可用时停止发送；小时、感冒指数、短时降水不可用时省略对应内容。邮件发出后才写历史，工作流需要 `contents: write`。若只有保存步骤失败，不要重跑发送步骤以免重复寄送。
