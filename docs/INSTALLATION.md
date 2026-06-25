# 安装指南

本文档说明如何在实验室 Windows 主控电脑上部署 CYMP 103C 真空烘烤综合监测系统。

## 1. 推荐环境

- Windows 10 或 Windows 11
- Python 3.11
- 可访问 `hku_ultracold` 局域网的有线网络
- 可访问外网或 Gmail SMTP 的网络，用于邮件报警
- 可选：USB 摄像头
- 可选：RP2040-Pizero + MG90S 舵机防休眠模块
- 可选：Tesseract OCR，用于复合规真空度识别

程序的双击启动脚本固定使用：

```powershell
py -3.11
```

如果电脑没有 Python 3.11，请先安装 Python 3.11，并确认命令可用：

```powershell
py -3.11 --version
```

## 2. 放置程序目录

推荐目录：

```text
Z:\LAB\software\Tool\烤真空监测
```

目录中至少应包含：

```text
lab_monitor_master.py
启动监控_窗口版.bat
启动监控_后台版.bat
关闭后台监控.bat
安装依赖_只需一次.bat
```

## 3. 安装 Python 依赖

最简单的方法是双击：

```text
安装依赖_只需一次.bat
```

或者在 PowerShell 中执行：

```powershell
cd /d Z:\LAB\software\Tool\烤真空监测
py -3.11 -m pip install -r requirements.txt
```

如果 `requirements.txt` 不在现场目录，也可以直接安装：

```powershell
py -3.11 -m pip install flask pymodbus opencv-python pytesseract numpy pyserial
```

依赖用途：

- `flask`：网页 dashboard 服务
- `pymodbus`：读取温度采集设备
- `opencv-python`：相机读取和图像处理
- `pytesseract`：调用 Tesseract OCR
- `numpy`：图像和数值处理
- `pyserial`：控制 RP2040 舵机

## 4. 安装 Tesseract OCR

Python 包 `pytesseract` 只是接口，真正 OCR 还需要安装 Tesseract 程序。

推荐安装路径：

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

如果安装在其他路径，可以设置环境变量：

```powershell
setx LAB_MONITOR_TESSERACT_CMD "D:\YourPath\tesseract.exe"
```

没有 Tesseract 时，程序仍可打开 dashboard 和读取温度，但复合规真空度会显示“等待 OCR”。

## 5. 网络连接

推荐拓扑：

```text
主控电脑 Wi-Fi  -> HKU 外网
主控电脑网线    -> hku_ultracold 路由器 LAN 口
温度采集模块    -> hku_ultracold 路由器 LAN 口
```

温度采集模块默认：

```text
IP:   192.168.1.254
Port: 4196
Mode: TCP Server
```

主控电脑的有线网卡需要和设备在同一个网段，例如：

```text
IP:      192.168.1.100 或路由器 DHCP 分配的 192.168.1.x
Mask:    255.255.255.0
Gateway: 留空
```

验证设备连通：

```powershell
ping 192.168.1.254
```

如果电脑同时连着 HKU Wi-Fi 和 hku_ultracold 有线网，遇到路由不走有线网时，可以在管理员 CMD 中添加静态路由：

```cmd
route -p add 192.168.1.0 mask 255.255.255.0 192.168.1.100 metric 1
```

把 `192.168.1.100` 替换成主控电脑有线网卡的实际 IPv4 地址。

## 6. 第一次启动

双击：

```text
启动监控_窗口版.bat
```

正常启动时窗口里会看到类似信息：

```text
CYMP 103C vacuum bake monitor started
Dashboard: http://127.0.0.1:5000
Device: 192.168.1.254:4196, Modbus unit 1
Data directory: Z:\experiment data\vacuuming\thermal couple
```

浏览器会自动打开：

```text
http://127.0.0.1:5000
```

