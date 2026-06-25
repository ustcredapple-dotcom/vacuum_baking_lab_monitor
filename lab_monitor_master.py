# -*- coding: utf-8 -*-
"""
CYMP 103C vacuum bake monitor.

Install Python dependencies when needed:
    py -m pip install flask pymodbus opencv-python pytesseract numpy pyserial

Tesseract OCR is a Windows program, not a Python package. The default path used
below is:
    C:\\Program Files\\Tesseract-OCR\\tesseract.exe
"""

from __future__ import annotations

import csv
import json
import os
import re
import smtplib
import threading
import time
import traceback
from datetime import datetime
from email.mime.text import MIMEText
from typing import Any

try:
    from flask import Flask, Response, jsonify, render_template_string, request
except ImportError as exc:  # pragma: no cover - startup guard
    raise SystemExit(
        "Missing Flask. Please run: py -m pip install flask"
    ) from exc

try:
    from pymodbus.client import ModbusTcpClient
except ImportError as exc:  # pragma: no cover - startup guard
    raise SystemExit(
        "Missing pymodbus. Please run: py -m pip install pymodbus"
    ) from exc

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None
    np = None

try:
    import pytesseract
except ImportError:
    pytesseract = None

try:
    import serial
except ImportError:
    serial = None


app = Flask(__name__)


