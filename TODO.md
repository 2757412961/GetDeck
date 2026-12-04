# GetDeck 开发待办

更新时间：2026-12-04。根据当前源码、测试和现有 TODO 重新整理。

本清单延续原 TODO 的桌面自动化范围，主体为 **GetDeck Pilot · 决斗领航**。
GetDeck 网页端的卡组识别、导出和分享独立维护。
已完成表示代码与对应回归已有支持，不代表模拟器实战验收通过。

## 当前基线

- 已打通截图、YOLO、WASM 哈希匹配、OCR、状态跟踪、规则策略和鼠标执行链路。
- 观察模式可独立运行；执行模式仍仅覆盖无干扰的霍普 FTK 固定路线。
- 现有 79 项 Python 测试、24 项 Node 策略测试本轮均通过。
- 真实对局识别与整局执行尚未验收，是下一阶段的主要工作。
- 百鸽 MCP 已接入后台资料查询，仍需完成目标环境的打包验收。

## P0：让局面证据足以支持执行

建议顺序：真实样本 → 评估基线 → 识别改进 → 执行前证据检查。

- [ ] **建立真实标注集与连续画面回放。**
  保存原始游戏区域截图、校准配置、时间顺序和人工标注；覆盖手牌重叠、
  横置、盖放、双方同名卡、菜单遮挡及共享额外怪兽区。
  验收：样本可在本地重复运行；卡片身份不确定时明确留空；
  至少有起手、展开、对手回合三段连续画面可回归。
  入口：[测试样本](automation/tests/fixtures/)、[Vision](automation/vision.py)。

- [ ] **扩展评估工具，补足单帧与多帧指标。**
  现有评估只统计己方手牌、场面的检测与身份结果；
  增加对方与共享区域、HUD 字段、实例 ID 切换和遮挡恢复的评估。
  验收：可批量输出漏检、多检、错认、未知及未标注数量；
  检测正确与身份正确分开统计；新旧版本能在同一组样本上比较。
  入口：[evaluate.py](automation/evaluate.py)、[PublicBoard](automation/board.py)。

- [ ] **根据评估结果改善对局画面的检测与身份匹配。**
  分别定位漏框、裁片畸变、旋转、遮挡和候选阈值造成的错误，
  再决定是否需要补训练数据或更换检测模型。
  验收：在预留样本集上给出改进前后的分区域结果；
  支持路线所需起手卡和关键场面能连续确认，不能靠放宽阈值把未知变成错认。
  入口：[vision.py](automation/vision.py)、[哈希工作进程](strategy/vision-bridge.mjs)。

- [ ] **补充“空场已确认”的证据，作为执行前提。**
  当前 `publicField.coverage` 为 `detected-only`；
  未检出卡片不能证明区域为空，`unsupported_board` 也只能拦截已检出的占用。
  验收：区分已确认空区、已占用与未知；对方区域、共享区或己方起手场面
  缺少充分证据时不进入菜单核验；加入漏检、盖放和遮挡场景的回归。
  入口：[board.py](automation/board.py)、[tracker.py](automation/tracker.py)、[runtime.py](automation/runtime.py)。

- [ ] **补齐真实画面中的效果状态和提示证据。**
  Tracker 已保留未知无效状态，发动提示通过专用区域内的卡图核验身份。
  验收：补齐真实窗口中的无效标志、发动卡图、确认窗口和多卡响应样本，
  查验未识别弹窗及遮挡时的等待或停止行为。
  入口：[tracker.py](automation/tracker.py)、[duel_rules.py](automation/duel_rules.py)、[规则对账](docs/research/2026-12-04-pilot-rule-flow-mapping.md)。

## P1：验收第一条真实对局路线

校准和停止流程可先验证；整局执行依赖 P0 的识别与证据检查。

- [ ] **在目标 Windows 模拟器验证校准与人工接手。**
  覆盖游戏区域裁剪、逐格调整、额外牌组与阶段按钮定位、尺寸变化，
  以及观察 / 执行期间的停止、F8、失焦、最小化和关闭窗口。
  验收：记录模拟器、分辨率、DPI、游戏主题与配置；
  中断后无后续输入，不重放旧动作，关闭后线程与 Node 进程释放。
  入口：[desktop.py](automation/desktop.py)、[window.py](automation/window.py)、[control.py](automation/control.py)。

- [ ] **逐项实测霍普路线的菜单与结果确认。**
  核对检索与跳过检索、超量素材、升阶、附加素材、ATK 读取、
  盖放位置、对手回合响应、中华锅选项及 No.43 具名提示。
  同时核对参考卡表在目标 Master Duel 环境中的收录、禁限与可用性。
  验收：每个动作都有操作前菜单证据和操作后结果；
  仅支付成本、错误目标、未知提示或连锁未结束均不能推进。
  入口：[executor.py](automation/executor.py)、[路线规格](strategy/decks/utopia-ftk.md)。

- [ ] **完成固定路线整局验收并保留失败样本。**
  覆盖升阶魔法在手牌和不在手牌两种受支持起手，
  分别保存完整步骤、输入记录、关键截图及胜利界面。
  建议验收：每种起手连续完成 3 局；公布全部尝试的成功、停止和失败数量，
  停止案例能定位到具体步骤；桌面与 CLI 均有真实运行记录。
  入口：[runtime.py](automation/runtime.py)、[策略服务](strategy/service.mjs)。

