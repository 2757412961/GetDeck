GetDeck 本地对局工作台（Windows x64 便携版）

启动：双击 GetDeck.exe。
无需另外安装 Python、Node.js 或浏览器服务。
请先完整解压再运行；移动或分享时保留整个 GetDeck 文件夹（包括 _internal）。

使用：导入截图体验离线识别，或选择模拟器窗口并获取画面。
自动操作前先在“牌桌校准”中核对双方格子与点击位置并保存。
“窗口采集（WGC）”可在窗口失焦时获取画面或观察，模拟器窗口需保持未最小化。
遇到黑帧或兼容问题可切换“前台兼容（mss）”。“开始自动打牌”使用前台采集和鼠标操作，F8 停止。
模拟器需要在前台且不被遮挡。当前仍为工程原型，识别不全时可能中止。

用户数据：%LOCALAPPDATA%\GetDeck
启动日志：%LOCALAPPDATA%\GetDeck\application.log

百鸽卡片资料：观察和执行时在后台查询已识别卡片的效果与基础数值。
首次查询需联网，成功结果缓存 7 天；断网不阻塞原有路线。
资料写入运行目录 latest.json 的 cardKnowledge 和 events.jsonl，不代替画面证据。
缓存：%LOCALAPPDATA%\GetDeck\ygocdb-cache.json。

离线自检（不连接或操作游戏）：
GetDeck.exe --self-test C:\Temp\GetDeckCheck
成功时生成 result.json 与 window.png；失败时生成 error.txt。
