<div align="center">
  <img src="web/icon.svg" width="96" height="96" alt="WF Monitor icon">
  <h1>WF Monitor</h1>
  <p>Life support tracking for Warframe Survival missions</p>
  <p><a href="README.md">简体中文</a> · <strong>English</strong></p>
  <p>
    <img src="https://img.shields.io/badge/Windows-x64-0078D4" alt="Windows x64">
    <img src="https://img.shields.io/badge/Python-3.10-3776AB?logo=python&amp;logoColor=white" alt="Python 3.10">
    <img src="https://img.shields.io/badge/OpenCV-4.12-159D86?logo=opencv&amp;logoColor=white" alt="OpenCV 4.12">
  </p>
  <!-- Download and tutorial links -->
  <p>
    <a href="https://github.com/qiubai-lab/wareframe-survival-tracker/releases"><strong>Download for Windows</strong></a> ·
    <a href="docs/guide.en.md"><strong>User guide</strong></a> ·
    <a href="https://github.com/qiubai-lab/wareframe-survival-tracker/issues">Issues</a>
  </p>
</div>

WF Monitor reads life support, mission time and Steel Path Acolyte appearances from your game window. Start recording mid-mission, follow the chart on your phone, or revisit the moment life support hit its lowest point.

## 🌠 Preview

<p align="center">
  <img src="docs/dashboard.png" width="562" alt="WF Monitor desktop panel showing 94% life support, a 15-minute chart and mission statistics">
  <br>
  <sub>Desktop v7.5 · <a href="docs/web-desktop.png">Web dashboard</a> · <a href="docs/web-phone.png">Phone preview</a> · <a href="docs/web-light.png">Light theme</a></sub>
</p>

## ✨ Features

- **Live monitoring** — WF Monitor checks the HUD digits against the ring. Pin the panel to see the 15-minute chart and the session minimum and average.
- **Long missions** — Track mission time and recording time separately, even on runs over 1,000 minutes.
- **Acolyte log** — WF Monitor recognizes six Acolytes. Select a sighting to see the life support level and mission time at first contact.
- **Replay** — Drag through the full chart, jump to the lowest reading and inspect the matching frame if you enabled screenshots.
- **Mobile access** — Open a read-only dashboard on your local network or use a temporary link with email verification.

## 🧭 Quick start

Run the Windows executable or [start from source](docs/guide.en.md#run-from-source). Set Warframe to **Simplified Chinese** and keep the HUD visible. Select the game window, click **确认进入** (Confirm), then **开始监控** (Start). WF Monitor samples every 3 seconds by default. Open **详细监控** (Dashboard) for the full chart.

WF Monitor processes the selected window locally. It never reads game memory or sends keystrokes. Screenshot saving is off by default.
