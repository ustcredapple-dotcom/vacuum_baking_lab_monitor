# 故障排查

## 1. 浏览器显示 127.0.0.1 拒绝连接

现象：

```text
ERR_CONNECTION_REFUSED
```

原因：后端 Python 服务没有成功启动。

处理：

1. 使用 `双击这里启动监控.bat` 打开图形启动器。
2. 查看启动器下方“运行信息”中的日志。
3. 如果显示缺包，例如 `Missing Flask`，运行：

```text
启动器中的“安装/修复依赖”
```

4. 如果端口 5000 被占用，先在启动器中点击“结束监控并关闭网页”。

## 2. Missing Flask

原因：默认 Python 环境没有安装 Flask。

当前启动脚本已固定使用 Python 3.11，并会自动尝试安装依赖。也可以手动执行：

```powershell
py -3.11 -m pip install flask pymodbus opencv-python pytesseract numpy pyserial
```

确认：

```powershell
py -3.11 -c "import flask,pymodbus,cv2,pytesseract,serial,numpy; print('ok')"
```

## 3. 温度设备离线或 Modbus timed out

常见终端输出：

```text
Connection to (192.168.1.254, 4196) failed: timed out
```

排查顺序：

1. 温度采集模块是否通电。
2. 网线是否插在 hku_ultracold 路由器 LAN 口，不是 WAN 口。
3. 电脑是否也接在同一个 hku_ultracold 局域网。
4. 执行：

```powershell
ping 192.168.1.254
```

5. 如果 ping 不通，用 Vircom 搜索设备实际 IP。
6. 确认设备工作模式是 TCP Server。
7. 确认端口是 `4196`。
8. 确认 Modbus 地址是 `1`，或在环境变量里改 `LAB_MONITOR_MODBUS_UNIT_ID`。

如果电脑同时连着 HKU Wi-Fi，且怀疑路由走错，先断开 Wi-Fi 测试；如果断开 Wi-Fi 后能 ping 通，添加静态路由。

## 4. 相机没有画面

可能原因：

- 相机没插好。
- 相机被其他程序占用。
- `CAMERA_INDEX` 不对。

尝试设置：

```powershell
setx LAB_MONITOR_CAMERA_INDEX "1"
```

重新打开窗口版。如果还是失败，试 `0`、`1`、`2`。

## 5. 真空度一直显示“等待 OCR”

常见原因：

1. 没安装 Tesseract 程序。
2. Tesseract 路径不对。
3. 摄像头没拍到复合规读数区域。
4. ROI 截取区域不准。

检查 Tesseract 默认路径：

```text
C:\Program Files\Tesseract-OCR\tesseract.exe
```

如果路径不同：

```powershell
setx LAB_MONITOR_TESSERACT_CMD "D:\YourPath\tesseract.exe"
```

查看 OCR 调试图：

```text
Z:\experiment data\vacuuming\thermal couple\picture\ocr_debug.jpg
```

如果图里没有完整数字，需要调整代码中的 ROI：

```python
roi = frame[int(h * 0.25): int(h * 0.42), int(w * 0.35): int(w * 0.65)]
```

## 6. OCR 把 e-4 读成 e-3

程序已经有防抖：

- 如果新读数比上一个可信读数大 30% 以上，不立刻记录。
- 需要连续 8 次确认才接受。

如果仍误报，可进一步：

- 调整相机焦距和角度。
- 增加复合规屏幕亮度。
- 调整 ROI，减少周围文字干扰。
- 检查 `ocr_debug.jpg` 的数字是否清晰完整。

## 7. COM5 找不到

终端输出类似：

```text
Serial unavailable on COM5
```

这只影响 RP2040 舵机防休眠，不影响温度网页。

处理：

1. 插上 RP2040。
2. 打开设备管理器，查看实际 COM 口。
3. 如果不是 COM5，设置：

```powershell
setx LAB_MONITOR_SERIAL_PORT "COM6"
```

将 `COM6` 换成实际端口，重新启动程序。

## 8. 邮件发送成功但收不到

优先检查：

- Junk Email / 垃圾邮件。
- Quarantine / 隔离区。
- SMTP_USER 是否正确。
- SMTP_PASS 是否是 Gmail App Password。
- 主控电脑是否能访问 Gmail SMTP。

建议同时订阅一个常用私人邮箱，避免 HKU 邮箱策略拦截。

## 9. 公网访问没有网址

先看启动器里的“公网访问”状态。

常见原因：

- `key\ngrok Authtoken.txt` 不存在或内容不对。
- 主控电脑不能访问外网。
- 固定名字没有在当前 Ngrok 账号中开通。
- Ngrok 本地进程启动失败。

处理：

1. 确认根目录存在：

```text
key\ngrok Authtoken.txt
```

2. 重新点击“启动监控并打开网页”。
3. 如果固定名字不可用，启动器会自动使用临时网址。
4. 如果仍失败，查看：

```text
app_files_do_not_delete\launcher_ngrok.log
```

如果想使用自己的固定网址，在本地创建：

```text
key\ngrok domain.txt
```

并在里面写一行完整 URL，例如：

```text
https://your-vacuum-monitor.ngrok-free.app
```

## 10. 后台版启动后不知道怎么关

在启动器里点击“结束监控并关闭网页”。

如果仍未关闭，可在任务管理器中结束 `pythonw.exe`。但如果电脑上还有其他 Python 后台程序，优先使用提供的关闭脚本，它只寻找 `lab_monitor_master.py`。

## 11. Excel 打开 CSV 后时间显示不完整

CSV 中写入的是完整时间：

```text
YYYY-MM-DD HH:MM:SS
```

Excel 可能自动把显示格式缩短。可以在 Excel 中把时间列格式改成自定义：

```text
yyyy-mm-dd hh:mm:ss
```
