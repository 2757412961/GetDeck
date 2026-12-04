# 本地模拟器自动化原型

已连接窗口采集、YOLO 检测、Rust WASM 哈希匹配、中文 OCR、卡片实例跟踪、霍普规则策略和鼠标执行器。支持按标题选择任意 Windows 模拟器窗口，不依赖游戏进程名。运行链路为：

```text
模拟器客户区 → 校准的游戏区域 → YOLO + 哈希 + OCR
→ 状态跟踪 → 验证当前操作菜单 → Node 规则决策
→ 单步鼠标操作 → 新截图确认 → 下一步
```

目前是可运行、带诊断输出的工程原型，不是已验证可挂机的成品。没有实际模拟器对局可用，布局编辑器和点击时序尚未实战联调。原卡组检测模型对对局中的倾斜手牌、盖放卡、横置卡和低分辨率画面不够稳定；识别不全会停止，而不是填入假定状态。

## 安装与启动

Windows、Python 3.11、Node.js 20。在项目根目录执行：

```powershell
python -m venv .venv-automation
.\.venv-automation\Scripts\python.exe -m pip install -r automation/requirements.txt
npm ci --prefix automation/mcp --ignore-scripts
.\automation\run.ps1 --help
```

## 本地桌面控制台（推荐）

控制台使用 Python + PySide6 Qt Widgets，不需要浏览器或 Web 服务。只安装 PySide6 Essentials，后台继续复用 Python 识别与执行模块、Node 策略工作进程和 Rust WASM。窗口选择、图片分析和实时运行都在后台线程完成，Qt 主线程只更新界面。

### 百鸽 MCP 卡片资料

“开始观察”和“开始自动打牌”默认在后台为已识别的可见卡片查询百鸽资料。客户端通过本地 STDIO 连接固定版本 `ygocdb-mcp-server`，不需要单独启动 HTTP 服务。首次使用前执行上面的 npm 安装命令；缺少依赖或网络不可用时记录错误，采集与原有路线仍可继续。

识别 ID 是 Konami CID，查询时先从本地卡库取得卡名，通过 MCP `search_cards` 搜索，再精确匹配返回的 CID。未知卡、明确盖放卡不查询。返回的卡片密码、名称、效果和基础数值写入 `cardKnowledge`，按 CID 索引，提供给策略输入、`latest.json` 和 `card-knowledge` 运行事件。资料就绪后从后续帧开始可见；基础攻守不代表当前场上攻守，文字资料也不构成动作合法性的证据。当前固定路线不会因此新增战术决策。

成功结果缓存 7 天，最多 512 张，源码运行保存在 `automation/local/ygocdb-cache.json`，EXE 保存在 `%LOCALAPPDATA%/GetDeck/ygocdb-cache.json`。同张卡的并发查询合并，失败至少等待 60 秒后重试；每次 MCP 调用最多等待 8 秒，查询不阻塞主循环，停止时关闭查询进程。可在校准 profile JSON 中加入 `"cardKnowledge": {"enabled": false}` 关闭。

源码依赖与网页 npm 包相互独立，锁文件位于 `automation/mcp/package-lock.json`。构建脚本会安装并打包这组依赖及 Node 运行时；现有 EXE 需重新构建才能获得本功能。

本项目的 Codex 对话另由 `.codex/config.toml` 配置百鸽 MCP；它独立于 Pilot 的后台客户端。

```powershell
# 无需保留控制台窗口
.\automation\run-gui.ps1

# 需要查看终端诊断时
.\automation\run.ps1 gui

# 打开本地截图与已有校准（不自动启动识别或点击）
.\automation\run.ps1 gui --image screenshot.png --profile automation/local/profile.json
```

也可以双击 `automation/Start-GetDeck.cmd`。首次运行前须按上方步骤安装依赖；本次开发环境已经装好。Node 工作进程不会额外弹出控制台窗口。

### Windows EXE 便携版

在 Windows x64 开发环境中准备好上方 Python 虚拟环境与 Node.js，执行：

```powershell
.\automation\build-exe.ps1
# 已安装依赖时可跳过 pip 安装
.\automation\build-exe.ps1 -SkipInstall
```

产物为 `dist/GetDeck/GetDeck.exe`。分发时复制整个 `dist/GetDeck` 文件夹，保留旁边的 `_internal` 文件夹；接收电脑无需安装 Python 或 Node.js。这里使用 PyInstaller 文件夹模式，包内包含 Qt、CPU 推理库、YOLO 模型、OCR 模型、卡牌数据库、WASM 和构建机上的 Node 运行时。构建脚本会提前准备 OCR 模型，运行识别无需再次下载模型。升级 Node 或依赖后重新构建即可。