# ================= 0. Email Sender Configuration =================
# For Gmail, use an App Password instead of your normal account password.
# You may edit these two lines directly, or set environment variables:
# LAB_MONITOR_SMTP_USER and LAB_MONITOR_SMTP_PASS.
SMTP_SERVER = os.getenv("LAB_MONITOR_SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("LAB_MONITOR_SMTP_PORT", "465"))
SMTP_USER = os.getenv("LAB_MONITOR_SMTP_USER", "your_lab_email@gmail.com")
SMTP_PASS = os.getenv("LAB_MONITOR_SMTP_PASS", "")
SITE_URL = os.getenv("LAB_MONITOR_SITE_URL", "http://127.0.0.1:5000")


# ================= 1. Core Configuration =================
APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(APP_DIR, "config.json")
NAMES_FILE = os.path.join(APP_DIR, "channel_names.json")
THRESHOLDS_FILE = os.path.join(APP_DIR, "thresholds.json")
SUBSCRIBERS_FILE = os.path.join(APP_DIR, "subscribers.json")

DEFAULT_BASE_DIR = r"Z:\experiment data\vacuuming\thermal couple"
BASE_DIR = DEFAULT_BASE_DIR

DEVICE_IP = os.getenv("LAB_MONITOR_DEVICE_IP", "192.168.1.254")
DEVICE_PORT = int(os.getenv("LAB_MONITOR_DEVICE_PORT", "4196"))
MODBUS_UNIT_ID = int(os.getenv("LAB_MONITOR_MODBUS_UNIT_ID", "1"))

CAMERA_INDEX = int(os.getenv("LAB_MONITOR_CAMERA_INDEX", "0"))
CAMERA_WIDTH = int(os.getenv("LAB_MONITOR_CAMERA_WIDTH", "1280"))
CAMERA_HEIGHT = int(os.getenv("LAB_MONITOR_CAMERA_HEIGHT", "720"))
PICTURE_SAVE_INTERVAL = 10
SNAPSHOT_JPEG_QUALITY = 78

TESSERACT_CMD = os.getenv(
    "LAB_MONITOR_TESSERACT_CMD",
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
)

SERIAL_PORT = os.getenv("LAB_MONITOR_SERIAL_PORT", "COM5")
BAUD_RATE = int(os.getenv("LAB_MONITOR_BAUD_RATE", "115200"))
DEFAULT_TAP_ANGLE = 20
DEFAULT_RESET_ANGLE = 0

MAX_HISTORY = 86400
ALARM_COOLDOWN_SECONDS = 30 * 60
PRESSURE_REPORT_INTERVAL_SECONDS = 3 * 60 * 60


# ================= 2. Shared State =================
state_lock = threading.Lock()
is_running = True

device_connected = False
last_device_error = ""
camera_status = "not started"
serial_status = "not configured"
email_status = "not configured"

latest_frame: bytes | None = None
current_pressure: float | None = None
pressure_history: list[float | None] = []

time_history: list[str] = []
data_history: list[list[float | None]] = [[] for _ in range(16)]
current_temps: list[float | None] = [None] * 16

channel_names = [f"CH {i + 1}" for i in range(16)]
thresholds_1: list[float | None] = [None] * 16
thresholds_2: list[float | None] = [None] * 16
subscribers: list[str] = []

# Runtime-only cooldowns: email -> channel -> level -> last sent timestamp.
alarm_history: dict[str, dict[int, dict[int, float]]] = {}
last_pressure_report_time = 0.0

serial_handle = None


def log(message: str) -> None:
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def load_json(path: str, fallback: Any) -> Any:
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as file:
                return json.load(file)
    except Exception as exc:
        log(f"Could not load {path}: {exc}")
    return fallback


def save_json(path: str, value: Any) -> None:
    try:
        with open(path, "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, indent=2)
    except Exception as exc:
        log(f"Could not save {path}: {exc}")


def normalize_16(values: Any, fallback: list[Any]) -> list[Any]:
    if not isinstance(values, list):
        return fallback[:]
    result = values[:16]
    while len(result) < 16:
        result.append(None)
    return result


def load_configuration() -> None:
    global BASE_DIR, SITE_URL, SMTP_SERVER, SMTP_PORT, SMTP_USER, SMTP_PASS
    global channel_names, thresholds_1, thresholds_2, subscribers

    config = load_json(CONFIG_FILE, {})
    if isinstance(config, dict):
        BASE_DIR = config.get("base_dir", BASE_DIR)
        SITE_URL = config.get("site_url", SITE_URL)
        SMTP_SERVER = config.get("smtp_server", SMTP_SERVER)
        SMTP_PORT = int(config.get("smtp_port", SMTP_PORT))
        SMTP_USER = config.get("smtp_user", SMTP_USER)
        SMTP_PASS = config.get("smtp_pass", SMTP_PASS)

    loaded_names = load_json(NAMES_FILE, None)
    if loaded_names is None:
        old_names_file = os.path.join(DEFAULT_BASE_DIR, "channel_names.json")
        loaded_names = load_json(old_names_file, None)
    if isinstance(loaded_names, list):
        channel_names = [str(item) for item in normalize_16(loaded_names, channel_names)]

    thresholds = load_json(THRESHOLDS_FILE, {})
    if isinstance(thresholds, list):
        thresholds_1 = normalize_16(thresholds, thresholds_1)
        thresholds_2 = [None] * 16
    elif isinstance(thresholds, dict):
        thresholds_1 = normalize_16(thresholds.get("l1"), thresholds_1)
        thresholds_2 = normalize_16(thresholds.get("l2"), thresholds_2)

    loaded_subscribers = load_json(SUBSCRIBERS_FILE, [])
    if isinstance(loaded_subscribers, list):
        subscribers = sorted({str(item).strip() for item in loaded_subscribers if str(item).strip()})


def get_dirs() -> tuple[str, str]:
    data_dir = os.path.join(BASE_DIR, "data")
    picture_dir = os.path.join(BASE_DIR, "picture")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(picture_dir, exist_ok=True)
    return data_dir, picture_dir


def current_email_ready() -> bool:
    return bool(
        SMTP_SERVER
        and SMTP_PORT
        and SMTP_USER
        and SMTP_PASS
        and "your_lab_email" not in SMTP_USER
        and SMTP_PASS != "abcdefghijklmnop"
    )


def configure_optional_tools() -> None:
    global serial_handle, serial_status, email_status

    if pytesseract is not None and os.path.exists(TESSERACT_CMD):
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_CMD

    if serial is None:
        serial_status = "pyserial not installed"
    else:
        try:
            serial_handle = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)
            serial_status = f"ready on {SERIAL_PORT}"
            log(f"Serial ready: {SERIAL_PORT}")
        except Exception as exc:
            serial_handle = None
            serial_status = f"not connected: {exc}"
            log(f"Serial unavailable on {SERIAL_PORT}: {exc}")

    email_status = "ready" if current_email_ready() else "disabled: set SMTP_USER and SMTP_PASS"


def load_today_history() -> None:
    global current_pressure
    data_dir, _ = get_dirs()
    filename = f"temp_log_{datetime.now().strftime('%Y%m%d')}.csv"
    candidates = [
        os.path.join(data_dir, filename),
        os.path.join(BASE_DIR, filename),
    ]
    filepath = next((path for path in candidates if os.path.exists(path)), "")
    if not filepath:
        return

    try:
        with open(filepath, "r", encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file)
            next(reader, None)
            for row in reader:
                if len(row) < 17:
                    continue
                time_history.append(row[0].split(" ")[-1])
                for index in range(16):
                    try:
                        data_history[index].append(float(row[index + 1]))
                    except Exception:
                        data_history[index].append(None)
                pressure_value = None
                if len(row) >= 18 and row[17] not in ("", "None", "未连接"):
                    try:
                        pressure_value = float(row[17])
                    except Exception:
                        pressure_value = None
                pressure_history.append(pressure_value)

        if pressure_history:
            current_pressure = pressure_history[-1]
        trim_history()
        log(f"Loaded {len(time_history)} history rows from {filepath}")
    except Exception as exc:
        log(f"Could not load today's history: {exc}")


def trim_history() -> None:
    overflow = len(time_history) - MAX_HISTORY
    if overflow <= 0:
        return
    del time_history[:overflow]
    del pressure_history[:overflow]
    for series in data_history:
        del series[:overflow]


def write_csv_row(timestamp: str, temps: list[float | None], pressure: float | None) -> None:
    data_dir, _ = get_dirs()
    filename = f"temp_log_{datetime.now().strftime('%Y%m%d')}.csv"
    path = os.path.join(data_dir, filename)
    row = ["未连接" if value is None else value for value in temps]
    pressure_value = "" if pressure is None else pressure
    needs_header = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        if needs_header:
            writer.writerow(["Timestamp"] + [f"CH{i + 1}" for i in range(16)] + ["Pressure(Pa)"])
        writer.writerow([timestamp] + row + [pressure_value])


def send_email_async(to_addr: str, subject: str, content: str) -> None:
    def worker() -> None:
        global email_status
        if not current_email_ready():
            email_status = "disabled: set SMTP_USER and SMTP_PASS"
            log(f"Email skipped for {to_addr}: SMTP is not configured")
            return
        try:
            msg = MIMEText(content, "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = SMTP_USER
            msg["To"] = to_addr

            with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, timeout=20) as server:
                server.login(SMTP_USER, SMTP_PASS)
                server.sendmail(SMTP_USER, [to_addr], msg.as_string())
            email_status = "ready"
            log(f"Email sent to {to_addr}: {subject}")
        except Exception as exc:
            email_status = f"error: {exc}"
            log(f"Email failed for {to_addr}: {exc}")

    threading.Thread(target=worker, daemon=True).start()


def broadcast_alarm(channel_idx: int, temp: float, threshold: float, level: int) -> None:
    if not subscribers:
        return
    level_title = "一级预警" if level == 1 else "二级危险"
    ch_name = channel_names[channel_idx]
    subject = f"[真空烘烤{level_title}] {ch_name} 温度超限"
    content = (
        "实验人员您好：\n\n"
        "系统检测到测温节点超过设定阈值。\n\n"
        f"报警级别：{level_title}\n"
        f"节点名称：{ch_name} (CH {channel_idx + 1})\n"
        f"当前温度：{temp} °C\n"
        f"设定阈值：{threshold} °C\n"
        f"报警时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
        "请尽快前往系统或现场检查。\n"
        f"监控面板：{SITE_URL}\n\n"
        "-- CYMP 103C 真空烘烤监测系统"
    )

    now = time.time()
    for email in list(subscribers):
        if email not in alarm_history:
            alarm_history[email] = {idx: {1: 0.0, 2: 0.0} for idx in range(16)}
        if now - alarm_history[email][channel_idx][level] >= ALARM_COOLDOWN_SECONDS:
            send_email_async(email, subject, content)
            alarm_history[email][channel_idx][level] = now


def maybe_send_pressure_report() -> None:
    global last_pressure_report_time
    if not subscribers:
        return
    now = time.time()
    if now - last_pressure_report_time < PRESSURE_REPORT_INTERVAL_SECONDS:
        return
    last_pressure_report_time = now

    with state_lock:
        pressure = current_pressure
    pressure_text = "暂未识别" if pressure is None else f"{pressure:.3e} Pa"
    subject = "[真空烘烤状态播报] 当前复合规真空度"
    content = (
        "实验人员您好：\n\n"
        "这是系统每 3 小时自动发送的状态播报。\n\n"
        f"当前复合规真空度：{pressure_text}\n"
        f"播报时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"监控面板：{SITE_URL}\n\n"
        "-- CYMP 103C 真空烘烤监测系统"
    )
    for email in list(subscribers):
        send_email_async(email, subject, content)


def reset_alarm_cooldown(channel_idx: int) -> None:
    for email in alarm_history:
        alarm_history[email].setdefault(channel_idx, {1: 0.0, 2: 0.0})
        alarm_history[email][channel_idx][1] = 0.0
        alarm_history[email][channel_idx][2] = 0.0


def trigger_tap_internal(tap_angle: int = DEFAULT_TAP_ANGLE, reset_angle: int = DEFAULT_RESET_ANGLE) -> bool:
    if serial_handle is None or not getattr(serial_handle, "is_open", False):
        return False
    try:
        serial_handle.write((json.dumps({"angle": tap_angle}) + "\n").encode("utf-8"))
        time.sleep(0.4)
        serial_handle.write((json.dumps({"angle": reset_angle}) + "\n").encode("utf-8"))
        return True
    except Exception as exc:
        log(f"Serial tap failed: {exc}")
        return False


def parse_pressure_from_text(text: str) -> float | None:
    cleaned = text.replace(" ", "").replace("O", "0").replace("o", "0")
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*[Ee]\s*([+-]?\d+)", cleaned)
    if not match:
        return None
    try:
        value = float(f"{match.group(1)}e{match.group(2)}")
    except ValueError:
        return None
    if value <= 0:
        return None
    return value


def update_pressure_candidate(
    raw_pressure: float,
    last_trusted_pressure: float | None,
    suspicious_counter: int,
) -> tuple[float | None, int, bool]:
    """Return updated last trusted value, counter and whether state changed."""
    if last_trusted_pressure is None:
        return raw_pressure, 0, True

    # The problematic OCR failure seen in the lab was an exponent jumping upward
    # (for example 1.7e-4 being read as 1.7e-3). Accept only after 8 repeats.
    if raw_pressure > last_trusted_pressure * 1.30:
        suspicious_counter += 1
        if suspicious_counter >= 8:
            log(f"Accepted persistent pressure jump after 8 checks: {raw_pressure:.3e}")
            return raw_pressure, 0, True
        log(
            f"Suspicious pressure jump ignored: {raw_pressure:.3e} "
            f"(trusted {last_trusted_pressure:.3e}, {suspicious_counter}/8)"
        )
        return last_trusted_pressure, suspicious_counter, False

    return raw_pressure, 0, True


def capture_camera() -> None:
    global latest_frame, camera_status, current_pressure

    if cv2 is None or np is None:
        camera_status = "opencv/numpy not installed"
        log("Camera disabled: opencv-python and/or numpy is missing")
        return

    if pytesseract is None:
        log("OCR disabled: pytesseract is missing")
    elif not os.path.exists(TESSERACT_CMD):
        log(f"OCR disabled: Tesseract executable not found at {TESSERACT_CMD}")

    while is_running:
        try:
            if os.name == "nt":
                cap = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_DSHOW)
            else:
                cap = cv2.VideoCapture(CAMERA_INDEX)
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAMERA_WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAMERA_HEIGHT)

            if not cap.isOpened():
                camera_status = f"cannot open camera index {CAMERA_INDEX}"
                log(camera_status)
                cap.release()
                time.sleep(5)
                continue

            camera_status = f"running on camera {CAMERA_INDEX}"
            log(camera_status)
            for _ in range(30):
                cap.read()
                time.sleep(0.05)

            last_save_time = 0.0
            last_ocr_time = 0.0
            last_debug_save_time = 0.0
            auto_tap_count = 0
            last_auto_tap_time = 0.0
            suspicious_counter = 0
            with state_lock:
                last_trusted_pressure = current_pressure

            while is_running:
                success, frame = cap.read()
                if not success:
                    camera_status = "camera read failed"
                    time.sleep(0.2)
                    continue

                now = time.time()

                hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
                mask = cv2.inRange(hsv, np.array([90, 50, 50]), np.array([130, 255, 255]))
                blue_ratio = cv2.countNonZero(mask) / float(frame.shape[0] * frame.shape[1])
                if blue_ratio < 0.02:
                    if auto_tap_count < 3 and now - last_auto_tap_time > 1.5:
                        if trigger_tap_internal():
                            log(f"Screen appears dark; auto tap {auto_tap_count + 1}/3")
                        auto_tap_count += 1
                        last_auto_tap_time = now
                    elif auto_tap_count >= 3 and now - last_auto_tap_time > 2.0:
                        log("Auto tap gave up for 60 seconds to protect the screen")
                        last_auto_tap_time = now + 60
                else:
                    auto_tap_count = 0

                if (
                    pytesseract is not None
                    and os.path.exists(TESSERACT_CMD)
                    and now - last_ocr_time >= 1.0
                ):
                    try:
                        h, w = frame.shape[:2]
                        roi = frame[int(h * 0.25): int(h * 0.42), int(w * 0.35): int(w * 0.65)]
                        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
                        enlarged = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
                        blurred = cv2.medianBlur(enlarged, 3)
                        _, threshold = cv2.threshold(
                            blurred, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU
                        )
                        if now - last_debug_save_time >= 5:
                            _, picture_dir = get_dirs()
                            cv2.imwrite(os.path.join(picture_dir, "ocr_debug.jpg"), threshold)
                            last_debug_save_time = now

                        text = pytesseract.image_to_string(
                            threshold,
                            config="--psm 6 -c tessedit_char_whitelist=0123456789.Ee-+Pa ",
                        )
                        raw_pressure = parse_pressure_from_text(text)
                        if raw_pressure is not None:
                            last_trusted_pressure, suspicious_counter, accepted = update_pressure_candidate(
                                raw_pressure,
                                last_trusted_pressure,
                                suspicious_counter,
                            )
                            if accepted:
                                with state_lock:
                                    current_pressure = last_trusted_pressure
                    except Exception as exc:
                        log(f"OCR error: {exc}")
                    last_ocr_time = now

                ok, buffer = cv2.imencode(
                    ".jpg",
                    frame,
                    [int(cv2.IMWRITE_JPEG_QUALITY), SNAPSHOT_JPEG_QUALITY],
                )
                if ok:
                    with state_lock:
                        latest_frame = buffer.tobytes()

                if now - last_save_time >= PICTURE_SAVE_INTERVAL:
                    try:
                        _, picture_dir = get_dirs()
                        filename = f"cam_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
                        cv2.imwrite(os.path.join(picture_dir, filename), frame)
                    except Exception as exc:
                        log(f"Image save failed: {exc}")
                    last_save_time = now

        except Exception:
            camera_status = "camera thread crashed; retrying"
            log(traceback.format_exc())
            time.sleep(5)
        finally:
            try:
                cap.release()
            except Exception:
                pass


