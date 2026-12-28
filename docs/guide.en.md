[← Project home](../README.en.md) · [简体中文](guide.md) / **English**

# WF Monitor user guide

WF Monitor runs on 64-bit Windows. Both the desktop panel and web dashboard use Chinese labels. The recognition templates require Warframe’s **Simplified Chinese HUD**.

## Record a run

1. Launch the Windows executable or [run from source](#run-from-source). Use windowed or borderless mode and keep the HUD visible.
2. Choose **星际战甲** or **Warframe** in the [window picker](window-picker.png). Press <kbd>F5</kbd> to refresh, then click **确认进入** (Confirm).
3. Click **开始监控** (Start). Capture begins only after this step. The first reading appears when WF Monitor recognizes **生存能力** or **维生系统** on the HUD.
4. Select **置顶** (Always on top) for the compact panel or **详细监控** (Dashboard) for the full chart. Closing the browser leaves the recording active.
5. Click **暂停** to pause, **继续** to resume the same recording, or **结束** to finish. The next recording uses the latest settings.

## Read the panel

![Desktop panel with a life support chart and an Acolyte sighting](dashboard-demo.png)

- **挂机时长** follows the in-game mission timer. **监控时长** counts recording time and excludes pauses. You can start recording mid-mission.
- **最低氧气** and **平均氧气** show the minimum and average across the full recording. The panel plots the last 15 minutes. The desktop average refreshes every minute and on pause or finish.
- **追随者到访** counts Steel Path Acolyte sightings. A name must go undetected for at least 45 seconds of monitoring before it counts again.
- **上次氧气** shows the [last valid reading in gray](oxygen-stale.png) when recognition fails. This value is never counted twice. Open **设置 → 识别详情** to inspect the HUD crop. Restore the game if minimized. If you closed it, click **重选**, choose the new window and resume.

## Review a run

Open **详细监控** and drag the chart or select **全程** for the entire session. Click **定位最低点** to [jump to the first minimum](web-minimum.png), or select an Acolyte entry to see when it appeared. Orange diamonds mark sightings. Blue dashed lines mark interpolated estimates. **回到最新** returns to live tracking.

- **v7.6 and later** — Select **历史记录** (History), then a row or **打开文件** (Open file). Replays open in a separate local tab by default. When no recording is active or paused, **同步到主面板和已共享的网页** also shows the replay on the main panel and shared pages.
- **v7.5** — Use **历史回放** while idle or after finishing. This switches any shared dashboards to the replay as well. Turn off sharing first to review privately.

Choose **仅查看记录与设置** at startup to access history without opening Warframe. Starting with v7.6.1, replays show the saved SQLite or CSV readings, including gaps and existing estimates. Images load only when you choose to view them. Live capture still checks oxygen drops and interpolates between valid readings.

## View on a phone

| Connection | Steps |
| --- | --- |
| [Same network](web-settings.png) | Under **设置 → 局域网共享**, enable **启用局域网访问**, click **应用设置** and scan the QR code. The default port is `3312`. |
| [Temporary internet link](quick-tunnel.png) | Open **手机访问**, enter one email address, choose 1 minute to 24 hours, and click **发布监控**. Scan the code and verify the same email address with the one-time code. |

LAN access uses HTTP without a login. Enable it only on a trusted network. Starting with v7.6.1, the LAN listener is off at every launch, even after upgrading from a version that enabled it. The app retains your address, port and screenshot sharing preference. Check that preference before enabling LAN access again.

Temporary links route traffic through Cloudflare. Closing the dialog leaves the link active. Click **停止发布** to stop it early, or exit WF Monitor.

## Save screenshots and recordings

In [设置 → 采样与存储](storage.png), set the sampling interval (default 3 seconds, minimum 1 second), recording folder and optional screenshot limit. Changes take effect on the next recording. Reaching the limit stops new screenshots while numeric recording continues.

**保存游戏截图** (Save screenshots) is off by default. If enabled, click a chart point to see its frame. Saved images are visible on the local dashboard by default. LAN and temporary links have separate sharing switches, both off by default. Screenshots may include names and chat.

Each run has its own folder under `%LOCALAPPDATA%\WFMonitor\records` by default. Back up `监控记录.sqlite3` and the optional `screenshots` subfolder together. Deleting a run from History permanently removes the record and its associated screenshots.

## Run from source

Use 64-bit CPython 3.10 with Tk. Run the following in PowerShell from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

To run the unit tests and build a standalone executable in `dist/`, close any running copy of the target executable first.

```powershell
.\.venv\Scripts\python.exe -m unittest -v
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.16.0
.\build.ps1
```

The build script and temporary internet access from source download the pinned Windows x64 `cloudflared` client if missing and verify its SHA-256 hash. The executable bundles the client and its [license](cloudflared-LICENSE.txt).

[Project home](../README.en.md) · [Detailed technical notes in Chinese](guide.md#实现原理)
