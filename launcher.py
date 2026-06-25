# -*- coding: utf-8 -*-
"""
Graphical launcher for the CYMP 103C vacuum bake monitor.

This file intentionally uses only Python standard-library modules so it can run
on a fresh Windows lab computer after Python 3.11 is installed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.error import URLError
from urllib.request import urlopen


APP_DIR = os.path.dirname(os.path.abspath(__file__))
MONITOR_SCRIPT = os.path.join(APP_DIR, "lab_monitor_master.py")
PYTHON_LAUNCHER = "py"
PYTHON_VERSION = "-3.11"
DASHBOARD_URL = "http://127.0.0.1:5000"
API_URL = f"{DASHBOARD_URL}/api/data"
LOG_FILE = os.path.join(APP_DIR, "launcher_monitor.log")

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def find_edge() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def read_api() -> dict | None:
    try:
        with urlopen(API_URL, timeout=1.2) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, json.JSONDecodeError):
        return None


def check_python_dependencies() -> tuple[bool, str]:
    code = "import flask,pymodbus,cv2,pytesseract,serial,numpy"
    try:
        result = subprocess.run(
            [PYTHON_LAUNCHER, PYTHON_VERSION, "-c", code],
            cwd=APP_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=20,
        )
    except Exception as exc:
        return False, str(exc)
    if result.returncode == 0:
        return True, "OK"
    return False, (result.stderr or result.stdout or "dependency check failed").strip()


def install_python_dependencies() -> tuple[bool, str]:
    try:
        result = subprocess.run(
            [
                PYTHON_LAUNCHER,
                PYTHON_VERSION,
                "-m",
                "pip",
                "install",
                "flask",
                "pymodbus",
                "opencv-python",
                "pytesseract",
                "numpy",
                "pyserial",
            ],
            cwd=APP_DIR,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=CREATE_NO_WINDOW,
            timeout=180,
        )
    except Exception as exc:
        return False, str(exc)
    return result.returncode == 0, result.stdout


class StatusRow:
    def __init__(self, parent: ttk.Frame, row: int, title: str) -> None:
        self.title_label = ttk.Label(parent, text=title, width=14)
        self.title_label.grid(row=row, column=0, sticky="w", padx=(0, 8), pady=4)

        self.dot = tk.Canvas(parent, width=14, height=14, highlightthickness=0)
        self.dot.grid(row=row, column=1, sticky="w", padx=(0, 8), pady=4)

        self.message = ttk.Label(parent, text="未知", anchor="w")
        self.message.grid(row=row, column=2, sticky="ew", pady=4)
        parent.columnconfigure(2, weight=1)
        self.set("unknown", "未知")

    def set(self, level: str, text: str) -> None:
        colors = {
            "ok": "#20b26b",
            "warn": "#d49b00",
            "bad": "#d64242",
            "unknown": "#7a8498",
        }
        self.dot.delete("all")
        self.dot.create_oval(2, 2, 12, 12, fill=colors.get(level, colors["unknown"]), outline="")
        self.message.configure(text=text)


class MonitorLauncher(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("CYMP 103C 真空烘烤监控启动器")
        self.geometry("760x560")
        self.minsize(700, 500)

        self.monitor_process: subprocess.Popen | None = None
        self.monitor_log_handle = None
        self.browser_process: subprocess.Popen | None = None
        self.starting = False

        self._build_ui()
        self.after(300, self.refresh_status)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=16)
        root.pack(fill="both", expand=True)

        title = ttk.Label(root, text="CYMP 103C 真空烘烤监控启动器", font=("Microsoft YaHei UI", 18, "bold"))
        title.pack(anchor="w")
        subtitle = ttk.Label(root, text="启动监控、打开网页、结束服务，并查看各设备连接状态。")
        subtitle.pack(anchor="w", pady=(4, 14))

        button_bar = ttk.Frame(root)
        button_bar.pack(fill="x", pady=(0, 14))

        self.start_button = ttk.Button(button_bar, text="启动监控并打开网页", command=self.start_monitor)
        self.start_button.pack(side="left", padx=(0, 8))

        self.open_button = ttk.Button(button_bar, text="打开网页", command=self.open_dashboard)
        self.open_button.pack(side="left", padx=(0, 8))

        self.stop_button = ttk.Button(button_bar, text="结束监控并关闭网页窗口", command=self.stop_monitor)
        self.stop_button.pack(side="left", padx=(0, 8))

        self.install_button = ttk.Button(button_bar, text="安装/修复依赖", command=self.install_dependencies)
        self.install_button.pack(side="right")

        status_box = ttk.LabelFrame(root, text="设备与服务状态", padding=12)
        status_box.pack(fill="x")

        self.rows = {
            "web": StatusRow(status_box, 0, "网页服务"),
            "temp": StatusRow(status_box, 1, "温度采集模块"),
            "camera": StatusRow(status_box, 2, "相机 / OCR"),
            "serial": StatusRow(status_box, 3, "舵机串口"),
            "email": StatusRow(status_box, 4, "邮件报警"),
            "pressure": StatusRow(status_box, 5, "复合规真空度"),
        }

        info_box = ttk.LabelFrame(root, text="运行信息", padding=12)
        info_box.pack(fill="both", expand=True, pady=(14, 0))

        self.info_text = tk.Text(info_box, height=12, wrap="word", state="disabled", bg="#111827", fg="#e5e7eb")
        self.info_text.pack(fill="both", expand=True)

        self.footer_var = tk.StringVar(value=f"程序目录：{APP_DIR}")
        footer = ttk.Label(root, textvariable=self.footer_var)
        footer.pack(anchor="w", pady=(8, 0))

    def set_log(self, text: str) -> None:
        self.info_text.configure(state="normal")
        self.info_text.delete("1.0", "end")
        self.info_text.insert("1.0", text)
        self.info_text.configure(state="disabled")

    def append_log(self, text: str) -> None:
        self.info_text.configure(state="normal")
        self.info_text.insert("end", text + "\n")
        self.info_text.see("end")
        self.info_text.configure(state="disabled")

    def start_monitor(self) -> None:
        if self.starting:
            return
        if read_api() is not None:
            self.append_log("监控服务已经在运行，正在打开网页。")
            self.open_dashboard()
            return
        self.starting = True
        self.start_button.configure(state="disabled")
        threading.Thread(target=self._start_monitor_worker, daemon=True).start()

    def _start_monitor_worker(self) -> None:
        try:
            ok, message = check_python_dependencies()
            if not ok:
                self.after(0, self.append_log, "缺少依赖，正在自动安装。")
                installed, output = install_python_dependencies()
                self.after(0, self.append_log, output[-1800:] if output else "")
                if not installed:
                    self.after(0, messagebox.showerror, "依赖安装失败", "请查看运行信息中的 pip 输出。")
                    return

            self.monitor_log_handle = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
            self.monitor_log_handle.write("\n\n===== launcher start %s =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            self.monitor_process = subprocess.Popen(
                [PYTHON_LAUNCHER, PYTHON_VERSION, MONITOR_SCRIPT],
                cwd=APP_DIR,
                stdout=self.monitor_log_handle,
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW,
            )
            self.after(0, self.append_log, "监控服务已启动，等待网页服务就绪。")

            deadline = time.time() + 18
            while time.time() < deadline:
                if self.monitor_process.poll() is not None:
                    self.after(0, self.append_log, "监控进程已退出，请查看日志。")
                    return
                if read_api() is not None:
                    self.after(0, self.append_log, "网页服务已就绪，正在打开 dashboard。")
                    self.after(0, self.open_dashboard)
                    return
                time.sleep(0.5)
            self.after(0, self.append_log, "网页服务启动较慢，请稍等后点击“打开网页”或查看日志。")
        finally:
            self.starting = False
            self.after(0, self.start_button.configure, {"state": "normal"})

    def open_dashboard(self) -> None:
        edge_path = find_edge()
        if edge_path:
            try:
                profile_dir = os.path.join(tempfile.gettempdir(), "lab-monitor-launcher-edge")
                os.makedirs(profile_dir, exist_ok=True)
                if self.browser_process is None or self.browser_process.poll() is not None:
                    self.browser_process = subprocess.Popen(
                        [
                            edge_path,
                            f"--user-data-dir={profile_dir}",
                            f"--app={DASHBOARD_URL}",
                            "--new-window",
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=CREATE_NO_WINDOW,
                    )
                return
            except Exception as exc:
                self.append_log(f"无法用 Edge app 模式打开网页，将使用默认浏览器：{exc}")

        import webbrowser

        webbrowser.open(DASHBOARD_URL)

    def close_dashboard(self) -> None:
        if self.browser_process is not None and self.browser_process.poll() is None:
            try:
                self.browser_process.terminate()
            except Exception:
                pass
        self.browser_process = None

    def stop_monitor(self) -> None:
        self.close_dashboard()
        if self.monitor_process is not None and self.monitor_process.poll() is None:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(self.monitor_process.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    timeout=10,
                )
            except Exception:
                try:
                    self.monitor_process.terminate()
                except Exception:
                    pass
        self.monitor_process = None
        self._stop_existing_monitor_processes()
        self.append_log("已发送结束监控指令。")

    def _stop_existing_monitor_processes(self) -> None:
        if os.name != "nt":
            return
        command = (
            "Get-CimInstance Win32_Process | "
            "Where-Object { $_.CommandLine -like '*lab_monitor_master.py*' -and "
            "($_.Name -eq 'python.exe' -or $_.Name -eq 'pythonw.exe' -or $_.Name -eq 'py.exe') } | "
            "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
        )
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
                timeout=12,
            )
        except Exception:
            pass

    def install_dependencies(self) -> None:
        self.install_button.configure(state="disabled")
        self.append_log("正在安装/修复依赖，请稍等。")
        threading.Thread(target=self._install_worker, daemon=True).start()

    def _install_worker(self) -> None:
        ok, output = install_python_dependencies()
        self.after(0, self.append_log, output[-3500:] if output else "")
        if ok:
            self.after(0, messagebox.showinfo, "完成", "依赖安装完成。")
        else:
            self.after(0, messagebox.showerror, "失败", "依赖安装失败，请查看输出。")
        self.after(0, self.install_button.configure, {"state": "normal"})

    def refresh_status(self) -> None:
        data = read_api()
        if data is None:
            self.rows["web"].set("bad", "离线：后台服务未启动")
            self.rows["temp"].set("unknown", "未知")
            self.rows["camera"].set("unknown", "未知")
            self.rows["serial"].set("unknown", "未知")
            self.rows["email"].set("unknown", "未知")
            self.rows["pressure"].set("unknown", "未知")
        else:
            self.rows["web"].set("ok", "在线：http://127.0.0.1:5000")
            if data.get("device_connected"):
                self.rows["temp"].set("ok", "在线：Modbus 温度采集正常")
            else:
                err = data.get("last_device_error") or "未连接"
                self.rows["temp"].set("bad", f"离线：{err}")

            camera_status = data.get("camera_status") or "未知"
            self.rows["camera"].set("ok" if "running" in camera_status else "warn", camera_status)

            serial_status = data.get("serial_status") or "未知"
            self.rows["serial"].set("ok" if "ready" in serial_status else "warn", serial_status)

            email_status = data.get("email_status") or "未知"
            self.rows["email"].set("ok" if data.get("email_ready") else "warn", email_status)

            pressure = data.get("pressure")
            if pressure is None:
                self.rows["pressure"].set("warn", "等待 OCR 识别")
            else:
                self.rows["pressure"].set("ok", f"{pressure:.3e} Pa")

        self.refresh_log_tail()
        self.after(1000, self.refresh_status)

    def refresh_log_tail(self) -> None:
        if not os.path.exists(LOG_FILE):
            return
        try:
            with open(LOG_FILE, "rb") as file:
                file.seek(0, os.SEEK_END)
                size = file.tell()
                file.seek(max(0, size - 5000))
                text = file.read().decode("utf-8", errors="replace")
            self.set_log(text.strip())
        except Exception:
            pass

    def on_close(self) -> None:
        if read_api() is not None:
            if messagebox.askyesno("退出启动器", "监控服务仍在运行。是否同时结束监控？"):
                self.stop_monitor()
        self.close_dashboard()
        if self.monitor_log_handle is not None:
            try:
                self.monitor_log_handle.close()
            except Exception:
                pass
        self.destroy()


if __name__ == "__main__":
    if not os.path.exists(MONITOR_SCRIPT):
        messagebox.showerror("文件缺失", f"找不到主程序：\n{MONITOR_SCRIPT}")
        sys.exit(1)
    app = MonitorLauncher()
    app.mainloop()