def convert_register_to_temp(value: int) -> float | None:
    if value >= 32768:
        value -= 65536
    if value == 30000:
        return None
    return round(value / 10.0, 1)


def read_registers_compat(client: ModbusTcpClient):
    attempts = (
        {"address": 0, "count": 16, "device_id": MODBUS_UNIT_ID},
        {"address": 0, "count": 16, "slave": MODBUS_UNIT_ID},
        {"address": 0, "count": 16, "unit": MODBUS_UNIT_ID},
        {"address": 0, "count": 16},
    )
    last_error = None
    for kwargs in attempts:
        try:
            return client.read_holding_registers(**kwargs)
        except TypeError as exc:
            last_error = exc
            continue
    if last_error is not None:
        raise last_error
    raise RuntimeError("Could not read Modbus registers")


def background_logger() -> None:
    global device_connected, last_device_error, current_temps

    client = ModbusTcpClient(DEVICE_IP, port=DEVICE_PORT, timeout=3)
    while is_running:
        try:
            if not client.connect():
                device_connected = False
                last_device_error = f"cannot connect to {DEVICE_IP}:{DEVICE_PORT}"
                time.sleep(2)
                continue

            result = read_registers_compat(client)
            if result is None or result.isError():
                device_connected = False
                last_device_error = str(result)
                client.close()
                time.sleep(1)
                continue

            temps = [convert_register_to_temp(value) for value in result.registers[:16]]
            now = datetime.now()
            timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
            short_time = now.strftime("%H:%M:%S")
            with state_lock:
                pressure = current_pressure
                current_temps = temps
                time_history.append(short_time)
                pressure_history.append(pressure)
                for index, temp_value in enumerate(temps):
                    data_history[index].append(temp_value)
                trim_history()

            device_connected = True
            last_device_error = ""

            for index, temp_value in enumerate(temps):
                if temp_value is None:
                    continue
                t2 = thresholds_2[index]
                t1 = thresholds_1[index]
                if t2 is not None and temp_value >= t2:
                    broadcast_alarm(index, temp_value, t2, level=2)
                elif t1 is not None and temp_value >= t1:
                    broadcast_alarm(index, temp_value, t1, level=1)

            write_csv_row(timestamp, temps, pressure)
            maybe_send_pressure_report()

        except Exception as exc:
            device_connected = False
            last_device_error = str(exc)
            try:
                client.close()
            except Exception:
                pass
            log(f"Modbus logger error: {exc}")
            time.sleep(2)

        time.sleep(1)


HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>CYMP 103C 真空烘烤综合监测</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {
            --bg: #141722;
            --panel: #202436;
            --panel-2: #171b29;
            --line: #333a52;
            --text: #e8ecf8;
            --muted: #9ca8bf;
            --blue: #4da3ff;
            --cyan: #00d6c8;
            --warn: #ffbd44;
            --danger: #ff5d6c;
            --green: #2ee59d;
        }
        * { box-sizing: border-box; }
        body {
            margin: 0;
            padding: 18px;
            background: var(--bg);
            color: var(--text);
            font-family: "Segoe UI", "Microsoft YaHei", Arial, sans-serif;
        }
        .container { max-width: 1640px; margin: 0 auto; }
        .header {
            display: flex;
            align-items: flex-start;
            justify-content: space-between;
            gap: 18px;
            border-bottom: 1px solid var(--line);
            padding-bottom: 14px;
            margin-bottom: 18px;
        }
        h1 { margin: 0 0 8px 0; font-size: 26px; font-weight: 650; letter-spacing: 0; }
        h3 { margin: 0; font-size: 16px; font-weight: 650; letter-spacing: 0; }
        .status-badge {
            min-width: 170px;
            text-align: center;
            padding: 8px 14px;
            border-radius: 6px;
            font-size: 13px;
            font-weight: 650;
            background: var(--warn);
            color: #111520;
        }
        .path-row {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 8px;
            color: var(--muted);
            font-size: 13px;
        }
        .path-text {
            color: #8bd2ff;
            font-family: Consolas, monospace;
            background: var(--panel);
            padding: 4px 7px;
            border-radius: 4px;
            border: 1px solid var(--line);
        }
        button {
            border: 1px solid transparent;
            border-radius: 6px;
            cursor: pointer;
            font-weight: 650;
        }
        button:disabled { opacity: 0.55; cursor: not-allowed; }
        .small-btn {
            background: transparent;
            color: var(--blue);
            border-color: var(--blue);
            padding: 4px 8px;
        }
        .small-btn:hover { background: var(--blue); color: #101521; }
        .main-layout {
            display: grid;
            grid-template-columns: minmax(480px, 1fr) minmax(520px, 1fr);
            gap: 18px;
            margin-bottom: 18px;
        }
        .panel {
            background: var(--panel);
            border: 1px solid var(--line);
            border-radius: 8px;
            padding: 14px;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.18);
        }
        .panel-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            margin-bottom: 12px;
        }
        .snapshot-img {
            width: 100%;
            aspect-ratio: 16 / 9;
            display: block;
            object-fit: cover;
            border-radius: 6px;
            border: 1px solid var(--line);
            background: #080a10;
        }
        .snapshot-actions {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
            margin-top: 10px;
            color: var(--muted);
            font-size: 13px;
        }
        .primary-btn {
            background: var(--blue);
            color: #101521;
            padding: 9px 13px;
        }
        .right-column { display: grid; gap: 14px; }
        .pressure-panel {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 18px;
            background: linear-gradient(135deg, #2554a6, #167e90);
            border: 0;
        }
        .pressure-value {
            font-size: 28px;
            font-family: Consolas, monospace;
            font-weight: 700;
            white-space: nowrap;
        }
        .muted { color: var(--muted); }
        .email-controls {
            display: grid;
            grid-template-columns: 1fr auto;
            gap: 8px;
            margin: 12px 0;
        }
        input[type="email"], input[type="text"], input[type="number"] {
            min-width: 0;
            background: var(--panel-2);
            color: var(--text);
            border: 1px solid var(--line);
            border-radius: 5px;
            outline: none;
        }
        input[type="email"] { padding: 9px; }
        .email-tag-wrap { display: flex; flex-wrap: wrap; gap: 8px; }
        .email-tag {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            color: var(--warn);
            background: rgba(255, 189, 68, 0.12);
            border: 1px solid rgba(255, 189, 68, 0.65);
            border-radius: 999px;
            padding: 4px 10px;
            font-size: 13px;
        }
        .remove-tag {
            color: var(--warn);
            border: 0;
            background: transparent;
            padding: 0 2px;
            font-size: 16px;
            line-height: 1;
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 9px;
            margin-top: 12px;
        }
        .card {
            min-height: 104px;
            background: var(--panel-2);
            border: 1px solid var(--line);
            border-top: 3px solid var(--blue);
            border-radius: 7px;
            padding: 9px 7px;
            text-align: center;
        }
        .channel-input {
            width: 100%;
            padding: 4px;
            text-align: center;
            color: var(--muted);
            font-weight: 650;
            border-color: transparent;
            background: transparent;
        }
        .channel-input:focus { border-color: var(--line); background: #121522; color: var(--text); }
        .temp-value {
            min-height: 32px;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 21px;
            font-weight: 750;
            margin: 4px 0;
        }
        .threshold-row {
            display: grid;
            grid-template-columns: auto 1fr auto 1fr;
            align-items: center;
            gap: 4px;
            color: var(--muted);
            font-size: 12px;
        }
        .threshold-row input { width: 100%; padding: 3px; text-align: center; font-weight: 650; }
        .t1-input { color: var(--warn); }
        .t2-input { color: var(--danger); }
        .servo-grid {
            display: grid;
            grid-template-columns: auto 1fr 42px;
            gap: 9px;
            align-items: center;
            margin-top: 12px;
            color: var(--muted);
            font-size: 13px;
        }
        input[type="range"] { width: 100%; accent-color: var(--cyan); }
        .tap-btn {
            width: 100%;
            margin-top: 12px;
            padding: 10px;
            color: #101521;
            background: var(--cyan);
        }
        .charts {
            display: grid;
            grid-template-columns: minmax(600px, 2fr) minmax(320px, 1fr);
            gap: 18px;
            height: 420px;
        }
        .chart-panel {
            background: var(--panel);
            border: 1px solid var(--line);
            border-radius: 8px;
            padding: 14px;
            display: flex;
            flex-direction: column;
            min-height: 0;
        }
        .chart-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 10px; }
        .range-controls { display: flex; gap: 7px; }
        .range-btn {
            color: var(--blue);
            background: var(--panel-2);
            border-color: var(--blue);
            padding: 5px 10px;
            font-size: 12px;
        }
        .range-btn.active, .range-btn:hover { background: var(--blue); color: #101521; }
        .chart-box { position: relative; flex: 1; min-height: 0; }
        @media (max-width: 1120px) {
            .main-layout, .charts { grid-template-columns: 1fr; height: auto; }
            .chart-panel { height: 360px; }
        }
        @media (max-width: 640px) {
            body { padding: 10px; }
            .header { flex-direction: column; }
            .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
            .email-controls { grid-template-columns: 1fr; }
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div>
                <h1>CYMP 103C 真空烘烤综合监测面板</h1>
                <div class="path-row">
                    <span>数据目录</span>
                    <span class="path-text" id="current-path">加载中</span>
                    <button class="small-btn" onclick="editPath()">更改</button>
                    <span id="tool-status" class="muted"></span>
                </div>
            </div>
            <div class="status-badge" id="status-indicator">连接中</div>
        </div>

        <div class="main-layout">
            <div class="panel">
                <div class="panel-head">
                    <h3>现场快照</h3>
                    <span class="muted">网页每 60 秒更新一张，后台 OCR 持续运行</span>
                </div>
                <img id="camera-snapshot" src="/api/snapshot" class="snapshot-img" alt="相机快照">
                <div class="snapshot-actions">
                    <button class="primary-btn" id="snapshot-btn" onclick="forceSnapshot()">立即刷新快照</button>
                    <span id="snapshot-note">低流量模式已启用</span>
                </div>
            </div>

            <div class="right-column">
                <div class="panel pressure-panel">
                    <h3>复合规真空度</h3>
                    <div id="pressure-val" class="pressure-value">等待 OCR</div>
                </div>

                <div class="panel">
                    <div class="panel-head">
                        <h3>报警邮箱订阅</h3>
                        <span class="muted" id="email-ready-text"></span>
                    </div>
                    <div class="email-controls">
                        <input type="email" id="new-email" placeholder="输入邮箱，例如 name@hku.hk">
                        <button class="primary-btn" onclick="addEmail()">添加</button>
                    </div>
                    <div class="email-tag-wrap" id="email-tags"></div>
                </div>

                <div class="panel">
                    <div class="panel-head">
                        <h3>测温节点与两级报警阈值</h3>
                        <span class="muted">一级变黄，二级变红；改阈值会刷新冷却</span>
                    </div>
                    <div class="grid" id="cards-container"></div>
                </div>

                <div class="panel">
                    <div class="panel-head">
                        <h3>物理防休眠</h3>
                        <span class="muted" id="servo-status">串口状态未知</span>
                    </div>
                    <div class="servo-grid">
                        <label>复位角度</label>
                        <input type="range" id="resetAngle" min="0" max="180" value="0" oninput="resetVal.innerText=this.value + '°'">
                        <span id="resetVal">0°</span>
                        <label>敲击角度</label>
                        <input type="range" id="tapAngle" min="0" max="180" value="20" oninput="tapVal.innerText=this.value + '°'">
                        <span id="tapVal">20°</span>
                    </div>
                    <button class="tap-btn" id="btn-tap" onclick="triggerTap()">手动测试敲击</button>
                </div>
            </div>
        </div>

        <div class="charts">
            <div class="chart-panel">
                <div class="chart-head">
                    <h3>历史温度曲线</h3>
                    <div class="range-controls">
                        <button class="range-btn active" onclick="setRange('10M', this)">10 分钟</button>
                        <button class="range-btn" onclick="setRange('1H', this)">1 小时</button>
                        <button class="range-btn" onclick="setRange('6H', this)">6 小时</button>
                        <button class="range-btn" onclick="setRange('ALL', this)">全部</button>
                    </div>
                </div>
                <div class="chart-box"><canvas id="tempChart"></canvas></div>
            </div>
            <div class="chart-panel">
                <div class="chart-head">
                    <h3>真空度趋势</h3>
                </div>
                <div class="chart-box"><canvas id="pressureChart"></canvas></div>
            </div>
        </div>
    </div>

    <script>
        const colors = ['#ff8a76', '#00f2c3', '#4da3ff', '#e14eca', '#ffbd44', '#b06bff', '#00d6c8', '#ff5d6c', '#8193ff', '#ff8d3d', '#34d399', '#67e8f9', '#f472b6', '#fde047', '#f87171', '#bbf7d0'];
        let masterLabels = [];
        let masterData = Array.from({length: 16}, () => []);
        let masterPressure = [];
        let currentNames = [];
        let currentT1 = [];
        let currentT2 = [];
        let currentSubscribers = [];
        let currentRange = '10M';

        function fmtPressure(value) {
            if (value === null || value === undefined || value <= 0) return '等待 OCR';
            return Number(value).toExponential(2).replace('e', ' E ') + ' Pa';
        }

        function fetchSnapshot() {
            document.getElementById('camera-snapshot').src = '/api/snapshot?t=' + Date.now();
        }
        setInterval(fetchSnapshot, 60000);

        window.forceSnapshot = function() {
            const btn = document.getElementById('snapshot-btn');
            btn.disabled = true;
            btn.innerText = '刷新中';
            fetchSnapshot();
            setTimeout(() => {
                btn.disabled = false;
                btn.innerText = '立即刷新快照';
            }, 900);
        }

        const cardsContainer = document.getElementById('cards-container');
        for (let i = 0; i < 16; i++) {
            cardsContainer.insertAdjacentHTML('beforeend', `
                <div class="card" style="border-top-color:${colors[i]}">
                    <input type="text" class="channel-input" data-id="${i}" value="CH ${i + 1}">
                    <div class="temp-value" id="val-${i}">--</div>
                    <div class="threshold-row">
                        <span title="一级预警">一</span><input type="number" class="t1-input" data-id="${i}" placeholder="无">
                        <span title="二级危险">二</span><input type="number" class="t2-input" data-id="${i}" placeholder="无">
                    </div>
                </div>
            `);
        }

        Chart.defaults.color = '#9ca8bf';
        Chart.defaults.borderColor = '#333a52';
        const tempDatasets = [];
        for (let i = 0; i < 16; i++) {
            tempDatasets.push({
                label: 'CH ' + (i + 1),
                data: [],
                borderColor: colors[i],
                backgroundColor: colors[i],
                borderWidth: 2,
                pointRadius: 0,
                pointHoverRadius: 4,
                tension: 0.1
            });
        }

        const tempChart = new Chart(document.getElementById('tempChart').getContext('2d'), {
            type: 'line',
            data: { labels: [], datasets: tempDatasets },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,
                interaction: { mode: 'index', intersect: false },
                plugins: { legend: { position: 'right', labels: { boxWidth: 12 } } },
                scales: {
                    x: { grid: { display: false }, ticks: { maxTicksLimit: 12 } },
                    y: { title: { display: true, text: '温度 (°C)' }, suggestedMin: 20, suggestedMax: 120 }
                }
            }
        });

        const pressureChart = new Chart(document.getElementById('pressureChart').getContext('2d'), {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: '真空度 (Pa)',
                    data: [],
                    borderColor: '#e14eca',
                    backgroundColor: 'rgba(225, 78, 202, 0.16)',
                    borderWidth: 2,
                    pointRadius: 0,
                    pointHoverRadius: 4,
                    tension: 0.1,
                    fill: true
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,
                plugins: { legend: { display: false } },
                scales: {
                    x: { grid: { display: false }, ticks: { maxTicksLimit: 6 } },
                    y: { type: 'logarithmic', title: { display: true, text: 'Pa' } }
                }
            }
        });

        function downsample(labels, dataArrays, pressureArray, maxPoints) {
            if (labels.length <= maxPoints) return { labels, dataArrays, pressureArray };
            const step = Math.ceil(labels.length / maxPoints);
            const outLabels = [];
            const outPressure = [];
            const outData = Array.from({length: 16}, () => []);
            for (let i = 0; i < labels.length; i += step) {
                outLabels.push(labels[i]);
                outPressure.push(pressureArray[i]);
                for (let c = 0; c < 16; c++) outData[c].push(dataArrays[c][i]);
            }
            const last = labels.length - 1;
            if (outLabels[outLabels.length - 1] !== labels[last]) {
                outLabels.push(labels[last]);
                outPressure.push(pressureArray[last]);
                for (let c = 0; c < 16; c++) outData[c].push(dataArrays[c][last]);
            }
            return { labels: outLabels, dataArrays: outData, pressureArray: outPressure };
        }

        function renderChart() {
            let points = 600;
            if (currentRange === '1H') points = 3600;
            if (currentRange === '6H') points = 21600;
            if (currentRange === 'ALL') points = masterLabels.length;
            const start = Math.max(0, masterLabels.length - points);
            const ds = downsample(
                masterLabels.slice(start),
                masterData.map(arr => arr.slice(start)),
                masterPressure.slice(start),
                700
            );
            tempChart.data.labels = ds.labels;
            for (let i = 0; i < 16; i++) {
                tempChart.data.datasets[i].data = ds.dataArrays[i];
                tempChart.data.datasets[i].label = currentNames[i] || ('CH ' + (i + 1));
            }
            tempChart.update();
            pressureChart.data.labels = ds.labels;
            pressureChart.data.datasets[0].data = ds.pressureArray.map(v => (v && v > 0) ? v : null);
            pressureChart.update();
        }

        window.setRange = function(range, btn) {
            currentRange = range;
            document.querySelectorAll('.range-btn').forEach(item => item.classList.remove('active'));
            btn.classList.add('active');
            renderChart();
        }

        window.editPath = function() {
            const currentPath = document.getElementById('current-path').innerText;
            const newPath = prompt('请输入新的数据目录', currentPath);
            if (!newPath || newPath.trim() === currentPath) return;
            fetch('/api/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ base_dir: newPath.trim() })
            }).then(r => r.json()).then(data => {
                document.getElementById('current-path').innerText = data.base_dir;
            });
        }

        document.querySelectorAll('.channel-input').forEach(input => {
            input.addEventListener('change', function() {
                const id = parseInt(this.dataset.id, 10);
                const name = this.value.trim() || ('CH ' + (id + 1));
                this.value = name;
                fetch('/api/rename', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ id, name })
                });
            });
        });

        function attachThreshold(selector, level) {
            document.querySelectorAll(selector).forEach(input => {
                input.addEventListener('change', function() {
                    const id = parseInt(this.dataset.id, 10);
                    let threshold = parseFloat(this.value);
                    if (Number.isNaN(threshold)) threshold = null;
                    fetch('/api/threshold', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ id, level, threshold })
                    });
                });
            });
        }
        attachThreshold('.t1-input', 1);
        attachThreshold('.t2-input', 2);

        function renderEmails() {
            const box = document.getElementById('email-tags');
            box.innerHTML = '';
            currentSubscribers.forEach(email => {
                const safe = email.replace(/"/g, '&quot;');
                box.insertAdjacentHTML('beforeend', `<span class="email-tag">${email}<button class="remove-tag" onclick="removeEmail(&quot;${safe}&quot;)">×</button></span>`);
            });
        }

        window.addEmail = function() {
            const input = document.getElementById('new-email');
            const email = input.value.trim();
            if (!email || !email.includes('@')) {
                alert('请输入有效邮箱地址');
                return;
            }
            input.disabled = true;
            fetch('/api/email', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'add', email })
            }).then(r => r.json()).then(data => {
                currentSubscribers = data.subscribers || [];
                renderEmails();
                input.value = '';
                input.disabled = false;
            }).catch(() => { input.disabled = false; });
        }

        window.removeEmail = function(email) {
            if (!confirm('确定删除 ' + email + ' 吗？')) return;
            fetch('/api/email', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'remove', email })
            }).then(r => r.json()).then(data => {
                currentSubscribers = data.subscribers || [];
                renderEmails();
            });
        }

        window.triggerTap = function() {
            const btn = document.getElementById('btn-tap');
            const tapAngle = document.getElementById('tapAngle').value;
            const resetAngle = document.getElementById('resetAngle').value;
            btn.disabled = true;
            btn.innerText = '执行中';
            fetch(`/tap?tap_angle=${tapAngle}&reset_angle=${resetAngle}`)
                .then(r => r.json())
                .then(() => setTimeout(() => {
                    btn.disabled = false;
                    btn.innerText = '手动测试敲击';
                }, 1000))
                .catch(() => {
                    btn.disabled = false;
                    btn.innerText = '手动测试敲击';
                });
        }

        function updateCards(data) {
            for (let i = 0; i < 16; i++) {
                if (currentNames[i] !== data.names[i]) {
                    currentNames[i] = data.names[i];
                    const input = document.querySelector(`.channel-input[data-id="${i}"]`);
                    if (document.activeElement !== input) input.value = currentNames[i];
                }
                if (currentT1[i] !== data.thresholds_1[i]) {
                    currentT1[i] = data.thresholds_1[i];
                    const input = document.querySelector(`.t1-input[data-id="${i}"]`);
                    if (document.activeElement !== input) input.value = currentT1[i] === null ? '' : currentT1[i];
                }
                if (currentT2[i] !== data.thresholds_2[i]) {
                    currentT2[i] = data.thresholds_2[i];
                    const input = document.querySelector(`.t2-input[data-id="${i}"]`);
                    if (document.activeElement !== input) input.value = currentT2[i] === null ? '' : currentT2[i];
                }

                const valueEl = document.getElementById(`val-${i}`);
                const temp = data.current[i];
                valueEl.innerHTML = temp === null ? '<span class="muted">--</span>' : temp + ' °C';
                if (temp !== null && currentT2[i] !== null && temp >= currentT2[i]) {
                    valueEl.style.color = '#ff5d6c';
                } else if (temp !== null && currentT1[i] !== null && temp >= currentT1[i]) {
                    valueEl.style.color = '#ffbd44';
                } else {
                    valueEl.style.color = '#e8ecf8';
                }
            }
        }

        function updateStatus(data) {
            const badge = document.getElementById('status-indicator');
            if (data.device_connected) {
                badge.style.background = '#2ee59d';
                badge.style.color = '#101521';
                badge.innerText = '温度设备在线';
            } else {
                badge.style.background = '#ffbd44';
                badge.style.color = '#101521';
                badge.innerText = '温度设备离线';
            }
            document.getElementById('pressure-val').innerText = fmtPressure(data.pressure);
            document.getElementById('tool-status').innerText = `相机：${data.camera_status || ''}；邮件：${data.email_status || ''}`;
            document.getElementById('servo-status').innerText = data.serial_status || '';
            document.getElementById('email-ready-text').innerText = data.email_ready ? '邮件可发送' : '未配置发件邮箱';
        }

        function fetchLatest() {
            fetch('/api/data').then(r => r.json()).then(data => {
                updateStatus(data);
                updateCards(data);
                if (data.time && data.time !== masterLabels[masterLabels.length - 1]) {
                    masterLabels.push(data.time);
                    masterPressure.push(data.pressure);
                    for (let i = 0; i < 16; i++) masterData[i].push(data.current[i]);
                    if (masterLabels.length > 86400) {
                        masterLabels.shift();
                        masterPressure.shift();
                        for (let i = 0; i < 16; i++) masterData[i].shift();
                    }
                    renderChart();
                }
            }).catch(() => {
                const badge = document.getElementById('status-indicator');
                badge.style.background = '#ff5d6c';
                badge.style.color = '#ffffff';
                badge.innerText = '后台断开';
            });
        }

        fetch('/api/init').then(r => r.json()).then(data => {
            masterLabels = data.time || [];
            masterData = data.history || Array.from({length: 16}, () => []);
            masterPressure = data.pressure_history || [];
            currentNames = data.names || [];
            currentT1 = data.thresholds_1 || [];
            currentT2 = data.thresholds_2 || [];
            currentSubscribers = data.subscribers || [];
            document.getElementById('current-path').innerText = data.base_dir;
            updateStatus(data);

            for (let i = 0; i < 16; i++) {
                document.querySelector(`.channel-input[data-id="${i}"]`).value = currentNames[i] || ('CH ' + (i + 1));
                document.querySelector(`.t1-input[data-id="${i}"]`).value = currentT1[i] === null ? '' : currentT1[i];
                document.querySelector(`.t2-input[data-id="${i}"]`).value = currentT2[i] === null ? '' : currentT2[i];
            }
            renderEmails();
            renderChart();
            setInterval(fetchLatest, 1000);
        });
    </script>
