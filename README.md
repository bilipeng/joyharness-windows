# JoyHarness for Windows

把闲置的 Nintendo Switch Joy-Con 当作 Windows 蓝牙小键盘。它是 [JoyHarness](https://github.com/yongboxia-hue/joyharness) 的 Windows 移植版：保留 macOS 原版的核心交互，用 Python + Tkinter 实现独立 GUI。

Use your idle Nintendo Switch Joy-Con as a Windows Bluetooth keypad. This is a Windows port of [JoyHarness](https://github.com/yongboxia-hue/joyharness): it keeps the core interaction of the macOS app and ships a standalone Python + Tkinter GUI.

## 功能 / Features

- 连接状态：显示左右 Joy-Con 的连接、电量和休眠状态
- 按键映射：支持单击、双击、长按三种手势，可录制快捷键、选择特殊键、内置动作和自定义脚本
- 设置：死区、轮询间隔、长按阈值、双击间隔、摇杆模式、空闲休眠
- 便携运行：单文件 exe，配置自动生成在 exe 旁

---

- Connection status for left/right Joy-Con, battery and sleep state
- Button mapping with tap, double-tap and hold gestures; record shortcuts, pick special keys, built-in actions and custom scripts
- Settings for deadzone, polling, hold threshold, double-tap timeout, stick mode and idle sleep
- Portable single-file exe with editable config created next to the executable

## 快速开始 / Quick Start

1. 从 [Releases](https://github.com/bilipeng/joyharness-windows/releases) 下载 `JoyHarness-Windows.exe`
2. 在 Windows 蓝牙设置中配对任意一只 Joy-Con
3. 双击 exe 运行，界面会显示连接状态
4. 默认情况下 `ZR/ZL` 触发 Windows 语音输入 `Win+H`

---

1. Download `JoyHarness-Windows.exe` from [Releases](https://github.com/bilipeng/joyharness-windows/releases)
2. Pair a Joy-Con in Windows Bluetooth settings
3. Double-click the exe; the window shows connection status
4. By default `ZR/ZL` triggers Windows voice typing `Win+H`

## 默认映射 / Default Mapping

| 按键 / Button | Windows 功能 / Action |
| --- | --- |
| `ZR` / `ZL` | `Win+H` 语音输入 / voice typing |
| `A` | 单击回车，长按 `Shift+Enter` / tap Enter, hold Shift+Enter |
| `B` | 退格，按住连续删 / Backspace |
| `+` / `−` | 单击 `Ctrl+V`，长按 `Alt+A` |
| `X` | 聚焦输入框（Windows 版暂为 no-op） / focus input (currently a no-op on Windows) |
| `Y` | `Alt+Tab` 切换应用 / switch apps |
| `Home` / `Capture` | `Win` |
| 摇杆 / Stick | 方向键 / arrow keys |
| 摇杆按下 / Stick press | `Ctrl+X` |

所有按键都可以在「按键」页修改。 / Every button can be changed in the Mapping page.

## 配置文件 / Configuration

首次运行后，配置会生成在 exe 同目录：

```
dist_win\
  JoyHarness-Windows.exe
  config\
    user.json
```

编辑 `user.json` 后重启应用即可生效。也可以直接在 GUI 的「设置」和「按键」页修改。

After the first run, the config file is created next to the exe as `config\user.json`. Edit and restart the app, or change it from the GUI Settings and Mapping pages.

## 从源码构建 / Build from Source

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install hidapi pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed --name JoyHarness-Windows --distpath dist_win --workpath build_gui_win --specpath build_gui_win --add-data "config;config" pyinstaller_gui_entry.py
```

## 已知限制 / Known Limitations

- macOS 的「聚焦输入框」依赖系统辅助功能，Windows 暂无通用等价实现，`X` 目前不发送按键
- 尚未提供系统托盘图标、开机自启和自动更新
- 语音识别由 Windows 或你选择的输入法完成，本应用只负责发送按键

---

- The macOS focus-input action relies on Accessibility APIs; there is no generic Windows equivalent, so `X` currently sends nothing
- No system tray icon, launch-at-login, or automatic update yet
- Speech recognition is handled by Windows or your chosen input method; this app only sends keys

## 许可 / License

本项目基于 [yongboxia-hue/joyharness](https://github.com/yongboxia-hue/joyharness)，遵循原项目的 [MIT](LICENSE) 许可。JoyHarness 与任天堂没有关联；Nintendo Switch 与 Joy-Con 是任天堂的商标。

Based on [yongboxia-hue/joyharness](https://github.com/yongboxia-hue/joyharness) and released under the same [MIT](LICENSE) license. JoyHarness is not affiliated with Nintendo; Nintendo Switch and Joy-Con are trademarks of Nintendo.
