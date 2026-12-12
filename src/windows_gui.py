"""Windows desktop GUI for JoyHarness.

Runs the existing Python runtime in-process and exposes the macOS app's core
features: connection status, controller battery, pause/resume, button mapping
editing, settings, custom scripts, and about information.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import keyboard_output
from .config_loader import (
    WINDOWS_CONFIG_PATH,
    get_platform_config_path,
    load_config,
    save_config,
)
from .constants import BUTTON_NAMES, BUTTON_NAMES_LEFT, MODE_LABELS
from .process_guard import SingleInstanceLock
from .runtime import JoyHarnessRuntime
from .runtime_ipc import IPC_DIR, PAUSE_FILE


BG = "#f5f6f8"
SIDEBAR_BG = "#eceef2"
CARD_BG = "#ffffff"
BORDER = "#d8dbe1"
TEXT = "#1f2328"
MUTED = "#6b7280"
BLUE = "#2563eb"
BLUE_BG = "#e8effd"
GREEN = "#16a34a"
ORANGE = "#d97706"
RED = "#dc2626"
GRAY = "#9ca3af"


BUTTON_ORDER = {
    "single_right": ["R", "Plus", "Y", "SL", "Home", "ZR", "X", "A", "SR", "B", "RStick"],
    "single_left": ["L", "ZL", "Minus", "LStick", "X", "Y", "SR", "A", "B", "SL", "Capture"],
}

BUTTON_DISPLAY = {
    "Plus": "+",
    "Minus": "−",
    "RStick": "摇杆",
    "LStick": "摇杆",
    "Capture": "截图",
}

ACTION_NAMES = {
    "disabled": "未设置",
    "app_switch_mode": "切换应用",
    "window_switch": "切换窗口",
    "focus_input": "聚焦输入框",
    "screenshot": "截图",
    "window_picker": "选择窗口",
    "script": "自定义脚本",
    "macro": "执行宏",
    "exec": "运行命令",
}

KEY_LABELS = {
    "ctrl": "Ctrl",
    "alt": "Alt",
    "alt_r": "Alt",
    "shift": "Shift",
    "cmd": "Ctrl",
    "win": "Win",
    "enter": "Enter",
    "escape": "Esc",
    "backspace": "Backspace",
    "delete": "Delete",
    "tab": "Tab",
    "space": "Space",
    "up": "↑",
    "down": "↓",
    "left": "←",
    "right": "→",
    "home": "Home",
    "end": "End",
    "page_up": "Page Up",
    "page_down": "Page Down",
    "caps_lock": "Caps Lock",
    "print_screen": "Print Screen",
    "fn": "Fn",
}


def key_label(key: str) -> str:
    key = key.lower().strip()
    if key in KEY_LABELS:
        return KEY_LABELS[key]
    if len(key) == 1:
        return key.upper()
    return key


def shortcut_text(keys: list[str]) -> str:
    return "+".join(key_label(key) for key in keys)


def mapping_summary(mapping: dict | None, scripts: dict | None = None) -> str:
    if not isinstance(mapping, dict):
        return ACTION_NAMES["disabled"]
    action = mapping.get("action")
    scripts = scripts or {}

    if action == "passthrough":
        keys = mapping.get("keys") or []
        return shortcut_text(keys) if keys else ACTION_NAMES["disabled"]

    if action == "script":
        script_id = mapping.get("script_id", "")
        definition = scripts.get(script_id) if isinstance(scripts, dict) else None
        if isinstance(definition, dict) and definition.get("name"):
            return f"脚本：{definition['name']}"
        return ACTION_NAMES["script"]

    if action == "short_long":
        short = _slot_summary(mapping.get("short"), scripts)
        long = _slot_summary(mapping.get("long"), scripts)
        return f"单击 {short} · 长按 {long}"

    if action == "double_tap":
        single = _slot_summary(mapping.get("single"), scripts)
        double = _slot_summary(mapping.get("double"), scripts)
        return f"单击 {single} · 双击 {double}"

    if action == "multi_trigger":
        tap = _slot_summary(mapping.get("tap"), scripts)
        double = _slot_summary(mapping.get("double"), scripts)
        hold = _slot_summary(mapping.get("hold"), scripts)
        return f"单击 {tap} · 双击 {double} · 长按 {hold}"

    return ACTION_NAMES.get(action, action or ACTION_NAMES["disabled"])


def _slot_summary(slot: dict | None, scripts: dict) -> str:
    if not isinstance(slot, dict):
        return ACTION_NAMES["disabled"]
    keys = slot.get("keys")
    if isinstance(keys, list) and keys:
        return shortcut_text(keys)
    action = slot.get("action")
    if action == "script":
        script_id = slot.get("script_id", "")
        definition = scripts.get(script_id) if isinstance(scripts, dict) else None
        if isinstance(definition, dict) and definition.get("name"):
            return f"脚本：{definition['name']}"
    return ACTION_NAMES.get(action, action or ACTION_NAMES["disabled"])


def parse_shortcut(text: str) -> list[str]:
    """Parse `Ctrl+Shift+P` style text into canonical key names."""
    replacements = {
        "command": "ctrl",
        "control": "ctrl",
        "option": "alt",
        "windows": "win",
        "win": "win",
        "return": "enter",
        "esc": "escape",
        "page up": "page_up",
        "page down": "page_down",
        "⌘": "ctrl",
        "⌃": "ctrl",
        "⌥": "alt",
        "⇧": "shift",
        "↩": "enter",
        "⌫": "backspace",
        "⌦": "delete",
        "↑": "up",
        "↓": "down",
        "←": "left",
        "→": "right",
    }
    value = text.strip().lower()
    for source, target in replacements.items():
        value = value.replace(source, f" {target} ")
    tokens = [part for part in value.replace("+", " ").replace(",", " ").split() if part]
    if not tokens:
        raise ValueError("请输入一个快捷键")

    modifiers = {"ctrl", "alt", "alt_r", "shift", "win", "fn"}
    regular = []
    result = []
    for token in tokens:
        canonical = keyboard_output.normalize_key(token)
        if not keyboard_output.is_valid_key(canonical):
            raise ValueError(f"不支持按键：{token}")
        if canonical in modifiers:
            if canonical not in result:
                result.append(canonical)
        else:
            regular.append(canonical)
    if len(regular) > 1:
        raise ValueError("一个快捷键只能包含一个普通按键")
    result.extend(regular)
    if not result:
        raise ValueError("请输入一个快捷键")
    return result


def _keysym_to_key(event: tk.Event) -> str | None:
    keysym = event.keysym.lower()
    special = {
        "return": "enter",
        "escape": "escape",
        "tab": "tab",
        "space": "space",
        "backspace": "backspace",
        "delete": "delete",
        "up": "up",
        "down": "down",
        "left": "left",
        "right": "right",
        "home": "home",
        "end": "end",
        "prior": "page_up",
        "next": "page_down",
    }
    if keysym in special:
        return special[keysym]
    if keysym.startswith("f") and keysym[1:].isdigit() and 1 <= int(keysym[1:]) <= 20:
        return keysym
    char = event.char
    if char and char.isprintable() and not char.isspace():
        if len(char) == 1 and char.isalnum():
            return char.lower()
    return None


class WindowsGuiApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("JoyHarness for Windows")
        self.root.geometry("980x640")
        self.root.minsize(820, 560)
        self.root.configure(bg=BG)

        self.lock = SingleInstanceLock(IPC_DIR / "runtime.lock")
        if not self.lock.acquire():
            messagebox.showinfo("JoyHarness", "JoyHarness 已经在运行了。")
            self.root.destroy()
            return

        self.config_path = get_platform_config_path()
        try:
            self.config = load_config(self.config_path)
        except Exception as error:
            messagebox.showerror("JoyHarness", f"读取配置失败：\n{error}")
            self.root.destroy()
            return

        self.runtime = JoyHarnessRuntime(
            self.config,
            pairing_instructions=self._pairing_instructions,
            output=self._runtime_log,
            config_path=self.config_path,
        )
        self.log_lines: list[str] = []
        self.runtime.start()

        self.selected_page = "connection"
        self.mapping_side = "single_right"
        self._preview_signature: tuple | None = None
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self._quit)
        self._poll_status()

    def _pairing_instructions(self) -> str:
        return "在 Windows 蓝牙设置里配对 Joy-Con，然后回到本窗口。"

    def _runtime_log(self, message: str) -> None:
        if not isinstance(message, str):
            message = str(message)
        self.log_lines.append(message)
        del self.log_lines[:-200]

    def _build_ui(self) -> None:
        self.sidebar = tk.Frame(self.root, bg=SIDEBAR_BG, width=210)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        brand = tk.Frame(self.sidebar, bg=SIDEBAR_BG)
        brand.pack(fill="x", padx=18, pady=(24, 22))
        tk.Label(brand, text="JoyHarness", bg=SIDEBAR_BG, fg=TEXT, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        tk.Label(brand, text="Joy-Con 快捷键", bg=SIDEBAR_BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")

        self.page_buttons: dict[str, tk.Button] = {}
        for page, title in [("connection", "连接"), ("mapping", "按键"), ("settings", "设置"), ("about", "关于")]:
            button = tk.Button(
                self.sidebar,
                text=title,
                command=lambda name=page: self.show_page(name),
                relief="flat",
                anchor="w",
                bg=SIDEBAR_BG,
                fg=TEXT,
                activebackground=BLUE_BG,
                activeforeground=BLUE,
                font=("Segoe UI", 10, "bold"),
                padx=18,
                pady=10,
                bd=0,
            )
            button.pack(fill="x", padx=10, pady=2)
            self.page_buttons[page] = button

        self.sidebar_status = tk.Label(
            self.sidebar,
            text="",
            bg=SIDEBAR_BG,
            fg=MUTED,
            justify="left",
            font=("Segoe UI", 9),
            anchor="w",
        )
        self.sidebar_status.pack(side="bottom", fill="x", padx=18, pady=16)

        self.content = tk.Frame(self.root, bg=BG)
        self.content.pack(side="left", fill="both", expand=True)

        self.pages: dict[str, tk.Frame] = {}
        for page in ("connection", "mapping", "settings", "about"):
            frame = tk.Frame(self.content, bg=BG)
            self.pages[page] = frame
        self._build_connection_page()
        self._build_mapping_page()
        self._build_settings_page()
        self._build_about_page()
        self.show_page("connection")

    def show_page(self, page: str) -> None:
        self.selected_page = page
        for name, button in self.page_buttons.items():
            active = name == page
            button.configure(bg=BLUE_BG if active else SIDEBAR_BG, fg=BLUE if active else TEXT)
        for name, frame in self.pages.items():
            if name == page:
                frame.pack(fill="both", expand=True)
                if name == "mapping":
                    self._refresh_mapping_list()
                elif name == "settings":
                    self._refresh_settings()
            else:
                frame.pack_forget()

    def _build_connection_page(self) -> None:
        page = self.pages["connection"]
        tk.Label(page, text="连接", bg=BG, fg=TEXT, font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=30, pady=(24, 4))
        self.connection_status = tk.Label(page, text="", bg=BG, fg=MUTED, font=("Segoe UI", 10), anchor="w")
        self.connection_status.pack(fill="x", padx=30)

        devices = tk.Frame(page, bg=BG)
        devices.pack(fill="x", padx=30, pady=18)
        self.left_card, self.left_status, self.left_battery = self._controller_card(devices, "左手柄")
        self.left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.right_card, self.right_status, self.right_battery = self._controller_card(devices, "右手柄")
        self.right_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        devices.grid_columnconfigure(0, weight=1)
        devices.grid_columnconfigure(1, weight=1)

        response = tk.Frame(page, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
        response.pack(fill="x", padx=30, pady=(0, 12))
        tk.Label(response, text="按键响应", bg=CARD_BG, fg=TEXT, font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        self.response_detail = tk.Label(response, text="", bg=CARD_BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.response_detail.pack(fill="x", padx=14, pady=(0, 10))
        self.pause_button = tk.Button(response, text="暂停响应", command=self.toggle_paused, relief="flat", bg=BLUE, fg="white", activebackground=BLUE, padx=14, pady=6)
        self.pause_button.pack(anchor="w", padx=14, pady=(0, 12))

        tk.Label(page, text="常用按键", bg=BG, fg=TEXT, font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=30, pady=(6, 4))
        self.preview = tk.Frame(page, bg=BG)
        self.preview.pack(fill="both", expand=True, padx=30, pady=(0, 16))

    def _controller_card(self, parent: tk.Widget, title: str):
        card = tk.Frame(parent, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
        tk.Label(card, text=title, bg=CARD_BG, fg=TEXT, font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(14, 2))
        status = tk.Label(card, text="未连接", bg=CARD_BG, fg=GRAY, font=("Segoe UI", 10))
        status.pack(anchor="w", padx=14)
        battery = tk.Label(card, text="", bg=CARD_BG, fg=MUTED, font=("Segoe UI", 9))
        battery.pack(anchor="w", padx=14, pady=(2, 14))
        return card, status, battery

    def _build_mapping_page(self) -> None:
        page = self.pages["mapping"]
        header = tk.Frame(page, bg=BG)
        header.pack(fill="x", padx=30, pady=(24, 10))
        tk.Label(header, text="按键", bg=BG, fg=TEXT, font=("Segoe UI", 18, "bold")).pack(side="left")
        self.mapping_side_var = tk.StringVar(value="single_right")
        for value, title in [("single_right", "右手柄"), ("single_left", "左手柄")]:
            tk.Radiobutton(
                header,
                text=title,
                value=value,
                variable=self.mapping_side_var,
                command=self._refresh_mapping_list,
                bg=BG,
                fg=TEXT,
                selectcolor=BG,
                activebackground=BG,
                font=("Segoe UI", 10),
            ).pack(side="left", padx=12)
        self.mapping_list = tk.Frame(page, bg=BG)
        self.mapping_list.pack(fill="both", expand=True, padx=30, pady=(0, 16))

    def _build_settings_page(self) -> None:
        page = self.pages["settings"]
        tk.Label(page, text="设置", bg=BG, fg=TEXT, font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=30, pady=(24, 4))
        form = tk.Frame(page, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
        form.pack(fill="both", expand=True, padx=30, pady=(10, 16))

        self.settings_vars: dict[str, tk.Variable] = {}
        rows = [
            ("deadzone", "摇杆死区", "0.00 - 0.99"),
            ("poll_interval", "轮询间隔（秒）", "0.001 - 1.0"),
            ("long_press_threshold", "长按阈值（秒）", "0.05 - 10"),
            ("double_tap_timeout", "双击间隔（秒）", "0.05 - 10"),
        ]
        for row_index, (key, label, hint) in enumerate(rows):
            tk.Label(form, text=label, bg=CARD_BG, fg=TEXT, font=("Segoe UI", 10)).grid(row=row_index, column=0, sticky="w", padx=14, pady=8)
            var = tk.StringVar()
            self.settings_vars[key] = var
            tk.Entry(form, textvariable=var, width=14).grid(row=row_index, column=1, sticky="w", padx=6, pady=8)
            tk.Label(form, text=hint, bg=CARD_BG, fg=MUTED, font=("Segoe UI", 9)).grid(row=row_index, column=2, sticky="w", padx=6, pady=8)

        self.settings_vars["stick_mode"] = tk.StringVar(value="4dir")
        tk.Label(form, text="摇杆方向", bg=CARD_BG, fg=TEXT, font=("Segoe UI", 10)).grid(row=4, column=0, sticky="w", padx=14, pady=8)
        ttk.Combobox(form, textvariable=self.settings_vars["stick_mode"], values=["4dir", "8dir"], state="readonly", width=12).grid(row=4, column=1, sticky="w", padx=6, pady=8)

        self.settings_vars["idle_sleep_minutes"] = tk.StringVar(value="10")
        tk.Label(form, text="空闲休眠（分钟）", bg=CARD_BG, fg=TEXT, font=("Segoe UI", 10)).grid(row=5, column=0, sticky="w", padx=14, pady=8)
        ttk.Combobox(form, textvariable=self.settings_vars["idle_sleep_minutes"], values=["0", "5", "10", "20", "30", "60"], state="readonly", width=12).grid(row=5, column=1, sticky="w", padx=6, pady=8)

        for key, label in [
            ("stick_enabled", "启用摇杆"),
            ("idle_sleep_imu_enabled", "握在手里时不休眠"),
            ("idle_sleep_buzz_enabled", "休眠前震动提醒"),
        ]:
            self.settings_vars[key] = tk.BooleanVar()
        for index, (key, label) in enumerate([
            ("stick_enabled", "启用摇杆"),
            ("idle_sleep_imu_enabled", "握在手里时不休眠"),
            ("idle_sleep_buzz_enabled", "休眠前震动提醒"),
        ]):
            tk.Checkbutton(form, text=label, variable=self.settings_vars[key], bg=CARD_BG, fg=TEXT, activebackground=CARD_BG).grid(row=6 + index, column=0, columnspan=3, sticky="w", padx=14, pady=4)

        buttons = tk.Frame(form, bg=CARD_BG)
        buttons.grid(row=9, column=0, columnspan=3, sticky="w", padx=14, pady=14)
        tk.Button(buttons, text="保存设置", command=self.save_settings, relief="flat", bg=BLUE, fg="white", activebackground=BLUE, padx=14, pady=6).pack(side="left")
        tk.Button(buttons, text="管理脚本", command=self.open_script_manager, relief="flat", bg=BLUE_BG, fg=BLUE, activebackground=BLUE_BG, padx=14, pady=6).pack(side="left", padx=8)

    def _build_about_page(self) -> None:
        page = self.pages["about"]
        tk.Label(page, text="关于", bg=BG, fg=TEXT, font=("Segoe UI", 18, "bold")).pack(anchor="w", padx=30, pady=(24, 8))
        text = (
            "JoyHarness for Windows\n\n"
            "把闲置的 Joy-Con 当作 Windows 蓝牙小键盘。\n"
            "本版本由 macOS 原版移植，基于 Python runtime 和 Tkinter。\n\n"
            "原项目：https://github.com/yongboxia-hue/joyharness\n\n"
            "说明：语音识别由系统或你选择的输入法完成，本应用只负责发送按键。"
        )
        tk.Label(page, text=text, bg=BG, fg=TEXT, justify="left", font=("Segoe UI", 10)).pack(anchor="w", padx=30, pady=10)

    def _poll_status(self) -> None:
        if not self.runtime or not self.runtime.started:
            self.root.after(500, self._poll_status)
            return

        mode = self.runtime.connection_mode
        left = self.runtime.raw_reader_left
        right = self.runtime.raw_reader
        paused = bool(getattr(self.runtime.key_mapper, "paused", False))

        self._update_controller(self.left_card, self.left_status, self.left_battery, left)
        self._update_controller(self.right_card, self.right_status, self.right_battery, right)

        if mode == "dual":
            mode_text = "左右手柄都连上了"
        elif mode == "single_left":
            mode_text = "左手柄已连接"
        elif mode == "single_right":
            mode_text = "右手柄已连接"
        else:
            mode_text = "没有找到手柄"
        self.connection_status.configure(text=mode_text)

        if paused:
            self.response_detail.configure(text="手柄还连着，只是暂时不动作。", fg=ORANGE)
            self.pause_button.configure(text="继续响应")
        elif mode == "none":
            self.response_detail.configure(text="连上任意一只手柄就能用。", fg=MUTED)
            self.pause_button.configure(text="暂停响应", state="disabled")
        else:
            self.response_detail.configure(text="现在按手柄，Windows 就有反应。", fg=GREEN)
            self.pause_button.configure(text="暂停响应", state="normal")

        self._update_preview(mode)
        self.sidebar_status.configure(text=f"{MODE_LABELS.get(mode, mode)} · {'已暂停' if paused else '运行中'}")
        self.root.after(500, self._poll_status)

    def _update_controller(self, card, status_label, battery_label, reader) -> None:
        if reader is None:
            return
        connected = bool(getattr(reader, "connected", False))
        asleep = bool(getattr(reader, "asleep", False))
        state, level = getattr(reader, "battery_state", ("disconnected", -1))
        if connected:
            status_label.configure(text="已连接", fg=GREEN)
        elif asleep:
            status_label.configure(text="已休眠 · 按一下手柄就醒", fg=BLUE)
        else:
            status_label.configure(text="未连接", fg=GRAY)
        if connected and level >= 0:
            battery_text = f"电量 {min(level, 4)}/4"
            if state == "charging":
                battery_text += " · 充电中"
            battery_label.configure(text=battery_text)
        else:
            battery_label.configure(text="")

    def _update_preview(self, mode: str) -> None:
        side = "single_right" if mode != "single_left" else "single_left"
        profile = self.config.get("profiles", {}).get(side, {})
        buttons = profile.get("mappings", {}).get("buttons", {})
        scripts = self.config.get("scripts") or {}
        order = ["X", "ZR" if side == "single_right" else "ZL", "A", "Plus" if side == "single_right" else "Minus", "B", "Y"]
        signature = tuple((button, mapping_summary(buttons.get(button), scripts)) for button in order)
        if signature == self._preview_signature:
            return
        self._preview_signature = signature
        for child in self.preview.winfo_children():
            child.destroy()
        for index, button in enumerate(order):
            mapping = buttons.get(button)
            row = tk.Frame(self.preview, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
            row.grid(row=index // 3, column=index % 3, sticky="nsew", padx=4, pady=4)
            self.preview.grid_columnconfigure(index % 3, weight=1)
            tk.Label(row, text=BUTTON_DISPLAY.get(button, button), bg=CARD_BG, fg=TEXT, font=("Segoe UI", 10, "bold"), width=10).pack(side="left", padx=10, pady=8)
            tk.Label(row, text=mapping_summary(mapping, scripts), bg=CARD_BG, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(side="left", fill="x", expand=True, padx=(0, 8))

    def toggle_paused(self) -> None:
        paused = bool(getattr(self.runtime.key_mapper, "paused", False))
        target = not paused
        self.runtime.set_paused(target)
        try:
            if target:
                PAUSE_FILE.touch()
            else:
                PAUSE_FILE.unlink(missing_ok=True)
        except OSError:
            pass

    def _refresh_mapping_list(self) -> None:
        for child in self.mapping_list.winfo_children():
            child.destroy()
        side = self.mapping_side_var.get()
        profile = self.config.get("profiles", {}).get(side, {})
        buttons = profile.get("mappings", {}).get("buttons", {})
        scripts = self.config.get("scripts") or {}
        for button in BUTTON_ORDER.get(side, []):
            mapping = buttons.get(button)
            row = tk.Frame(self.mapping_list, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
            row.pack(fill="x", pady=3)
            display = BUTTON_DISPLAY.get(button, button)
            tk.Label(row, text=display, bg=CARD_BG, fg=TEXT, font=("Segoe UI", 10, "bold"), width=10).pack(side="left", padx=12, pady=10)
            tk.Label(row, text=mapping_summary(mapping, scripts), bg=CARD_BG, fg=MUTED, font=("Segoe UI", 9), anchor="w").pack(side="left", fill="x", expand=True)
            tk.Button(row, text="编辑", command=lambda b=button, s=side: self.open_mapping_editor(s, b), relief="flat", bg=BLUE_BG, fg=BLUE, activebackground=BLUE_BG, padx=10).pack(side="right", padx=12)

    def open_mapping_editor(self, side: str, button: str) -> None:
        MappingEditorDialog(self, side, button)

    def _refresh_settings(self) -> None:
        for key in ("deadzone", "poll_interval", "long_press_threshold", "double_tap_timeout"):
            self.settings_vars[key].set(str(self.config.get(key, "")))
        self.settings_vars["stick_mode"].set(str(self.config.get("stick_mode", "4dir")))
        self.settings_vars["idle_sleep_minutes"].set(str(self.config.get("idle_sleep_minutes", 10)))
        for key in ("stick_enabled", "idle_sleep_imu_enabled", "idle_sleep_buzz_enabled"):
            self.settings_vars[key].set(bool(self.config.get(key, True)))

    def save_settings(self) -> None:
        try:
            self.config["deadzone"] = float(self.settings_vars["deadzone"].get())
            self.config["poll_interval"] = float(self.settings_vars["poll_interval"].get())
            self.config["long_press_threshold"] = float(self.settings_vars["long_press_threshold"].get())
            self.config["double_tap_timeout"] = float(self.settings_vars["double_tap_timeout"].get())
            self.config["stick_mode"] = self.settings_vars["stick_mode"].get()
            self.config["idle_sleep_minutes"] = float(self.settings_vars["idle_sleep_minutes"].get())
            self.config["stick_enabled"] = bool(self.settings_vars["stick_enabled"].get())
            self.config["idle_sleep_imu_enabled"] = bool(self.settings_vars["idle_sleep_imu_enabled"].get())
            self.config["idle_sleep_buzz_enabled"] = bool(self.settings_vars["idle_sleep_buzz_enabled"].get())
            save_config(self.config, self.config_path)
            self.runtime.reload_config()
            messagebox.showinfo("JoyHarness", "设置已保存并生效。")
        except Exception as error:
            messagebox.showerror("JoyHarness", f"保存失败：\n{error}")

    def open_script_manager(self) -> None:
        ScriptManagerDialog(self)

    def _quit(self) -> None:
        try:
            if self.runtime:
                self.runtime.stop()
        finally:
            try:
                self.lock.release()
            except Exception:
                pass
            self.root.destroy()


class MappingEditorDialog:
    def __init__(self, app: WindowsGuiApp, side: str, button: str) -> None:
        self.app = app
        self.side = side
        self.button = button
        self.top = tk.Toplevel(app.root)
        self.top.title(f"配置 {BUTTON_DISPLAY.get(button, button)}")
        self.top.configure(bg=BG)
        self.top.transient(app.root)
        self.top.grab_set()
        self._load_current()
        self._build()

    def _profile_buttons(self, config: dict) -> dict:
        return config.get("profiles", {}).get(self.side, {}).get("mappings", {}).get("buttons", {})

    def _load_current(self) -> None:
        mapping = self._profile_buttons(self.app.config).get(self.button) or {"action": "disabled"}
        action = mapping.get("action")
        self.slots = {"single": None, "double": None, "long": None}
        if action == "short_long":
            self.slots["single"] = self._slot_from_dict(mapping.get("short"))
            self.slots["long"] = self._slot_from_dict(mapping.get("long"))
        elif action == "double_tap":
            self.slots["single"] = self._slot_from_dict(mapping.get("single"))
            self.slots["double"] = self._slot_from_dict(mapping.get("double"))
        elif action == "multi_trigger":
            self.slots["single"] = self._slot_from_dict(mapping.get("tap"))
            self.slots["double"] = self._slot_from_dict(mapping.get("double"))
            self.slots["long"] = self._slot_from_dict(mapping.get("hold"))
        else:
            self.slots["single"] = self._slot_from_dict(mapping)

    def _slot_from_dict(self, value: dict | None):
        if not isinstance(value, dict):
            return None
        if isinstance(value.get("keys"), list):
            return {"type": "keys", "keys": value["keys"]}
        if value.get("action") == "script":
            return {"type": "script", "script_id": value.get("script_id", "")}
        if value.get("action"):
            return {"type": "action", "action": value["action"]}
        return None

    def _build(self) -> None:
        tk.Label(self.top, text=f"配置 {BUTTON_DISPLAY.get(self.button, self.button)}", bg=BG, fg=TEXT, font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=20, pady=(18, 2))
        tk.Label(self.top, text="右手柄" if self.side == "single_right" else "左手柄", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w", padx=20)

        self.rows: dict[str, dict] = {}
        for gesture, title in [("single", "单击"), ("double", "双击"), ("long", "长按")]:
            self._build_row(gesture, title)

        footer = tk.Frame(self.top, bg=BG)
        footer.pack(fill="x", padx=20, pady=16)
        tk.Button(footer, text="恢复推荐", command=self._restore_defaults, relief="flat", bg=BLUE_BG, fg=BLUE, activebackground=BLUE_BG).pack(side="left")
        tk.Button(footer, text="取消", command=self.top.destroy, relief="flat", bg=CARD_BG, fg=TEXT).pack(side="right", padx=(8, 0))
        tk.Button(footer, text="保存", command=self._save, relief="flat", bg=BLUE, fg="white", activebackground=BLUE).pack(side="right")
        self._refresh_rows()

    def _build_row(self, gesture: str, title: str) -> None:
        frame = tk.Frame(self.top, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
        frame.pack(fill="x", padx=20, pady=6)
        label = tk.Label(frame, text=title, bg=CARD_BG, fg=TEXT, font=("Segoe UI", 10, "bold"), width=8)
        label.pack(side="left", padx=12, pady=12)
        value = tk.Label(frame, text="", bg=CARD_BG, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        value.pack(side="left", fill="x", expand=True)
        tk.Button(frame, text="录制", command=lambda g=gesture: self._record(g), relief="flat", bg=BLUE_BG, fg=BLUE, activebackground=BLUE_BG).pack(side="left", padx=4)
        tk.Button(frame, text="选择", command=lambda g=gesture: self._choose(g), relief="flat", bg=BLUE_BG, fg=BLUE, activebackground=BLUE_BG).pack(side="left", padx=4)
        tk.Button(frame, text="清空", command=lambda g=gesture: self._clear(g), relief="flat", bg=CARD_BG, fg=MUTED).pack(side="left", padx=4)
        self.rows[gesture] = {"frame": frame, "value": value}

    def _refresh_rows(self) -> None:
        for gesture in ("single", "double", "long"):
            slot = self.slots.get(gesture)
            text = self._slot_text(slot) if slot else "未设置"
            self.rows[gesture]["value"].configure(text=text)

    def _slot_text(self, slot) -> str:
        if not slot:
            return "未设置"
        if slot["type"] == "keys":
            return shortcut_text(slot["keys"])
        if slot["type"] == "action":
            return ACTION_NAMES.get(slot["action"], slot["action"])
        if slot["type"] == "script":
            scripts = self.app.config.get("scripts") or {}
            definition = scripts.get(slot.get("script_id", "")) or {}
            return f"脚本：{definition.get('name', slot.get('script_id'))}"
        return "未设置"

    def _record(self, gesture: str) -> None:
        top = tk.Toplevel(self.top)
        top.title("录制快捷键")
        top.configure(bg=BG)
        top.geometry("320x140")
        top.transient(self.top)
        top.grab_set()
        tk.Label(top, text="按下快捷键，Esc 取消", bg=BG, fg=TEXT, font=("Segoe UI", 11)).pack(pady=20)
        state = {"recorded": False}

        def on_key(event: tk.Event) -> None:
            key = _keysym_to_key(event)
            if event.keysym.lower() == "escape":
                top.destroy()
                return
            if key is None:
                return
            if key in {"shift", "control", "alt", "win", "fn", "ctrl"}:
                return
            mods = []
            if event.state & 0x0004:
                mods.append("ctrl")
            if event.state & 0x0008:
                mods.append("alt")
            if event.state & 0x0001:
                mods.append("shift")
            self.slots[gesture] = {"type": "keys", "keys": mods + [key]}
            state["recorded"] = True
            top.destroy()

        top.bind("<KeyPress>", on_key)

    def _choose(self, gesture: str) -> None:
        menu = tk.Menu(self.top, tearoff=False)
        special = tk.Menu(menu, tearoff=False)
        for key in ["enter", "escape", "tab", "space", "backspace", "delete", "up", "down", "left", "right", "home", "end", "page_up", "page_down"]:
            special.add_command(label=key_label(key), command=lambda k=key: self._set_keys(gesture, [k]))
        menu.add_cascade(label="特殊按键", menu=special)

        modifiers = tk.Menu(menu, tearoff=False)
        for key in ["ctrl", "alt", "shift", "win"]:
            modifiers.add_command(label=key_label(key), command=lambda k=key: self._set_keys(gesture, [k]))
        menu.add_cascade(label="修饰键", menu=modifiers)

        builtins = tk.Menu(menu, tearoff=False)
        for action in ["focus_input", "app_switch_mode", "window_switch", "screenshot"]:
            builtins.add_command(label=ACTION_NAMES.get(action, action), command=lambda a=action: self._set_action(gesture, a))
        menu.add_cascade(label="内置动作", menu=builtins)

        scripts = self.app.config.get("scripts") or {}
        if scripts:
            script_menu = tk.Menu(menu, tearoff=False)
            for script_id, definition in scripts.items():
                if isinstance(definition, dict):
                    script_menu.add_command(label=definition.get("name", script_id), command=lambda s=script_id: self._set_script(gesture, s))
            menu.add_cascade(label="自定义脚本", menu=script_menu)
        try:
            menu.tk_popup(self.top.winfo_pointerx(), self.top.winfo_pointery())
        finally:
            menu.grab_release()

    def _set_keys(self, gesture: str, keys: list[str]) -> None:
        self.slots[gesture] = {"type": "keys", "keys": keys}
        self._refresh_rows()

    def _set_action(self, gesture: str, action: str) -> None:
        self.slots[gesture] = {"type": "action", "action": action}
        self._refresh_rows()

    def _set_script(self, gesture: str, script_id: str) -> None:
        self.slots[gesture] = {"type": "script", "script_id": script_id}
        self._refresh_rows()

    def _clear(self, gesture: str) -> None:
        self.slots[gesture] = None
        self._refresh_rows()

    def _restore_defaults(self) -> None:
        try:
            default_config = load_config(WINDOWS_CONFIG_PATH)
            mapping = self._profile_buttons(default_config).get(self.button) or {"action": "disabled"}
        except Exception:
            mapping = {"action": "disabled"}
        self.slots = {"single": None, "double": None, "long": None}
        action = mapping.get("action")
        if action == "short_long":
            self.slots["single"] = self._slot_from_dict(mapping.get("short"))
            self.slots["long"] = self._slot_from_dict(mapping.get("long"))
        elif action == "double_tap":
            self.slots["single"] = self._slot_from_dict(mapping.get("single"))
            self.slots["double"] = self._slot_from_dict(mapping.get("double"))
        elif action == "multi_trigger":
            self.slots["single"] = self._slot_from_dict(mapping.get("tap"))
            self.slots["double"] = self._slot_from_dict(mapping.get("double"))
            self.slots["long"] = self._slot_from_dict(mapping.get("hold"))
        else:
            self.slots["single"] = self._slot_from_dict(mapping)
        self._refresh_rows()

    def _slot_to_dict(self, slot):
        if not slot:
            return {"action": "disabled"}
        if slot["type"] == "keys":
            return {"keys": slot["keys"]}
        if slot["type"] == "action":
            return {"action": slot["action"]}
        if slot["type"] == "script":
            return {"action": "script", "script_id": slot["script_id"]}
        return {"action": "disabled"}

    def _save(self) -> None:
        single = self.slots.get("single")
        double = self.slots.get("double")
        long = self.slots.get("long")
        if double is None and long is None:
            if single and single["type"] == "keys":
                output = {"action": "passthrough", "keys": single["keys"]}
            else:
                output = self._slot_to_dict(single)
        elif long is None:
            output = {
                "action": "double_tap",
                "single": self._slot_to_dict(single),
                "double": self._slot_to_dict(double),
            }
        elif double is None:
            output = {
                "action": "short_long",
                "short": self._slot_to_dict(single),
                "long": self._slot_to_dict(long),
            }
        else:
            output = {
                "action": "multi_trigger",
                "tap": self._slot_to_dict(single),
                "double": self._slot_to_dict(double),
                "hold": self._slot_to_dict(long),
            }

        self.app.config["profiles"][self.side]["mappings"]["buttons"][self.button] = output
        try:
            save_config(self.app.config, self.app.config_path)
            self.app.runtime.reload_config()
            self.app._refresh_mapping_list()
            self.top.destroy()
        except Exception as error:
            messagebox.showerror("JoyHarness", f"保存失败：\n{error}")


class ScriptManagerDialog:
    def __init__(self, app: WindowsGuiApp) -> None:
        self.app = app
        self.top = tk.Toplevel(app.root)
        self.top.title("自定义脚本")
        self.top.geometry("720x480")
        self.top.configure(bg=BG)
        self.top.transient(app.root)
        self._build()
        self._refresh_list()

    def _build(self) -> None:
        left = tk.Frame(self.top, bg=BG)
        left.pack(side="left", fill="y", padx=(16, 8), pady=16)
        self.script_list = tk.Listbox(left, width=28, bg=CARD_BG, fg=TEXT, highlightbackground=BORDER)
        self.script_list.pack(fill="both", expand=True)
        self.script_list.bind("<<ListboxSelect>>", self._on_select)
        tk.Button(left, text="新建脚本", command=self._new_script, relief="flat", bg=BLUE, fg="white", activebackground=BLUE).pack(fill="x", pady=(8, 0))

        right = tk.Frame(self.top, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
        right.pack(side="left", fill="both", expand=True, padx=(8, 16), pady=16)

        tk.Label(right, text="名称", bg=CARD_BG, fg=TEXT, font=("Segoe UI", 9)).pack(anchor="w", padx=12, pady=(12, 2))
        self.name_var = tk.StringVar()
        tk.Entry(right, textvariable=self.name_var, width=40).pack(fill="x", padx=12)

        row = tk.Frame(right, bg=CARD_BG)
        row.pack(fill="x", padx=12, pady=8)
        tk.Label(row, text="类型", bg=CARD_BG, fg=TEXT, font=("Segoe UI", 9)).pack(side="left")
        self.kind_var = tk.StringVar(value="shell")
        ttk.Combobox(row, textvariable=self.kind_var, values=["shell", "file", "applescript"], state="readonly", width=14).pack(side="left", padx=8)
        tk.Label(row, text="超时（秒）", bg=CARD_BG, fg=TEXT, font=("Segoe UI", 9)).pack(side="left", padx=(16, 4))
        self.timeout_var = tk.StringVar(value="5")
        tk.Entry(row, textvariable=self.timeout_var, width=8).pack(side="left")

        tk.Label(right, text="脚本内容", bg=CARD_BG, fg=TEXT, font=("Segoe UI", 9)).pack(anchor="w", padx=12, pady=(8, 2))
        self.content_text = tk.Text(right, height=12, wrap="word", font=("Consolas", 9))
        self.content_text.pack(fill="both", expand=True, padx=12)

        buttons = tk.Frame(right, bg=CARD_BG)
        buttons.pack(fill="x", padx=12, pady=12)
        tk.Button(buttons, text="保存", command=self._save, relief="flat", bg=BLUE, fg="white", activebackground=BLUE).pack(side="right")
        tk.Button(buttons, text="删除", command=self._delete, relief="flat", bg=RED, fg="white", activebackground=RED).pack(side="right", padx=8)
        tk.Button(buttons, text="试运行", command=self._test, relief="flat", bg=BLUE_BG, fg=BLUE, activebackground=BLUE_BG).pack(side="right", padx=8)

        self.selected_script_id: str | None = None

    def _refresh_list(self) -> None:
        self.script_list.delete(0, tk.END)
        scripts = self.app.config.get("scripts") or {}
        for script_id, definition in scripts.items():
            if isinstance(definition, dict):
                self.script_list.insert(tk.END, definition.get("name", script_id))

    def _on_select(self, _event=None) -> None:
        selection = self.script_list.curselection()
        if not selection:
            return
        scripts = self.app.config.get("scripts") or {}
        items = [(k, v) for k, v in scripts.items() if isinstance(v, dict)]
        index = selection[0]
        if index >= len(items):
            return
        self.selected_script_id, definition = items[index]
        self.name_var.set(definition.get("name", ""))
        self.kind_var.set(definition.get("kind", "shell"))
        self.timeout_var.set(str(definition.get("timeout_seconds", 5)))
        self.content_text.delete("1.0", tk.END)
        self.content_text.insert("1.0", definition.get("content", ""))

    def _new_script(self) -> None:
        self.selected_script_id = None
        self.name_var.set("")
        self.kind_var.set("shell")
        self.timeout_var.set("5")
        self.content_text.delete("1.0", tk.END)

    def _save(self) -> None:
        name = self.name_var.get().strip()
        content = self.content_text.get("1.0", tk.END).strip()
        if not name:
            messagebox.showwarning("JoyHarness", "请给脚本起一个名字。")
            return
        if not content:
            messagebox.showwarning("JoyHarness", "请填写脚本内容。")
            return
        script_id = self.selected_script_id or f"script_{int(time.time() * 1000)}"
        try:
            timeout = float(self.timeout_var.get() or 5)
        except ValueError:
            timeout = 5.0
        self.app.config.setdefault("scripts", {})[script_id] = {
            "name": name,
            "kind": self.kind_var.get(),
            "content": content,
            "timeout_seconds": min(max(timeout, 0.5), 60),
        }
        try:
            save_config(self.app.config, self.app.config_path)
            self.selected_script_id = script_id
            self._refresh_list()
        except Exception as error:
            messagebox.showerror("JoyHarness", f"保存失败：\n{error}")

    def _delete(self) -> None:
        if not self.selected_script_id:
            return
        scripts = self.app.config.get("scripts") or {}
        scripts.pop(self.selected_script_id, None)
        self._clear_script_references(self.selected_script_id)
        try:
            save_config(self.app.config, self.app.config_path)
            self.selected_script_id = None
            self._new_script()
            self._refresh_list()
        except Exception as error:
            messagebox.showerror("JoyHarness", f"删除失败：\n{error}")

    def _clear_script_references(self, script_id: str) -> None:
        profiles = self.app.config.get("profiles") or {}
        for profile in profiles.values():
            buttons = profile.get("mappings", {}).get("buttons", {})
            for button, mapping in list(buttons.items()):
                if not isinstance(mapping, dict):
                    continue
                if mapping.get("action") == "script" and mapping.get("script_id") == script_id:
                    buttons[button] = {"action": "disabled"}
                    continue
                for slot_name in ("short", "long", "single", "double", "tap", "hold"):
                    slot = mapping.get(slot_name)
                    if isinstance(slot, dict) and slot.get("action") == "script" and slot.get("script_id") == script_id:
                        mapping[slot_name] = {"action": "disabled"}

    def _test(self) -> None:
        kind = self.kind_var.get()
        content = self.content_text.get("1.0", tk.END).strip()
        if not content:
            messagebox.showwarning("JoyHarness", "请填写脚本内容。")
            return
        try:
            if kind == "shell":
                subprocess.Popen(content, shell=True)
            elif kind == "file":
                subprocess.Popen(["cmd", "/c", "start", "", content], shell=False)
            else:
                messagebox.showinfo("JoyHarness", "AppleScript 在 Windows 上不支持。")
        except Exception as error:
            messagebox.showerror("JoyHarness", f"运行失败：\n{error}")


def main() -> None:
    if sys.platform == "win32":
        try:
            from ctypes import windll

            windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    WindowsGuiApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
