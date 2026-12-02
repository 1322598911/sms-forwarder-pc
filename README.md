# 手机短信接收器 · 电脑端

> 手机收到短信 → 局域网推送到电脑 → 自动抓出验证码、写进剪贴板、弹通知、响一声、留档可查。
> **全程只走你自己家的 WiFi，不过任何云服务器，不花钱，零第三方依赖。**

![界面预览](docs/images/ui-screenshot.png)

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white">
  <img alt="Platform" src="https://img.shields.io/badge/Windows-10%2F11-0078D6?logo=windows&logoColor=white">
  <img alt="Deps" src="https://img.shields.io/badge/dependencies-0-0f9d63">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-2f6df6">
</p>

---

## 它解决什么问题

在电脑上登录账号，手机收到验证码，你得拿起手机看、再回电脑敲 —— 一天折腾十几遍。
本项目把这一步彻底抹掉：**验证码直接出现在电脑剪贴板里，`Ctrl+V` 就完事。**

适合：

- 电脑上干活、手机放一边，验证码自动就来了
- 需要短信留档（对账、报销、工单），有搜索和 CSV 导出
- 不想把短信同步到任何云服务（对比「手机连接」这类方案，数据不出局域网）

## 功能一览

| 能力 | 说明 |
| --- | --- |
| 验证码自动复制 | 新短信一到，验证码已经在剪贴板，直接粘贴 |
| 原生通知 + 提示音 | Windows 右下角通知，可选关闭 |
| 网页界面 | 搜索（号码/内容/验证码）、未读筛选、只看验证码、一键全部已读 |
| CSV 导出 | Excel 直接打开，存档对账 |
| 托盘常驻 | 信封图标，关掉窗口程序继续收；右键可复制最新验证码 |
| 单实例 | 重复双击不会开出第二份，自动把已有窗口切到前台 |
| 通话静默 | 来电/未接也推到电脑时，默认只入库不打扰（可开） |
| 万能接收 | JSON / 表单 / GET 参数 / 纯文本 / 嵌套 JSON 都能解析 |
| 自动去重 | 60 秒内同号码同内容只存一条 |
| 零依赖 | 纯 Python 标准库，`python app.py` 直接跑；也可打包成单文件夹 exe |

## 快速开始

### 方式 A：下载打包版（推荐，不需要装 Python）

1. 到 [Releases](../../releases) 下载 `SmsForwarder-PC-v1.4.0-win64.zip`，解压到任意文件夹（**别放在中文路径下也行，能跑**）。
2. 双击 **`放行防火墙.bat`**（UAC 点「是」）—— 不做这步手机连不上，这是 99% 的人卡住的地方。
3. 双击 **`启动.bat`**，弹出的无地址栏小窗口就是接收器。
4. 点界面右上角 ⚙，复制「手机端要填的接收地址」，形如 `http://192.168.1.10:8765/api/sms?k=abcd1234`。
5. 按下面「手机端配置」把地址填进 SmsForwarder。

> 想开机自动收：运行 **`设置开机自启.bat`** 选 `1`。
> 连不上：先跑 **`网络自检.bat`**，它会逐项告诉你哪里不对。

### 方式 B：源码运行

```powershell
git clone https://github.com/1322598911/sms-forwarder-pc.git
cd sms-forwarder-pc
python app.py            # 需要 Python 3.9+，无第三方依赖
```

打包成 exe：

```powershell
python -m pip install pyinstaller
python tools/build_exe.py
```

## 手机端配置（SmsForwarder）