- [ ] **补齐运行记录的可复现信息与入口一致性。**
  现有 CLI 与桌面共用报告格式，但 CLI 默认复用 `automation/local/run`，
  桌面历史只扫描 `runs/*/summary.json`；报告也缺少代码、模型与校准版本信息。
  验收：每次默认运行独立保存，桌面能找到 CLI 记录；报告关联配置快照、
  路线 ID、代码版本及模型版本，保留未确认动作与停止原因。
  入口：[session.py](automation/session.py)、[CLI](automation/__main__.py)、[桌面历史](automation/desktop.py)。

- [ ] **用便携包重复关键验收。**
  验证中文路径、任意工作目录、离线启动、模型加载、日志落盘和退出清理。
  验收：记录构建版本与自检结果；源码与 EXE 使用同组截图结果一致，
  并在不依赖开发机 Python / Node 环境的机器上完成真实观察与路线验证。
  入口：[打包脚本](automation/build-exe.ps1)、[离线自检](automation/frozen_entry.py)。

## 百鸽 MCP 卡片资料

沿用已有[设计](docs/superpowers/specs/2026-12-04-pilot-ygocdb-design.md)与
[实施计划](docs/superpowers/plans/2026-12-04-pilot-ygocdb.md)。
源码已接入后台查询、缓存及运行状态，自动执行以画面证据为准。

- [x] **完成后台查询、缓存与身份校验。**
  验收：Konami CID 正确映射卡片密码，返回身份精确匹配；
  未确认身份不查询；重复帧去重，失败退避，损坏缓存可恢复；
  网络挂起时采集、决策和停止不被阻塞。

- [x] **验证资料进入状态和运行记录。**
  已有回归覆盖 `result.cardKnowledge`、策略输入、运行事件与停止时的进程释放。
- [ ] **重建便携包并验证百鸽查询。**
  验收：EXE 带齐 Node 客户端、服务端与依赖；在目标环境验证自检、断网行为和启动退出。

## P2：改善诊断与验证扩展能力

- [ ] **增加本地候选卡图对照。**
  当前已有原始裁片、候选名称、哈希距离和未确认原因。
  验收：可并排查看原始裁片与前几名参考卡图，标明卡片 ID；
  缺图时明确提示；新增资源随便携包可用。
  入口：[ConsoleWindow.show_card](automation/desktop.py)、[打包资源](automation/GetDeck.spec)。

- [ ] **补齐多路线所需的配置注入。**
  `routes.json` 已统一名称与步骤，但 Python Tracker、效果提示映射、
  默认路线，以及桌面 / CLI 入口仍有霍普专属或默认绑定。
  验收：路线、卡表、元数据与效果适配按所选配置注入；
  桌面和 CLI 选择一致；观察模式继续不加载固定卡表和策略进程。
  入口：[routes.json](strategy/routes.json)、[tracker.py](automation/tracker.py)、[routes.py](automation/routes.py)。

- [ ] **再用第二套卡组验证模块边界。**
  依赖首条路线实战验收与配置注入完成；选择效果和操作不同的小路线。
  验收：新增卡表与适配后，覆盖菜单、效果提示、实例跟踪和结果确认；
  两套路线分别回归，桌面与 CLI 均可运行。

- [ ] **统一桌面产品命名与文档。**
  README 已区分 GetDeck 与 GetDeck Pilot，桌面标题仍为 GetDeck Local，
  EXE、启动脚本和数据目录也仍使用 GetDeck。
  验收：窗口标题、说明和发布物明确属于“GetDeck Pilot · 决斗领航”；
  若改动可执行文件或数据目录名称，保留旧入口兼容或提供明确迁移说明。

## 后续评估：规则引擎与 Agent

- [ ] **评估离线规则引擎能否帮助验证路线。**
  可将 [ygo-ai](https://github.com/inoribea/ygo-ai) 作为候选，
  先验证卡片 ID、状态字段、动作和规则环境能否映射，再决定是否接入。
  验收：用一段路线比较引擎结果与当前合成回放，列出适配成本和差异。
  此项不作为首版发布依赖，真实游戏仍需视觉与执行验证。

## 已完成的基础能力

- [x] 观察模式独立于霍普卡表、策略进程和鼠标执行器，保留视觉哈希进程。
- [x] 每帧只生成一次公开场面，Tracker 复用该帧结果。
- [x] 由策略选择待核验动作，执行器反馈菜单证据，确认结果后推进。
- [x] 卡组 ID、卡表、策略入口、路线名称与步骤集中注册于 `routes.json`。
- [x] 会话停止可打断无响应 Node 回复等待，已有释放进程的回归。
- [x] CLI 与桌面共用运行报告格式，区分已确认步骤和未确认动作。
- [x] 首页显示当前动作、等待原因、上次运行结果及截图入口。
- [x] 卡片详情显示原始裁片、候选距离和未确认原因。
- [x] 已有 Windows 文件夹模式打包与离线自检入口。

## 本轮验证与证据边界

2026-12-04 重新执行：

```powershell
.\.venv-automation\Scripts\python.exe -m unittest discover -s automation/tests -v
npm run test:strategy
.\.venv-automation\Scripts\python.exe -m automation.evaluate `
  automation/tests/fixtures/hero-labels.json automation/local/hero.json
```

- 最新源码回归通过 79 项 Python 测试和 24 项 Node 策略测试。
- HERO 历史预测评估：手牌 4 张，漏检 1 张，检出但身份未知 3 张；
  己方场上怪兽 3 张均匹配到检测框，但没有身份真值，不能计作身份识别正确。
- 本轮评估读取已有预测 JSON，没有重新对截图运行模型。
  `automation/local/hero.json` 为本地文件，新环境需先准备同源截图并运行 `inspect`。
- 以上测试包含合成观察、Qt 无显示环境和窗口 / 输入替身，
  不等于模拟器实战通过；本轮未重新构建 EXE，也未操作真实对局。