</body>
</html>
"""


@app.route("/")
def index() -> str:
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/snapshot")
def api_snapshot() -> Response | tuple[str, int]:
    with state_lock:
        frame = latest_frame
    if frame is None:
        return "No frame available", 404
    return Response(frame, mimetype="image/jpeg")


def state_payload(include_history: bool = False) -> dict[str, Any]:
    with state_lock:
        payload = {
            "names": channel_names,
            "thresholds_1": thresholds_1,
            "thresholds_2": thresholds_2,
            "subscribers": subscribers,
            "current": current_temps,
            "pressure": current_pressure,
            "time": time_history[-1] if time_history else "",
            "device_connected": device_connected,
            "last_device_error": last_device_error,
            "camera_status": camera_status,
            "serial_status": serial_status,
            "email_status": email_status,
            "email_ready": current_email_ready(),
            "base_dir": BASE_DIR,
            "site_url": SITE_URL,
        }
        if include_history:
            payload["time"] = time_history
            payload["history"] = data_history
            payload["pressure_history"] = pressure_history
    return payload


@app.route("/api/init")
def api_init():
    return jsonify(state_payload(include_history=True))


@app.route("/api/data")
def api_data():
    return jsonify(state_payload(include_history=False))


@app.route("/api/rename", methods=["POST"])
def api_rename():
    data = request.get_json(force=True, silent=True) or {}
    try:
        index = int(data.get("id"))
        if not 0 <= index < 16:
            raise ValueError("channel index out of range")
        name = str(data.get("name", "")).strip() or f"CH {index + 1}"
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    channel_names[index] = name
    save_json(NAMES_FILE, channel_names)
    return jsonify({"status": "success", "names": channel_names})


@app.route("/api/threshold", methods=["POST"])
def api_threshold():
    data = request.get_json(force=True, silent=True) or {}
    try:
        index = int(data.get("id"))
        level = int(data.get("level"))
        if not 0 <= index < 16 or level not in (1, 2):
            raise ValueError("invalid channel or level")
        value = data.get("threshold")
        threshold = None if value in ("", None) else float(value)
    except Exception as exc:
        return jsonify({"status": "error", "message": str(exc)}), 400

    if level == 1:
        thresholds_1[index] = threshold
    else:
        thresholds_2[index] = threshold
    reset_alarm_cooldown(index)
    save_json(THRESHOLDS_FILE, {"l1": thresholds_1, "l2": thresholds_2})
    return jsonify({"status": "success", "thresholds_1": thresholds_1, "thresholds_2": thresholds_2})


@app.route("/api/email", methods=["POST"])
def api_email():
    data = request.get_json(force=True, silent=True) or {}
    email = str(data.get("email", "")).strip()
    action = str(data.get("action", "")).strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        return jsonify({"status": "error", "message": "invalid email", "subscribers": subscribers}), 400

    if action == "add":
        if email not in subscribers:
            subscribers.append(email)
            subscribers.sort()
            subject = "[系统订阅成功] CYMP 103C 真空烘烤报警服务"
            content = (
                "实验人员您好：\n\n"
                "您的邮箱已成功绑定实验室真空烘烤监测系统。\n"
                "如果各测温节点超过您设置的一级或二级报警阈值，系统会自动发送报警邮件。\n\n"
                "如需取消订阅，请在监控面板的报警邮箱订阅区域删除该邮箱。\n\n"
                f"监控面板：{SITE_URL}"
            )
            send_email_async(email, subject, content)
    elif action == "remove":
        if email in subscribers:
            subscribers.remove(email)
        alarm_history.pop(email, None)
    else:
        return jsonify({"status": "error", "message": "invalid action", "subscribers": subscribers}), 400

    save_json(SUBSCRIBERS_FILE, subscribers)
    return jsonify({"status": "success", "subscribers": subscribers})


@app.route("/api/config", methods=["POST"])
def api_config():
    global BASE_DIR
    data = request.get_json(force=True, silent=True) or {}
    base_dir = str(data.get("base_dir", "")).strip()
    if not base_dir:
        return jsonify({"status": "error", "message": "empty base_dir"}), 400
    BASE_DIR = base_dir
    save_json(
        CONFIG_FILE,
        {
            "base_dir": BASE_DIR,
            "site_url": SITE_URL,
            "smtp_server": SMTP_SERVER,
            "smtp_port": SMTP_PORT,
            "smtp_user": SMTP_USER,
            "smtp_pass": SMTP_PASS,
        },
    )
    get_dirs()
    return jsonify({"status": "success", "base_dir": BASE_DIR})


@app.route("/tap")
def tap():
    try:
        tap_angle = int(request.args.get("tap_angle", str(DEFAULT_TAP_ANGLE)))
        reset_angle = int(request.args.get("reset_angle", str(DEFAULT_RESET_ANGLE)))
    except ValueError:
        return jsonify({"status": "error", "message": "invalid angle"}), 400
    if trigger_tap_internal(tap_angle, reset_angle):
        return jsonify({"status": "success", "message": f"tap {tap_angle}, reset {reset_angle}"})
    return jsonify({"status": "error", "message": "serial port is not connected"}), 503


def start_threads() -> None:
    threading.Thread(target=capture_camera, daemon=True, name="camera-ocr").start()
    threading.Thread(target=background_logger, daemon=True, name="modbus-logger").start()


def main() -> None:
    global is_running

    load_configuration()
    configure_optional_tools()
    get_dirs()
    load_today_history()
    start_threads()

    import logging

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    log("=" * 58)
    log("CYMP 103C vacuum bake monitor started")
    log(f"Dashboard: http://127.0.0.1:5000")
    log(f"Device: {DEVICE_IP}:{DEVICE_PORT}, Modbus unit {MODBUS_UNIT_ID}")
    log(f"Data directory: {BASE_DIR}")
    log("=" * 58)

    try:
        app.run(host="0.0.0.0", port=5000, threaded=True)
    except KeyboardInterrupt:
        log("Keyboard interrupt received, stopping")
    finally:
        is_running = False
        time.sleep(1)
        if serial_handle is not None and getattr(serial_handle, "is_open", False):
            try:
                serial_handle.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
