# 系统架构

## 1. 总体数据流

```text
launcher.py 图形启动器
  -> 启动 / 停止 lab_monitor_master.py
  -> 轮询 /api/data
  -> 显示各设备连接状态
  -> 打开 / 关闭 dashboard 窗口

SHZK 温度采集模块
  -> Modbus TCP
  -> lab_monitor_master.py 后台温度线程
  -> 内存状态 + CSV
  -> Flask API
  -> 浏览器 dashboard

USB 相机
  -> OpenCV
  -> 防休眠检测 + OCR
  -> 最新快照 + 真空度
  -> Flask API
  -> 浏览器 dashboard

RP2040 舵机
  <- pyserial
  <- 自动防休眠或网页手动按钮

Gmail SMTP
  <- 报警邮件和 3 小时真空度播报
```

## 2. 后台线程

主程序启动后会创建两个 daemon 线程。

### camera-ocr

函数：

```python
capture_camera()
```

职责：

- 打开相机。
- 持续读取现场画面。
- 检测画面蓝色比例，判断屏幕是否熄灭。
- 必要时通过 RP2040 舵机敲击屏幕。
- 每秒尝试 OCR 一次复合规真空度。
- 保存 `ocr_debug.jpg`，用于调试 OCR 截图。
- 每 10 秒保存一张现场照片。
- 把最新 JPEG 帧保存在内存，供 `/api/snapshot` 返回。

### modbus-logger

函数：

```python
background_logger()
```

职责：

- 连接 `192.168.1.254:4196`。
- 每秒读取 16 个 holding registers。
- 转换为 16 路摄氏温度。
- 更新内存状态。
- 写入当天 CSV。
- 检查一级/二级报警阈值。
- 触发报警邮件。
- 每 3 小时触发真空度播报邮件。

## 3. Flask API

| 路由 | 方法 | 用途 |
| --- | --- | --- |
| `/` | GET | Dashboard 页面 |
| `/api/snapshot` | GET | 返回当前相机 JPEG 快照 |
| `/api/init` | GET | 页面首次加载时获取全量历史数据和配置 |
| `/api/data` | GET | 每秒获取最新温度、真空度和状态 |
| `/api/rename` | POST | 修改通道名称 |
| `/api/threshold` | POST | 修改一级/二级报警阈值 |
| `/api/email` | POST | 添加或删除报警邮箱 |
| `/api/config` | POST | 修改数据保存目录 |
| `/tap` | GET | 手动触发舵机敲击 |

图形启动器也使用 `/api/data` 判断服务是否在线，并展示各设备状态。

## 4. 内存状态

核心状态变量：

```python
current_temps       # 16 路当前温度
time_history        # 当天历史时间点
data_history        # 16 路历史温度
current_pressure    # 当前可信真空度
pressure_history    # 历史真空度
channel_names       # 通道名称
thresholds_1        # 一级阈值
thresholds_2        # 二级阈值
subscribers         # 报警邮箱
alarm_history       # 报警冷却记录
latest_frame        # 最新 JPEG 快照
```

历史数据最多保留：

```python
MAX_HISTORY = 86400
```

这对应每秒一条时约 24 小时数据。

## 5. 持久化文件

运行配置保存在程序目录：

```text
config.json
channel_names.json
thresholds.json
subscribers.json
```

实验数据保存在 `BASE_DIR`：

```text
data\temp_log_YYYYMMDD.csv
picture\cam_YYYYMMDD_HHMMSS.jpg
picture\ocr_debug.jpg
```

## 6. 低流量设计

早期版本如果使用 MJPEG 视频流，远程访问会持续传输视频帧，Ngrok 流量会非常高。

当前版本改成快照模式：

- 后台仍然高频读取相机和 OCR。
- 浏览器只请求 `/api/snapshot`。
- 页面默认每 60 秒刷新一次图片。
- 手动点击“立即刷新快照”只刷新当前图片，不改变 60 秒定时器。

这样远程访问时主要流量来自低频图片和每秒 JSON 状态。
