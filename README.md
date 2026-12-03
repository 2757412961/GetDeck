# GetDeck

[![Bilibili](https://img.shields.io/badge/Bilibili-fb7299?style=flat&logo=bilibili&logoColor=white)](https://space.bilibili.com/501465442)
[![Discord](https://img.shields.io/badge/Discord-5865F2?style=flat&logo=discord&logoColor=white)](https://discord.gg/gcPUgPBGw3)

GetDeck 是一个 Master Duel 卡组截图识别，卡组码生成以及分享的工具。

上传卡组截图后GetDeck 会自动识别每张卡片以供查看，还可以一键生成卡组码，方便导入游戏使用，也能生成带二维码与卡组码的分享截图。

你可以在这里直接使用： [https://get-deck.com](https://get-deck.com)

## 主要功能
- 所有识别和处理均在本地浏览器完成，不上传图片
- 识别准确率高，速度快，支持桌面和移动端
- 支持 Master Duel 卡组码导出与分享

技术栈包括 Next.js、React、Tailwind CSS、ONNX Runtime Web、Rust WebAssembly、pHash 等。

识别流程：上传截图后，先进行图像预处理，再用 YOLO 检测卡片位置，裁剪卡图并提取感知哈希，最后与本地数据库比对，输出识别结果。

卡片哈希数据通过 CI/CD 自动生成，保证数据库及时更新。卡片图片直接从游戏资源获取，保证与游戏一致。

## 体验优化

#### 性能加载
*   通过模型持久缓存、并行加载和动态CDN选择，减少重复下载与初始化等待。
*   首屏加载优化，允许用户在模型没有完全加载时就开始上传图片和查看结果，减少等待时间。
*   区分读取本地模型、下载模型和初始化引擎，下载时显示进度。

#### 交互与操作
*   优化了画布的拖拽与缩放操作，并为移动端提供了专门的手势支持，方便查看截图细节。
*   支持使用键盘方向键在识别的卡片间快速导航，提升桌面端操作效率。
*   记忆用户在卡片列表中的滚动位置，无需在返回时重新寻找。
*   自动判断是否需要裁剪，引导用户更精确地选择识别区域，提高识别成功率。

## 实验性固定卡组策略

提供霍普 FTK 的本地规则策略原型，输入结构化局面并输出单步动作，支持结果确认、对手回合响应和异常暂停。

使用 Node.js 20 执行 `npm run strategy:demo` 查看合成观察回放，`npm run test:strategy` 运行策略测试，无需额外安装依赖。策略协议见 [strategy/README.md](strategy/README.md)。另提供 [Windows 模拟器视觉与操作原型](automation/README.md)，连接截图、OCR、卡图匹配和鼠标执行。当前模型对实战手牌的识别仍有限，尚未通过模拟器实战端到端验证。

已提供 **PySide6 本地桌面控制台**：安装 `automation/requirements.txt` 后，运行 `automation/run-gui.ps1` 或双击 `automation/Start-GetDeck.cmd`。支持截图校准、实时观察、双方卡片列表、运行控制与日志，不需要浏览器。原有 Web 卡组识别页面可继续使用。

## 自行部署：
1. 安装依赖：npm install
2. 启动开发：npm run dev
3. 构建生产：npm run build

所有处理均在本地完成，图片不会被收集。

## 致谢

- [百鸽 (ygocdb.com)](https://ygocdb.com) - 提供卡片详细信息查询 API
- [YAML Yugi](https://github.com/DawnbrandBots/yaml-yugi) - 提供多语言卡片数据