手机端用开源 App [SmsForwarder](https://github.com/pppscn/SmsForwarder)（作者 pppscn，BSD-2-Clause），
Release 包里已经附带了通用版 APK：`SmsForwarder-3.5.0.apk`。

**① 给权限（不给就不工作）**：短信、通知、后台运行/自启动/忽略电池优化。
小米、红米、OPPO、vivo、华为、荣耀尤其要手动打开，否则息屏几分钟就不转发。

**② 建发送通道**：底部「发送通道」→ ＋ → 选 `Webhook`

| 项目 | 填什么 |
| --- | --- |
| 名称 | 电脑（随便） |
| 方法 | `POST` |
| 服务器地址 | 电脑界面 ⚙ 里复制的那条 `http://192.168.x.x:8765/api/sms?k=xxxx` |
| 请求头 | `Content-Type: application/json` |
| 请求体 | `{"from":"[from]","content":"[content]","timestamp":"[timestamp]"}` |

<p>
  <img src="docs/images/smsf-channel.png" width="260" alt="发送通道">
  <img src="docs/images/smsf-rule.png" width="260" alt="转发规则">
  <img src="docs/images/smsf-rule-edit.png" width="260" alt="编辑规则">
</p>

**③ 建转发规则**：底部「转发规则」→ ＋ → 选「短信」→ 匹配「全部」→ 通道选刚才建的「电脑」→ 保存 → 打开总开关。

填完点 App 里的「测试」——电脑右下角应该马上弹出通知，界面出现一条短信，就通了。
请求体写错、甚至留空也不影响：电脑端会把收到的原始内容当短信尽量解析。

## 接收接口

所有接口都要带口令 `k=`（`config.json` 里的 `token`，首次启动自动生成）。

| 请求 | 用途 |
| --- | --- |
| `POST /api/sms?k=<token>` | 接收短信（`/sms`、`/receive`、`/webhook` 同样可用） |
| `GET /api/ping` | 免口令连通性探针，手机浏览器先开这个测路 |
| `GET /api/list?k=` | 列表，支持 `q=` 搜索、`filter=code/unread` |
| `GET /api/export?k=` | 导出 CSV |
| `POST /api/read` / `delete` / `clear` | 已读 / 删除 / 清空 |
| `POST /api/config` | 改开关（toast / sound / autocopy / notify_calls） |

## 架构

```
[手机] 短信到达
   │  SmsForwarder 规则触发 → Webhook POST（局域网 HTTP）
   ▼
[电脑] app.py  ThreadingHTTPServer 监听 0.0.0.0:8765
   ├─ parse_incoming  兼容 JSON / 表单 / GET / 纯文本 / 嵌套
   ├─ extract_code    识别验证码（关键词 + 4~8 位数字，排除年份样号码）
   ├─ SQLite 落库     data/sms.db
   ├─ 剪贴板 / 通知 / 提示音 / 托盘提示
   └─ static/index.html 单文件界面，实时刷新
```

## 目录结构

```
app.py              主程序（HTTP + 解析 + 剪贴板 + 通知 + 托盘接入）
tray.py             托盘图标（纯 ctypes，运行时生成 data/tray.ico）
single_instance.py  单实例守卫（命名互斥量 + 唤醒已有窗口）
syssetup.py         防火墙放行 / 开机自启（bat 调用）
netcheck.py         网络自检（服务/防火墙/网卡/网络类型）
selftest.py         接口自测 28 项
toast.ps1           Windows 原生通知脚本
static/index.html   界面（单文件，无外部依赖）
tools/build_exe.py  打包 exe
tools/make_release.py 生成分享 zip
docs/               使用说明、手机端截图
```

## 安全与隐私

- 只在你家局域网内监听，短信内容不出门，没有账号、没有云端。
- 所有接口校验 `k=` 口令，别人扫到端口也塞不进垃圾短信。
- 数据就是 `data/sms.db` 一个文件，想备份整个复制走。
- 口令泄露：把 `config.json` 里的 `token` 改成空字符串再重启，会重新生成。
- 不要把带口令的地址发到公开群/公开仓库里（`.gitignore` 已排除 `config.json`）。

## 常见问题

| 现象 | 先做什么 |
| --- | --- |
| 手机提示连接失败/timeout | 跑 `网络自检.bat`；确认防火墙已放行、手机连的是同一路由器 WiFi |
| 界面打不开/空白 | 用 `调试启动.bat` 看报错，多半是端口被占 |
| 息屏后不转发 | 手机端给 SmsForwarder 自启动+后台+锁后台（安卓通病） |
| 一打电话就弹通知 | 默认已静默通话事件；想开在 ⚙ 里打开「来电也提醒」 |
| 验证码没被复制 | 点「复制全文」自己挑；识别规则在 `app.py` 的 `RE_CODE_KW` |

完整排错见 [docs/使用说明.md](docs/使用说明.md)。

## 致谢

- [SmsForwarder](https://github.com/pppscn/SmsForwarder) by pppscn —— 手机端转发，BSD-2-Clause。
  Release 包内附带的 APK 为原版未修改分发包，版权归原作者，遵循其许可证。
- 灵感来自「验证码不该让我离开键盘」这件小事。

## 许可

本项目代码采用 [MIT](LICENSE)。