打包版校准、运行记录与启动日志存放在 `%LOCALAPPDATA%/GetDeck`，不写入程序资源目录。源码运行仍使用 `automation/local`。打包不会改变原型识别能力，也不会自动开始点击。

可从任意工作目录运行离线自检，验证 Qt、YOLO、OCR、WASM 匹配进程和策略进程，不连接游戏、不发送输入：

```powershell
.\dist\GetDeck\GetDeck.exe --self-test C:\Temp\GetDeckCheck
# 可选：使用真实截图代替空白测试图
.\dist\GetDeck\GetDeck.exe --self-test C:\Temp\GetDeckCheck --image C:\Temp\duel.png
```

成功时输出目录含 `result.json`（`ok: true`）和 `window.png`，失败时输出 `error.txt`。便携版采用无控制台窗口入口，启动异常写入 `%LOCALAPPDATA%/GetDeck/application.log`。

桌面版操作流程：

1. 选择“导入截图”进行离线操作，或刷新窗口列表、选择模拟器并获取画面。默认的“窗口采集（WGC）”用于获取画面和观察，可在目标窗口失焦时取帧。选择“前台兼容（mss）”时有 5 秒切回模拟器。窗口选择使用句柄，支持同标题窗口。
2. 在预览中“① 框选游戏”，松开后后台自动定位格子；可滚轮缩放、适应窗口或拖动画面。
3. 在右侧“牌桌校准”中选择未定位的目标，使用“单击设置点击位置”或“拖框调整区域”；使用“拖动单个格子”校正单个轮廓。手动调整会使已有校准失效，需重新核对保存。
4. “③ 识别卡片”显示双方卡片与共享区域。识别失败保留未知，不把候选卡名填成确认结果。列表仅包含检出卡片，空列表不能证明场面为空。
5. 核对后保存校准。未补齐点击目标或未核对时也能保存草稿，但不能启用执行。
6. “开始观察”只读画面；“开始自动打牌”单独启动固定路线，只有已保存且已核对的有效校准才可使用。从观察切到执行须先停止原会话。

界面顶部按“获取画面 → 校准牌桌 → 观察与执行”提示进度，中间放大游戏画面，可切换格子、卡片位置、卡片名称。右侧分为“识别结果 / 牌桌校准 / 执行路线”，识别结果包含双方与共享区域；底部“操作记录 +”可展开日志。步骤仅在收到结果确认后标记完成。实时运行时编辑与文件操作禁用，避免修改正在使用的坐标。

“暂停”支持在观察模式或执行的安全边界暂停，继续时重新读取画面。如果动作已经开始或仍在等待确认，暂停会中止本次执行而不是保存一段点击序列供重放；需人工检查后重新开始。F8、停止按钮或窗口失焦仍能阻止后续输入。关闭程序会先停止后台会话并等工作线程释放，不强行杀死正在使用模型的线程。

WGC 使用 Windows 图形捕获，依赖 Windows x64 和目标窗口的渲染支持。保持模拟器未最小化，遇到黑帧或兼容问题可切换至“前台兼容（mss）”。观察时如果窗口长时间没有提交新帧，状态栏会提示等待。自动打牌使用前台采集和点击，模拟器需位于前台且保持无遮挡，执行中失焦可能中止当前展开。现有识别能力仍需通过模拟器实战整局验证。

## 命令行兼容入口

本次开发已在 `.venv-automation` 安装运行依赖。YOLO 模型直接使用 `public/best.onnx`。哈希通过本地 Node 进程调用原 `core-wasm`，避免用不同 Python 哈希算法误配数据库。OCR 使用 RapidOCR 的中文模型；首次安装或缺失模型时可能需要联网获取。运行图像、日志、校准文件存放在被 Git 忽略的 `automation/local/`，不上传截图。

模拟器中使用中文界面、固定窗口大小。仅观察模式可从任意对局阶段开始，记录双方可见区域，无需满足霍普起手条件。启用执行时，需进入 Solo 的先攻空场主要阶段，使用已配置卡表，效果响应开关置为 ON。首版策略只支持升华贤者＋另一只四星怪兽＋中华锅的路线；其他起手、对手干扰和复杂连锁停止处理。

