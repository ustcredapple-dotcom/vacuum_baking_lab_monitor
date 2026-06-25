# 配置说明

主程序是单文件：

```text
lab_monitor_master.py
```

大多数配置在文件顶部，或者通过环境变量覆盖。

## 1. 本地运行配置文件

程序目录下会生成这些本地配置文件：

```text
config.json
channel_names.json
thresholds.json
subscribers.json
```

用途：

- `config.json`：数据目录、站点链接、SMTP 设置等。
- `channel_names.json`：16 路通道名称。
- `thresholds.json`：一级/二级报警阈值。
- `subscribers.json`：报警邮箱订阅列表。

这些文件可能包含实验室信息或邮箱配置，已被 `.gitignore` 排除，不应上传 GitHub。

## 2. 网络和 Modbus

默认：

```python
DEVICE_IP = "192.168.1.254"
DEVICE_PORT = 4196
MODBUS_UNIT_ID = 1
```

可用环境变量覆盖：

```powershell
setx LAB_MONITOR_DEVICE_IP "192.168.1.254"
setx LAB_MONITOR_DEVICE_PORT "4196"
setx LAB_MONITOR_MODBUS_UNIT_ID "1"
```

温度换算逻辑：

- 读取 16 个 holding registers。
- 原始值大于等于 32768 时按有符号整数处理。
- 原始值 `30000` 表示未连接传感器。
- 其他数值除以 10 后得到摄氏度。

## 3. 数据目录

默认：

```python
DEFAULT_BASE_DIR = r"Z:\experiment data\vacuuming\thermal couple"
```

内部会创建：

```text
data\
picture\
```

也可以在网页顶部点击“更改”，或手动修改 `config.json` 中的 `base_dir`。

## 4. 相机

默认：

```python
CAMERA_INDEX = 0
CAMERA_WIDTH = 1280
CAMERA_HEIGHT = 720
```

可用环境变量覆盖：

```powershell
setx LAB_MONITOR_CAMERA_INDEX "0"
setx LAB_MONITOR_CAMERA_WIDTH "1280"
setx LAB_MONITOR_CAMERA_HEIGHT "720"
```

如果电脑有多个摄像头，常见索引是 `0`、`1`、`2`。启动窗口版时会显示相机是否成功打开。

## 5. Tesseract OCR

默认路径：

```python
TESSERACT_CMD = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
```

如果 Tesseract 安装在其他位置：

```powershell
setx LAB_MONITOR_TESSERACT_CMD "D:\Tesseract-OCR\tesseract.exe"
```

OCR 区域目前在程序里写为画面比例：

```python
roi = frame[int(h * 0.25): int(h * 0.42), int(w * 0.35): int(w * 0.65)]
```

如果相机位置变化，真空度读数被截断或读不到，需要调整这四个比例。

OCR 防抖逻辑：

- 正常读数会直接接受。
- 如果新读数比上一个可信读数大 30% 以上，会认为可能是 OCR 把指数读错。
- 只有连续 8 次读到这个异常上跳，才接受为真实变化。

## 6. 舵机防休眠

默认：

```python
SERIAL_PORT = "COM5"
BAUD_RATE = 115200
DEFAULT_TAP_ANGLE = 20
DEFAULT_RESET_ANGLE = 0
```

可用环境变量覆盖：

```powershell
setx LAB_MONITOR_SERIAL_PORT "COM5"
setx LAB_MONITOR_BAUD_RATE "115200"
```

网页上也可以临时调整复位角度和敲击角度。

后台自动防休眠逻辑：

- 程序检测相机画面中的蓝色比例。
- 蓝色比例过低时，判断屏幕可能熄灭。
- 每隔约 1.5 秒敲击一次，最多连续 3 次。
- 3 次仍无效后暂停 60 秒，避免损坏屏幕或舵机。

## 7. 邮件报警

默认使用 Gmail SMTP：

```python
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 465
SMTP_USER = "your_lab_email@gmail.com"
SMTP_PASS = ""
SITE_URL = "http://127.0.0.1:5000"
```

推荐用环境变量配置，避免把密码写进代码：

```powershell
setx LAB_MONITOR_SMTP_USER "your_lab_email@gmail.com"
setx LAB_MONITOR_SMTP_PASS "your_gmail_app_password"
setx LAB_MONITOR_SITE_URL "http://127.0.0.1:5000"
```

如果通过启动器使用 Ngrok，启动器会自动把当前公网地址写入 `LAB_MONITOR_SITE_URL` 后再启动主程序，因此通常不需要手动设置。

如果已经有固定 Ngrok 域名，可以在本地创建：

```text
key\ngrok domain.txt
```

文件里写一行域名或完整 URL，例如：

```text
https://your-vacuum-monitor.ngrok-free.app
```

启动器会优先使用这个地址。也可以手动设置环境变量：

```powershell
setx LAB_MONITOR_SITE_URL "https://xxxx.ngrok-free.app"
```

Gmail 注意事项：

- 不要使用 Gmail 网页登录密码。
- 需要为程序创建 Gmail App Password。
- 邮件可能进入 HKU / Outlook 垃圾邮件文件夹。

## 8. 端口

Web 服务默认端口：

```text
5000
```

当前代码中端口在 `app.run(host="0.0.0.0", port=5000, threaded=True)` 处设置。如果端口被占用，可以改为其他端口，同时更新 `SITE_URL` 和启动脚本中的 URL。
