# Mojing4 Controller Mapper (暴风魔镜4 蓝牙手柄映射工具)

[English](#english) | [中文](#中文)

---

<a id="english"></a>
## English

A lightweight, no-compile **Windows** Bluetooth Low Energy (BLE) remapping utility for the **BaoFeng Mojing4 (`Mojing4`)** controller, built with **Python + `bleak` + Win32 `SendInput`**.

> Because `Mojing4` uses a custom BLE GATT service (`0xFFF0` / `0xFFF4`) instead of standard BLE HID (`0x1812`), Windows does not recognize it as a native gamepad or mouse. This tool connects directly **without OS pairing** and translates controller inputs into mouse movement, clicks, keyboard shortcuts, and action sequences.

### Features
- **Zero-Pairing BLE & Auto-Reconnect**: Connects directly via Windows WinRT (`bleak`), automatically reconnects after controller sleep, and attaches seamlessly even if Windows still caches an active `Connected` link.
- **Dual Modes (`Menu` Button Toggle + 1s OSD)**:
  - **Mouse Mode**: Dedicated 125Hz cursor movement loop with configurable **Max Speed**, **Low-End Smoothness**, **End Boost**, shared **Center/Edge Deadzones**, and a real-time **Rate Curve** graph.
  - **Keymap Mode**: 4-way virtual stick (`Up`, `Down`, `Left`, `Right`) + `OK` / `Back` with debounce, cooldown, and hold-to-repeat support.
- **Action Sequence Recorder**: Double-click any input row to start recording immediately; captures separate `key_down` / `key_up` and `mouse_down` / `mouse_up` events (supports multi-key combos like `CTRL↓ → A↓ → A↑ → B↓ → B↑ → CTRL↑`). Click **Save** to stop and save automatically.
- **Per-App Auto-Switching Profiles**: Automatically switches keymaps based on the active Windows foreground `.exe` path, with a **3-second OSD countdown** foreground window capturer and a `Default` fallback profile.
- **System Tray, Autostart & Themes**: Starts minimized to the system tray, includes a **Launch on Startup** tray toggle, **English / 简体中文** language selector, and automatic Windows Light/Dark theme detection (defaults to Dark).

### Quick Start (Windows)
1. Double-click **`setup.bat`** (automatically checks Python 3.9+, installs dependencies from `requirements.txt`, and verifies imports).
2. Run **`run.bat`** (or `main.pyw`) to launch silently into the system tray.
3. Right-click the tray icon → **Open Window** → click **Select BLE Device** and choose `Mojing4`.

### Project Structure
- `main.py` / `main.pyw` — Application entry point, 125Hz mouse loop, foreground watcher, and system tray
- `ble_worker.py` — `bleak` background BLE scanner, direct-attach fallback, and auto-reconnect
- `protocol.py` — 16-byte `0xFFF4` notification packet parser (see [`PROTOCOL.md`](PROTOCOL.md) for reverse-engineering details)
- `state_machine.py` — Mode switching, 4-way stick debounce/repeat, and non-linear mouse velocity curve
- `win_input.py` — Win32 `SendInput` injector, foreground `.exe` detector, and startup registry helper
- `config_manager.py` — Multi-profile `config.json` persistence and path matching
- `gui.py` / `osd.py` / `theme.py` / `i18n.py` — Tkinter GUI, action recorder, OSD overlay, theme, and localization
- `test_core.py` — Unit tests (`python -m unittest test_core.py -v`)

---

<a id="中文"></a>
## 中文

基于 **Python + `bleak` + Win32 `SendInput`** 的免编译 **Windows** 端 **暴风魔镜4（`Mojing4`）** 蓝牙遥控手柄映射工具。

> 由于暴风魔镜4手柄使用的是私有 BLE GATT 服务（`0xFFF0` / `0xFFF4`）而非标准 BLE HID（`0x1812`），Windows 系统原生无法将其识别为鼠标或游戏手柄。本工具支持**免配对直连**，可将摇杆与按键自由映射为鼠标移动、鼠标点击、键盘组合键或连续动作序列。

### 主要特性
- **免配对直连与断线重连**：通过 Windows 原生 WinRT（`bleak`）直连手柄，休眠唤醒后自动扫描重连；即使系统缓存了已连接链路也能直接接管。
- **双模式切换（`Menu` 键切换 + 右下角 1 秒 OSD 提示）**：
  - **鼠标模式**：125Hz 独立高帧率移动循环，支持**最大速度**、**初段平稳**、**末端加速**、全局**中位/末端死区**以及**实时速度曲线图**预览。
  - **按键映射模式**：虚拟四向摇杆（上/下/左/右）+ 确认/返回键，内置防抖过滤、冷却过滤与长按连发。
- **键鼠序列录制**：双击任意映射项直接开始录制，独立记录 `Down / Up` 事件（完美支持 `CTRL↓ → A↓ → A↑ → B↓ → B↑ → CTRL↑` 等复合操作），录制完成后直接点击 **Save** 自动停止并保存。
- **前台应用自动切换配置**：按 Windows 前台 `.exe` 路径自动切换对应配置档案，支持 **3 秒 OSD 倒计时抓取前台应用**，未匹配时自动回退到 `默认配置`。
- **托盘驻留、自启动与主题**：默认最小化到系统托盘，托盘右键支持**开机自启动**开关；主界面支持 **English / 简体中文** 下拉切换，并自动跟随 Windows 亮色/暗色主题（默认暗色）。

### 快速开始（Windows）
1. 双击运行 **`setup.bat`**（自动检测 Python 3.9+ 环境、安装 `requirements.txt` 依赖并校验模块）。
2. 双击 **`run.bat`**（或 `main.pyw`）即可无黑框后台启动到系统托盘。
3. 右键托盘图标 → **打开主界面** → 点击 **选择蓝牙设备** 选中 `Mojing4` 即可使用。

### 目录说明
- `main.py` / `main.pyw` — 主程序入口、125Hz 鼠标线程、前台窗口监控与系统托盘
- `ble_worker.py` — `bleak` 后台扫描、已连接态直连兜底与自动重连
- `protocol.py` — 16 字节 `0xFFF4` 协议解析（逆向分析细节见 [`PROTOCOL.md`](PROTOCOL.md)）
- `state_machine.py` — 双模式状态机、四向防抖/连发与非线性鼠标速度曲线
- `win_input.py` — Win32 `SendInput` 键鼠注入、前台进程路径获取与自启动注册表管理
- `config_manager.py` — 多档案 `config.json` 配置管理与路径匹配
- `gui.py` / `osd.py` / `theme.py` / `i18n.py` — 配置界面、动作录制器、OSD 提示、亮暗主题与双语支持
- `test_core.py` — 核心逻辑单元测试（`python -m unittest test_core.py -v`）