```powershell
# 1. 查看窗口标题（选能唯一匹配模拟器的部分标题）
.\automation\run.ps1 windows

# 2. 保持模拟器未最小化，用 WGC 保存整个客户区截图
.\automation\run.ps1 capture --window "模拟器标题" --backend wgc --output automation/local/window.png

# 3. 框选游戏区域：检测实际格子边缘；预览拟合结果，补齐未定位的点击目标
.\automation\run.ps1 calibrate --image automation/local/window.png

# 4. 用 WGC 观察画面
.\automation\run.ps1 run --window "模拟器标题" --profile automation/local/profile.json --backend wgc

# 5. 对照 latest.json/latest.png 校验识别结果后，启用执行
.\automation\run.ps1 run --window "模拟器标题" --profile automation/local/profile.json --execute
```

命令行默认使用 `mss`，屏幕采集前有 5 秒切回模拟器，需保持窗口无遮挡。`--execute` 使用 `mss`。

框选游戏画面并点“使用游戏区域”后，程序先从实际画面寻找格子边缘，至少需要跨 3 行、3 列的 6 个有效边缘锚点，拟合棋盘透视变换，并检查投影残差与几何尺度。边缘足够时生成逐格多边形和真实位置的点击中心；没有看到边缘的格子仍明确标为投影推算。空格可提供边缘，不要求先有卡片。地面纹理、遮挡或主题不同导致证据不足时，不生成精确网格。

OCR 定位 LP 与阶段按钮，YOLO 框标记实际检测到的手牌。模板仅保留为搜索范围，默认预览不将模板范围或未知控制点画成已定位结果。双方分别包含主怪兽区、魔法陷阱区、场地区、墓地和除外区；中央两个额外怪兽区单独标为共享区域。主怪兽和魔陷卡按屏幕从左到右记录第 1～5 列，不将列号误作双方玩家各自视角的编号。

识别结果中的 `region`、`controller`、`zone`、`slot` 描述区域、当前控制方和位置。共享额外怪兽区不按上下位置猜测控制方；没有 UI 或动作历史证据时，控制方保留为未知。哈希匹配会额外尝试场上倒置卡及横置卡的旋转方向，匹配旋转不等于已确认攻守表示或效果状态。

状态的 `publicField` 分别保存 `self`、`opponent` 和 `shared` 可见卡片。对方卡片不从己方固定卡表取实例，双方同名卡也不合并。未匹配到身份的卡片仍保留占位；无法匹配不等于盖放，不能据此填入卡名或断言里侧状态。牌堆区域只记录检测到的可见顶部卡，不能据此还原完整墓地。`coverage: detected-only` 表示未检出卡片不代表已证明该区域为空；`owner` 未有证据时为 null，与可从场地区域推断的当前 `controller` 区分。

首版无干扰 FTK 路线尚不支持对方公开场面、共享区域占用或己方已有场地区卡片；发现这些情况会先停止，不打开操作菜单。双方区域观察已经纳入状态，不代表已经实现对手场面的战术应对规则。

预览颜色：绿色实线为检测到的格子边缘，青色虚线为透视拟合推算的格子，蓝色手牌框来自实际 YOLO 检测；检测框不表示卡名已经识别正确。选中某个区域时，才额外显示其搜索范围供手动调整。己方回合颜色仍可通过下拉框设置，不从单张画面猜测玩家身份。

额外牌组、阶段按钮和己方可放置区域是实际点击目标，必须有定位证据或经手动校准；单纯勾选“已核对”不能把模板坐标当成准确坐标。当前样例能拟合棋盘，但额外牌组点击点仍需单独校准。不能保证任意主题、任意模拟器只框一次就完全自动完成校准。

`referenceSize` 必须与当前游戏区域大小一致。自动草稿保持 `calibrated: false`，用户在校准窗口补齐未定位的点击目标、核对保存后才可执行。区域配置现为版本 2；旧版本 1 的自定义位置会保留并补齐新增区域。旧配置即使标为已校准，缺少点击定位证据时仍会拒绝执行。`layout.items` 记录定位来源，`slots` 保存逐格轮廓及中心，`layout.grid.rmsPixels` 只是观测锚点的拟合残差，不是所有格子的定位误差或识别准确率。菜单文字及识别阈值可在 JSON 中调整。

已裁好的游戏截图也可以直接生成自动布局草稿与预览：

```powershell
.\automation\run.ps1 layout --image game.png --output automation/local/auto-layout.json
```

输出 JSON 与同名 PNG。此命令用于离线检查布局，输出不自动获得鼠标执行权限；启用执行仍需经过校准窗口的预览保存。

## 离线截图检查

