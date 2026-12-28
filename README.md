<div align="center">
  <img src="web/icon.svg" width="96" height="96" alt="WF Monitor 图标">
  <h1>WF Monitor</h1>
  <p>《星际战甲》生存任务氧气监控与回放工具</p>
  <p><strong>简体中文</strong> · <a href="README.en.md">English</a></p>
  <p>
    <img src="https://img.shields.io/badge/Windows-x64-0078D4" alt="Windows x64">
    <img src="https://img.shields.io/badge/Python-3.10-3776AB?logo=python&amp;logoColor=white" alt="Python 3.10">
    <img src="https://img.shields.io/badge/OpenCV-4.12-159D86?logo=opencv&amp;logoColor=white" alt="OpenCV 4.12">
  </p>
  <!-- 下载与使用教程的跳转地址 -->
  <p>
    <a href="https://github.com/qiubai-lab/wareframe-survival-tracker/releases"><strong>下载 Windows 版</strong></a> ·
    <a href="docs/guide.md"><strong>使用教程</strong></a> ·
    <a href="https://github.com/qiubai-lab/wareframe-survival-tracker/issues">问题反馈</a>
  </p>
</div>

WF Monitor 从游戏画面中读取氧气和任务时间，在曲线上标出钢铁之路追随者到访的时刻。你可以中途开始记录，用手机查看氧气走势，任务结束后再回看氧气最低的那一刻。

## 🌠 界面预览

<p align="center">
  <img src="docs/dashboard.png" width="562" alt="WF Monitor 桌面面板，显示当前氧气 94%、最近 15 分钟的趋势和任务统计">
  <br>
  <sub>桌面面板 v7.5 · <a href="docs/web-desktop.png">网页看板</a> · <a href="docs/web-phone.png">手机预览</a> · <a href="docs/web-light.png">浅色主题</a></sub>
</p>

## ✨ 功能特性

- **实时监控**　用百分比和圆环交叉校验氧气读数。置顶面板显示最近 15 分钟的曲线和全程最低值、平均值。
- **长局计时**　分别显示游戏任务时长和实际监控时长，支持超过 1,000 分钟的生存任务。
- **追随者记录**　识别六名追随者，点击到访记录即可查看当时的氧气和任务时间。
- **历史回放**　拖动全程曲线，定位最低点。开启截图保存后，还能查看对应时刻的游戏画面。
- **手机查看**　通过局域网扫码或带邮箱验证的临时链接，在浏览器中打开只读看板。

## 🧭 快速上手

将游戏语言设为**简体中文**，保持 HUD 可见。运行 Windows 版或[从源码启动](docs/guide.md#从源码运行)，选中游戏窗口，点击「确认进入」→「开始监控」。默认每 3 秒采样一次，点击「详细监控」即可查看完整曲线。

程序在本机识别画面，不读取游戏内存，不发送按键，默认不保存截图。
