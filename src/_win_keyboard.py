"""Win32 keyboard synthesis backend.

Uses SendInput directly so the Windows build has no extra Python dependency.
The public interface is intentionally tiny: press, release, tap, combination,
type_text, release_all. Key names are the canonical names produced by
keyboard_output.normalize_key.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes


_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [
        ("ki", _KEYBDINPUT),
        ("mi", _MOUSEINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUTUNION),
    ]


_SendInput = ctypes.windll.user32.SendInput
_SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
_SendInput.restype = wintypes.UINT

_VkKeyScanW = ctypes.windll.user32.VkKeyScanW
_VkKeyScanW.argtypes = [ctypes.c_ushort]
_VkKeyScanW.restype = ctypes.c_short


_VK_MAP = {
    "backspace": 0x08,
    "tab": 0x09,
    "clear": 0x0C,
    "enter": 0x0D,
    "shift": 0x10,
    "shift_l": 0x10,
    "shift_r": 0x10,
    "ctrl": 0x11,
    "ctrl_l": 0x11,
    "ctrl_r": 0x11,
    "alt": 0x12,
    "alt_l": 0x12,
    "alt_r": 0x12,
    "pause": 0x13,
    "caps_lock": 0x14,
    "escape": 0x1B,
    "space": 0x20,
    "page_up": 0x21,
    "page_down": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "print_screen": 0x2C,
    "insert": 0x2D,
    "delete": 0x2E,
    "win": 0x5B,
    "fn": 0x5B,
    "num_lock": 0x90,
    "scroll_lock": 0x91,
    "menu": 0x5D,
}
_VK_MAP.update({f"f{index}": 0x70 + index - 1 for index in range(1, 25)})


def _send_vk(vk: int, down: bool) -> None:
    event = _INPUT(type=_INPUT_KEYBOARD)
    event.u.ki.wVk = vk
    event.u.ki.wScan = 0
    event.u.ki.dwFlags = 0 if down else _KEYEVENTF_KEYUP
    if _SendInput(1, ctypes.byref(event), ctypes.sizeof(_INPUT)) != 1:
        raise OSError(ctypes.get_last_error())


def _send_unicode_unit(unit: int, down: bool) -> None:
    event = _INPUT(type=_INPUT_KEYBOARD)
    event.u.ki.wVk = 0
    event.u.ki.wScan = unit
    event.u.ki.dwFlags = _KEYEVENTF_UNICODE | (0 if down else _KEYEVENTF_KEYUP)
    if _SendInput(1, ctypes.byref(event), ctypes.sizeof(_INPUT)) != 1:
        raise OSError(ctypes.get_last_error())


def _char_parts(key: str) -> tuple[int, tuple[int, ...]]:
    """Return (virtual-key, extra modifiers needed) for one canonical key."""
    if len(key) != 1:
        raise ValueError(f"not a single-character key: {key}")

    code = ord(key)
    scan = _VkKeyScanW(code)
    if scan == -1 or code >= 0x10000:
        return 0, (code,)

    vk = scan & 0xFF
    modifiers = []
    state = (scan >> 8) & 0xFF
    if state & 1:
        modifiers.append("shift")
    if state & 2:
        modifiers.append("ctrl")
    if state & 4:
        modifiers.append("alt")
    return vk, tuple(modifiers)


def _key_name_to_vk(key: str) -> int:
    if len(key) == 1:
        vk, _ = _char_parts(key)
        if vk:
            return vk
        raise ValueError(f"unsupported key: {key}")
    try:
        return _VK_MAP[key]
    except KeyError:
        raise ValueError(f"unsupported key: {key}") from None


def press(key: str) -> None:
    if len(key) == 1:
        _press_char(key)
        return
    _send_vk(_key_name_to_vk(key), True)


def release(key: str) -> None:
    if len(key) == 1:
        _release_char(key)
        return
    _send_vk(_key_name_to_vk(key), False)


def _press_char(key: str) -> None:
    vk, modifiers = _char_parts(key)
    if vk == 0:
        for unit in _utf16_units(key):
            _send_unicode_unit(unit, True)
        return
    for modifier in modifiers:
        _send_vk(_VK_MAP[modifier], True)
    _send_vk(vk, True)


def _release_char(key: str) -> None:
    vk, modifiers = _char_parts(key)
    if vk == 0:
        for unit in reversed(tuple(_utf16_units(key))):
            _send_unicode_unit(unit, False)
        return
    _send_vk(vk, False)
    for modifier in reversed(modifiers):
        _send_vk(_VK_MAP[modifier], False)


def _utf16_units(text: str) -> tuple[int, ...]:
    raw = text.encode("utf-16-le", "surrogatepass")
    return tuple(int.from_bytes(raw[index : index + 2], "little") for index in range(0, len(raw), 2))


def tap(key: str, duration: float = 0.02) -> None:
    press(key)
    if duration > 0:
        import time

        time.sleep(duration)
    release(key)


def combination(keys: list[str], hold: float = 0.05) -> None:
    modifiers = {
        "ctrl", "ctrl_l", "ctrl_r",
        "alt", "alt_l", "alt_r",
        "shift", "shift_l", "shift_r",
        "win", "fn", "caps_lock",
    }
    pressed = []
    try:
        for key in keys:
            if key in modifiers:
                press(key)
                pressed.append(key)
        import time

        if pressed:
            time.sleep(0.012)
        for key in keys:
            if key not in modifiers:
                tap(key, hold)
    finally:
        for key in reversed(pressed):
            release(key)


def type_text(text: str) -> None:
    units = _utf16_units(text)
    for unit in units:
        _send_unicode_unit(unit, True)
    for unit in reversed(units):
        _send_unicode_unit(unit, False)


def release_all() -> None:
    for vk in (0x11, 0x12, 0x10, 0x5B, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5):
        _send_vk(vk, False)