```powershell
.\automation\run.ps1 inspect --image screenshot.png --output automation/local/check
# 仅检查卡框与哈希，不加载 OCR
.\automation\run.ps1 inspect --image screenshot.png --output automation/local/check --no-ocr
```

输出 `.png` 标注图和 `.json`：包括检测框、区域、候选卡名、哈希距离、OCR 文本及 HUD。绿色框为通过阈值的匹配，橙色框为未知；通过阈值不等于人工标注的正确答案。视觉稳定性需要相邻两帧，单张检查的 `stable` 为 false 是正常现象。

2026-12-03 早期版本（细分双方区域之前）的三个公开截图离线检查记录：

| 截图 | 检测框 | 通过匹配阈值 | HUD |
| --- | ---: | ---: | --- |
| Game Informer 对局图，800×450 | 5 | 1 | 部分字段未知 |
| GamerBraves HERO 对局图，1024×576 | 6 | 2 | 双方 LP、回合及阶段可读 |
| OurPlay 对局图，1196×675 | 6 | 0 | 回合数未知 |

这是检测与阈值通过数量，不是准确率；没有完整人工真值集。截图来源链接见之前的检索记录，本地生成结果位于 `automation/local/benchmark.json`。当前模型的离线表现不足以证明实战自动对局可靠，还需要实际模拟器截图、布局校准及对局检测模型训练/优化。

## 执行与确认

运行时在探测菜单前检查回合、阶段、响应提示、卡片来源及当前路线的次数和盖放限制。OCR 读取发动问句、按钮、阶段和数值。卡图由 YOLO 定位，经本地哈希匹配得到卡片 ID，百鸽通过该 ID 在后台补充卡文和属性。选卡与提示核验都按画面中的卡图确认身份。

执行前，在目标客户端显示发动提示时获取画面，到「牌桌校准」选择「发动提示卡图」，紧贴提示框内的卡图框选并保存。该区域应只包含提示自身的缩略图。对手回合的响应要求提示区域恰好识别出一张与当前路线匹配的卡片。来源未知时等待，超过 `maxActionSeconds` 后停止。鼠标执行前会重新核对阶段、提示和卡图，菜单凭据仅供原动作使用一次。

点击落点前需要己方怪兽区和魔陷区各五个已拟合或编辑的格子。旧配置只校准了整行时，请在牌桌校准中重新定位格子并保存。运行时还须看到选择落点的提示和高亮，已检测到占用的格子会被跳过。

画面信息的边界见 [规则流程与验收](../docs/research/2026-12-04-pilot-rule-flow-mapping.md)。当前支持的响应、选择标题和落点高亮仍需用目标客户端的实际截图核对。

执行器在点击前重新验证来源卡片和操作菜单，不把卡名本身当成操作合法性证明。素材、目标、召唤位置、中华锅攻击力选项由当前识别结果选择；看不到所需菜单、目标或合法高亮区域就停止。特殊/通常召唤、叠放、升阶、效果发动、盖放和结束回合均有对应分支。未覆盖的菜单变化需要修改适配器并验证。

状态跟踪以当前可见卡片为依据；超量素材和通常召唤次数在确认相关召唤后按固定路线推导，并记录在内存的 `inference_log`。附加素材额外打开素材界面检查；源数龙实际 ATK 通过 OCR 验证；中华锅需要观测实际 LP 增长，并识别发动提示中的 No.43 卡图。缺少证据时保持当前步骤。

F8、Ctrl+C、鼠标移到屏幕左上角均可停止。失焦、最小化、动作中窗口移动/缩放、来源卡身份变化、未知操作或超时均会停止。只支持用户前台可见的窗口，不支持遮挡、后台输入或绕过模拟器输入机制。当前输入中断后不自动恢复，需要重新进入支持的起点。

日志 `events.jsonl` 保存决策、输入坐标及证据；`latest.png/json` 保存最近一帧；异常保存 `stopped.png/json`。日志中的 `executed` 表示鼠标步骤完成，只有 `confirmed` 才表示策略确认对应游戏结果，`complete` 必须由胜利界面支持。

## 验证

```powershell
.\.venv-automation\Scripts\python.exe -m unittest discover -s automation/tests -v
npm run test:strategy
npm test --prefix automation/mcp
```

测试包含真实 Rust WASM 工作进程、Python 状态到 Node 策略的交互、闭环调度、动作结果确认及失焦/超时等条件。鼠标与窗口控制测试使用替身，不会操作电脑；尚无模拟器实战端到端通过记录。
