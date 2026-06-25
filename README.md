# CYMP 103C 真空烘烤综合监测系统

这是给 CYMP 103C 实验室真空烘烤过程使用的单机监控程序。主控电脑通过有线局域网读取山河智控 SHZK 热电偶温度采集模块，通过相机读取复合规屏幕上的真空度，并在本机提供一个网页 dashboard。

项目目前默认适配以下现场设置：

- 温度采集设备：`192.168.1.254:4196`
- Modbus 单元地址：`1`
- 通道数：16 路热电偶
- 数据默认保存目录：`Z:\experiment data\vacuuming\thermal couple`
- Web 面板：`http://127.0.0.1:5000`
- 公网访问：启动器自动读取本地 `key\ngrok Authtoken.txt` 并启动 Ngrok
- 相机索引：`0`
- 舵机控制板串口：`COM5`
- Python 启动版本：`Python 3.11`

## 主要功能

- 每秒读取 16 路温度，写入当天 CSV。
- 网页 dashboard 显示当前温度、历史曲线、真空度和相机快照。
- 通道名称可在网页内直接修改，并持久保存。
- 每个通道支持一级预警和二级危险两个温度阈值。
- 邮箱订阅报警，报警冷却时间按“邮箱 + 通道 + 报警级别”独立计算。
- 修改任一通道阈值后，自动刷新该通道的报警冷却状态。
- 相机后台持续运行，但网页只按快照方式低流量显示，避免 Ngrok 产生巨大流量。
- 使用 Tesseract OCR 识别复合规真空度，并记录到 CSV 最后一列。
- 真空度读数发生大幅异常上跳时，需要连续 8 次确认才接受，减少 OCR 抖动。
- 支持 RP2040 + MG90S 舵机物理唤醒屏幕，默认敲击角度 20 度。
- 每 3 小时向订阅邮箱播报一次当前真空度。
- 图形启动器可自动启动 Ngrok 公网链接，并优先尝试 `vacuum-monitor` 相关的固定网址。

## 快速启动

在 Windows 资源管理器中打开程序目录，双击：

```text
双击这里启动监控.bat
```

启动器是一个图形界面，可查看网页服务、公网访问、温度采集模块、相机/OCR、舵机串口、邮件报警、复合规真空度等状态。点击“启动监控并打开网页”后，会启动后台监控程序、启动 Ngrok 公网访问并打开 dashboard；也可以单独点击“启动 Ngrok”先打开公网访问；点击“结束监控并关闭网页”会停止监控服务和 Ngrok。

除了 `双击这里启动监控.bat`，根目录中的 `app_files_do_not_delete` 文件夹是程序运行需要的文件，不要删除或改名。`key` 文件夹用于保存本地密钥，也不要上传到 GitHub。

## 仓库文件

```text
双击这里启动监控.bat          唯一需要双击的入口
app_files_do_not_delete/    程序文件和详细文档，不要删除
key/                        本地密钥，例如 ngrok Authtoken，不上传 GitHub
README.md                   项目说明
```

## 详细文档

- [安装指南](app_files_do_not_delete/docs/INSTALLATION.md)
- [日常运行指南](app_files_do_not_delete/docs/OPERATION.md)
- [配置说明](app_files_do_not_delete/docs/CONFIGURATION.md)
- [故障排查](app_files_do_not_delete/docs/TROUBLESHOOTING.md)
- [系统架构](app_files_do_not_delete/docs/ARCHITECTURE.md)

## 重要安全说明

`config.json`、`subscribers.json`、`thresholds.json`、`channel_names.json` 是现场运行时生成的本地配置文件，可能包含邮箱、SMTP 密码或实验室配置。它们已经被 `.gitignore` 排除，不要手动上传到 GitHub。

`key` 文件夹和 `ngrok.exe` 也被 `.gitignore` 排除。`key\ngrok Authtoken.txt` 只放在现场电脑本地，用来让启动器自动开公网网址。

如果要启用 Gmail 报警，请使用 Gmail App Password，不要把个人网页登录密码写进代码或提交到仓库。
