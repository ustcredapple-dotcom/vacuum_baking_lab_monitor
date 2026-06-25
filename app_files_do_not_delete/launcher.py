# -*- coding: utf-8 -*-
"""
Graphical launcher for the CYMP 103C vacuum bake monitor.

This file intentionally uses only Python standard-library modules so it can run
on a fresh Windows lab computer after Python 3.11 is installed.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import zipfile
from tkinter import messagebox, ttk
from urllib.error import URLError
from urllib.request import urlopen, urlretrieve


APP_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(APP_DIR)
MONITOR_SCRIPT = os.path.join(APP_DIR, "lab_monitor_master.py")
PYTHON_LAUNCHER = "py"
PYTHON_VERSION = "-3.11"
DASHBOARD_URL = "http://127.0.0.1:5000"
API_URL = f"{DASHBOARD_URL}/api/data"
NGROK_API_URL = "http://127.0.0.1:4040/api/tunnels"
LOG_FILE = os.path.join(APP_DIR, "launcher_monitor.log")
NGROK_LOG_FILE = os.path.join(APP_DIR, "launcher_ngrok.log")
NGROK_CONFIG_FILE = os.path.join(APP_DIR, "ngrok_config_local.yml")
NGROK_DOWNLOAD_URL = "https://bin.equinox.io/c/bNyj1mQVY4c/ngrok-v3-stable-windows-amd64.zip"
NGROK_EXE = os.path.join(APP_DIR, "ngrok.exe")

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


def read_ngrok_api() -> dict | None:
    try:
        with urlopen(NGROK_API_URL, timeout=1.2) as response:
            return json.loads(response.read().decode("utf-8"))
    except (OSError, URLError, json.JSONDecodeError):
        return None


def get_ngrok_public_url() -> str | None:
    data = read_ngrok_api()
    if not data:
        return None
    tunnels = data.get("tunnels") or []
    https_urls = [t.get("public_url") for t in tunnels if str(t.get("public_url", "")).startswith("https://")]
    http_urls = [t.get("public_url") for t in tunnels if str(t.get("public_url", "")).startswith("http://")]
    return next((url for url in https_urls + http_urls if url), None)


def find_ngrok_exe() -> str | None:
    candidates = [
        NGROK_EXE,
        os.path.join(ROOT_DIR, "ngrok.exe"),
        shutil.which("ngrok") or "",
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return None


def read_first_existing_text(paths: list[str]) -> str:
    for path in paths:
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8-sig") as file:
                text = file.read().strip()
            if text:
                return text
        except OSError:
            continue
    return ""


def read_ngrok_token() -> str:
    token = os.getenv("NGROK_AUTHTOKEN", "").strip()
    if token:
        return token
    return read_first_existing_text(
        [
            os.path.join(ROOT_DIR, "key", "ngrok Authtoken.txt"),
            os.path.join(ROOT_DIR, "key", "ngrok_authtoken.txt"),
            os.path.join(ROOT_DIR, "key", "ngrok_token.txt"),
            os.path.join(APP_DIR, "key", "ngrok Authtoken.txt"),
            os.path.join(APP_DIR, "key", "ngrok_authtoken.txt"),
            os.path.join(APP_DIR, "key", "ngrok_token.txt"),
        ]
    )


def preferred_ngrok_urls() -> list[str]:
    configured = os.getenv("LAB_MONITOR_NGROK_URL", "").strip()
    if not configured:
        configured = read_first_existing_text(
            [
                os.path.join(ROOT_DIR, "key", "ngrok domain.txt"),
                os.path.join(ROOT_DIR, "key", "ngrok_domain.txt"),
                os.path.join(ROOT_DIR, "key", "ngrok url.txt"),
                os.path.join(ROOT_DIR, "key", "ngrok_url.txt"),
            ]
        )

    urls: list[str] = []
    if configured:
        urls.append(configured)
    urls.extend(
        [
            "https://vacuum-monitor.ngrok-free.app",
            "https://lab-vacuum-monitor.ngrok-free.app",
            "https://vacuum-baking-monitor.ngrok-free.app",
        ]
    )

    normalized: list[str] = []
    for url in urls:
        url = url.strip()
        if not url:
            continue
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        if url not in normalized:
            normalized.append(url)
    return normalized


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


def download_ngrok() -> tuple[bool, str]:
    try:
        zip_path = os.path.join(tempfile.gettempdir(), "ngrok-v3-stable-windows-amd64.zip")
        urlretrieve(NGROK_DOWNLOAD_URL, zip_path)
        with zipfile.ZipFile(zip_path) as archive:
            archive.extract("ngrok.exe", APP_DIR)
        try:
            os.remove(zip_path)
        except OSError:
            pass
        return True, "ngrok.exe 已下载到程序目录"
    except Exception as exc:
        return False, f"ngrok 下载失败：{exc}"


def write_ngrok_config(token: str) -> None:
    with open(NGROK_CONFIG_FILE, "w", encoding="utf-8") as file:
        file.write('version: "3"\n')
        file.write("agent:\n")
        file.write(f"  authtoken: {token}\n")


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
        self.geometry("820x610")
        self.minsize(760, 540)

        self.monitor_process: subprocess.Popen | None = None
        self.monitor_log_handle = None
        self.ngrok_process: subprocess.Popen | None = None
        self.ngrok_log_handle = None
        self.browser_process: subprocess.Popen | None = None
        self.public_url: str | None = get_ngrok_public_url()
        self.ngrok_message = "尚未启动"
        self.starting = False
        self.ngrok_starting = False

        self._build_ui()
        self.after(300, self.refresh_status)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=16)
        root.pack(fill="both", expand=True)

        title = ttk.Label(root, text="CYMP 103C 真空烘烤监控启动器", font=("Microsoft YaHei UI", 18, "bold"))
        title.pack(anchor="w")
        subtitle = ttk.Label(root, text="启动监控、打开网页、结束服务，并查看温度模块、相机、舵机、邮件和公网访问状态。")
        subtitle.pack(anchor="w", pady=(4, 14))

        button_bar = ttk.Frame(root)
        button_bar.pack(fill="x", pady=(0, 14))

        self.start_button = ttk.Button(button_bar, text="启动监控并打开网页", command=self.start_monitor)
        self.start_button.pack(side="left", padx=(0, 8))

        self.open_button = ttk.Button(button_bar, text="打开本地网页", command=self.open_dashboard)
        self.open_button.pack(side="left", padx=(0, 8))

        self.ngrok_button = ttk.Button(button_bar, text="启动 Ngrok", command=self.start_ngrok)
        self.ngrok_button.pack(side="left", padx=(0, 8))

        self.open_public_button = ttk.Button(button_bar, text="打开公网网页", command=self.open_public_dashboard)
        self.open_public_button.pack(side="left", padx=(0, 8))

        self.stop_button = ttk.Button(button_bar, text="结束监控并关闭网页", command=self.stop_monitor)
        self.stop_button.pack(side="left", padx=(0, 8))

        self.install_button = ttk.Button(button_bar, text="安装/修复依赖", command=self.install_dependencies)
        self.install_button.pack(side="right")

        status_box = ttk.LabelFrame(root, text="设备与服务状态", padding=12)
        status_box.pack(fill="x")

        self.rows = {
            "web": StatusRow(status_box, 0, "网页服务"),
            "public": StatusRow(status_box, 1, "公网访问"),
            "temp": StatusRow(status_box, 2, "温度采集模块"),
            "camera": StatusRow(status_box, 3, "相机 / OCR"),
            "serial": StatusRow(status_box, 4, "舵机串口"),
            "email": StatusRow(status_box, 5, "邮件报警"),
            "pressure": StatusRow(status_box, 6, "复合规真空度"),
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

            public_url = self.ensure_ngrok_running()

            if read_api() is not None:
                self.after(0, self.append_log, "监控服务已经在运行，正在打开网页。")
                self.after(0, self.open_dashboard)
                return

            self.monitor_log_handle = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
            self.monitor_log_handle.write("\n\n===== launcher start %s =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))

            env = os.environ.copy()
            if public_url:
                env["LAB_MONITOR_SITE_URL"] = public_url

            self.monitor_process = subprocess.Popen(
                [PYTHON_LAUNCHER, PYTHON_VERSION, MONITOR_SCRIPT],
                cwd=APP_DIR,
                stdout=self.monitor_log_handle,
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW,
                env=env,
            )
            self.after(0, self.append_log, "监控服务已启动，等待网页服务就绪。")

            deadline = time.time() + 18
            while time.time() < deadline:
                if self.monitor_process.poll() is not None:
                    self.after(0, self.append_log, "监控进程已退出，请查看日志。")
                    return
                if read_api() is not None:
                    if public_url:
                        self.after(0, self.append_log, f"公网网址：{public_url}")
                    self.after(0, self.append_log, "网页服务已就绪，正在打开本地 dashboard。")
                    self.after(0, self.open_dashboard)
                    return
                time.sleep(0.5)
            self.after(0, self.append_log, "网页服务启动较慢，请稍等后点“打开本地网页”或查看日志。")
        finally:
            self.starting = False
            self.after(0, self.start_button.configure, {"state": "normal"})

    def start_ngrok(self) -> None:
        if self.ngrok_starting:
            return
        self.ngrok_starting = True
        self.ngrok_button.configure(state="disabled")
        threading.Thread(target=self._start_ngrok_worker, daemon=True).start()

    def _start_ngrok_worker(self) -> None:
        try:
            public_url = self.ensure_ngrok_running()
            if public_url:
                self.after(0, self.append_log, f"Ngrok 已启动：{public_url}")
                if read_api() is None:
                    self.after(0, self.append_log, "提示：本地网页服务还没启动，公网网址会在启动监控后正常显示页面。")
            else:
                self.after(0, self.append_log, "Ngrok 未能启动，请查看公网访问状态和 launcher_ngrok.log。")
        finally:
            self.ngrok_starting = False
            self.after(0, self.ngrok_button.configure, {"state": "normal"})

    def ensure_ngrok_running(self) -> str | None:
        existing = get_ngrok_public_url()
        if existing:
            self.public_url = existing
            self.ngrok_message = f"在线：{existing}"
            return existing

        token = read_ngrok_token()
        if not token:
            self.ngrok_message = "未找到 key\\ngrok Authtoken.txt"
            self.after(0, self.append_log, "未找到 ngrok authtoken，将只启动本地网页。")
            return None

        ngrok_exe = find_ngrok_exe()
        if not ngrok_exe:
            self.after(0, self.append_log, "未找到 ngrok.exe，正在自动下载。")
            ok, message = download_ngrok()
            self.after(0, self.append_log, message)
            if not ok:
                self.ngrok_message = message
                return None
            ngrok_exe = find_ngrok_exe()
            if not ngrok_exe:
                self.ngrok_message = "ngrok.exe 下载后仍未找到"
                return None

        preferred = preferred_ngrok_urls()
        for public_url in preferred:
            result = self._try_start_ngrok(ngrok_exe, token, public_url)
            if result:
                self.public_url = result
                self.ngrok_message = f"在线：{result}"
                if result != public_url:
                    self.after(0, self.append_log, f"固定网址 {public_url} 不可用，已使用：{result}")
                return result
            self.stop_ngrok()

        result = self._try_start_ngrok(ngrok_exe, token, None)
        if result:
            self.public_url = result
            self.ngrok_message = f"在线：{result}"
            self.after(0, self.append_log, "固定名字不可用，已使用 ngrok 分配的临时公网网址。")
            return result

        self.ngrok_message = "启动失败，请查看 launcher_ngrok.log"
        return None

    def _try_start_ngrok(self, ngrok_exe: str, token: str, public_url: str | None) -> str | None:
        write_ngrok_config(token)
        args = [
            ngrok_exe,
            "http",
            "5000",
            "--config",
            NGROK_CONFIG_FILE,
            "--log",
            "stdout",
            "--log-format",
            "json",
        ]
        if public_url:
            args.extend(["--url", public_url])

        self.ngrok_log_handle = open(NGROK_LOG_FILE, "a", encoding="utf-8", buffering=1)
        self.ngrok_log_handle.write("\n\n===== ngrok start %s =====\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        self.ngrok_log_handle.write("requested_url=%s\n" % (public_url or "random"))

        try:
            self.ngrok_process = subprocess.Popen(
                args,
                cwd=APP_DIR,
                stdout=self.ngrok_log_handle,
                stderr=subprocess.STDOUT,
                creationflags=CREATE_NO_WINDOW,
            )
        except Exception as exc:
            self.ngrok_message = f"启动失败：{exc}"
            return None

        deadline = time.time() + 10
        while time.time() < deadline:
            found = get_ngrok_public_url()
            if found:
                return found
            if self.ngrok_process.poll() is not None:
                return None
            time.sleep(0.5)
        return None

    def open_dashboard(self) -> None:
        self.open_url(DASHBOARD_URL)

    def open_public_dashboard(self) -> None:
        url = self.public_url or get_ngrok_public_url()
        if not url:
            messagebox.showwarning("公网网址未就绪", "请先点击“启动监控并打开网页”，等待公网访问状态变为在线。")
            return
        self.open_url(url)

    def open_url(self, url: str) -> None:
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
                            f"--app={url}",
                            "--new-window",
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=CREATE_NO_WINDOW,
                    )
                else:
                    import webbrowser

                    webbrowser.open(url)
                return
            except Exception as exc:
                self.append_log(f"无法用 Edge app 模式打开网页，将使用默认浏览器：{exc}")

        import webbrowser

        webbrowser.open(url)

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
        self.stop_ngrok()
        self.append_log("已发送结束监控指令。")

    def stop_ngrok(self) -> None:
        if self.ngrok_process is not None and self.ngrok_process.poll() is None:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(self.ngrok_process.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                    timeout=10,
                )
            except Exception:
                try:
                    self.ngrok_process.terminate()
                except Exception:
                    pass
        self.ngrok_process = None
        self.public_url = None
        self.ngrok_message = "已停止"
        if self.ngrok_log_handle is not None:
            try:
                self.ngrok_log_handle.close()
            except Exception:
                pass
            self.ngrok_log_handle = None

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

        ngrok_url = get_ngrok_public_url()
        if ngrok_url:
            self.public_url = ngrok_url
            self.ngrok_message = f"在线：{ngrok_url}"
            self.rows["public"].set("ok", self.ngrok_message)
        elif read_ngrok_token():
            self.rows["public"].set("warn", self.ngrok_message)
        else:
            self.rows["public"].set("unknown", "未配置：key\\ngrok Authtoken.txt")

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
        if self.ngrok_log_handle is not None:
            try:
                self.ngrok_log_handle.close()
            except Exception:
                pass
        self.destroy()


if __name__ == "__main__":
    if not os.path.exists(MONITOR_SCRIPT):
        messagebox.showerror("文件缺失", f"找不到主程序：\n{MONITOR_SCRIPT}")
        sys.exit(1)
    app = MonitorLauncher()
    app.mainloop()
