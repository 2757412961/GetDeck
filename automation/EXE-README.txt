GetDeck 本地对局工作台（Windows x64 便携版）

启动：双击 GetDeck.exe。
无需另外安装 Python、Node.js 或浏览器服务。
请先完整解压再运行；移动或分享时保留整个 GetDeck 文件夹（包括 _internal）。

使用：导入截图体验离线识别，或选择模拟器窗口并获取画面。
自动操作前先在“牌桌校准”中核对双方格子与点击位置并保存。
“开始观察”只读画面；“开始自动打牌”才启用鼠标操作；F8 停止。
模拟器需要在前台且不被遮挡。当前仍为工程原型，识别不全时可能中止。

用户数据：%LOCALAPPDATA%\GetDeck
启动日志：%LOCALAPPDATA%\GetDeck\application.log

离线自检（不连接或操作游戏）：
GetDeck.exe --self-test C:\Temp\GetDeckCheck
成功时生成 result.json 与 window.png；失败时生成 error.txt。
