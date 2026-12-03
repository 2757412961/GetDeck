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
.\automation\run.ps1 --help
```

本次开发已在 `.venv-automation` 安装运行依赖。YOLO 模型直接使用 `public/best.onnx`。哈希通过本地 Node 进程调用原 `core-wasm`，避免用不同 Python 哈希算法误配数据库。OCR 使用 RapidOCR 的中文模型；首次安装或缺失模型时可能需要联网获取。运行图像、日志、校准文件存放在被 Git 忽略的 `automation/local/`，不上传截图。

模拟器中使用中文界面、固定窗口大小。仅观察模式可从任意对局阶段开始，记录双方可见区域，无需满足霍普起手条件。启用执行时，需进入 Solo 的先攻空场主要阶段，使用已配置卡表，效果响应开关置为 ON。首版策略只支持升华贤者＋另一只四星怪兽＋中华锅的路线；其他起手、对手干扰和复杂连锁停止处理。

```powershell
# 1. 查看窗口标题（选能唯一匹配模拟器的部分标题）
.\automation\run.ps1 windows

# 2. 模拟器位于前台且无遮挡，保存整个客户区截图
.\automation\run.ps1 capture --window "模拟器标题" --output automation/local/window.png

# 3. 只框选游戏区域：自动生成其余区域，核对预览后保存
.\automation\run.ps1 calibrate --image automation/local/window.png

# 4. 仅观察，不点击；程序提示后有 5 秒切回模拟器
.\automation\run.ps1 run --window "模拟器标题" --profile automation/local/profile.json

# 5. 对照 latest.json/latest.png 校验识别结果后，启用执行
.\automation\run.ps1 run --window "模拟器标题" --profile automation/local/profile.json --execute
```

框选游戏画面并点“使用游戏区域”后，程序用横屏布局模板推算区域，用 OCR 定位 LP 与阶段按钮，并用检测到的卡框修正手牌及双方怪兽区。空区域没有卡片可检测时保留模板推算，不会标成检测成功。双方分别包含主怪兽区、魔法陷阱区、场地区、墓地和除外区；中央两个额外怪兽区单独标为共享区域。主怪兽和魔陷卡按屏幕从左到右记录第 1～5 列，不将列号误作双方玩家各自视角的编号。

识别结果中的 `region`、`controller`、`zone`、`slot` 描述区域、当前控制方和位置。共享额外怪兽区不按上下位置猜测控制方；没有 UI 或动作历史证据时，控制方保留为未知。哈希匹配会额外尝试场上倒置卡及横置卡的旋转方向，匹配旋转不等于已确认攻守表示或效果状态。

状态的 `publicField` 分别保存 `self`、`opponent` 和 `shared` 可见卡片。对方卡片不从己方固定卡表取实例，双方同名卡也不合并。未匹配到身份的卡片仍保留占位；无法匹配不等于盖放，不能据此填入卡名或断言里侧状态。牌堆区域只记录检测到的可见顶部卡，不能据此还原完整墓地。`coverage: detected-only` 表示未检出卡片不代表已证明该区域为空；`owner` 未有证据时为 null，与可从场地区域推断的当前 `controller` 区分。

首版无干扰 FTK 路线尚不支持对方公开场面、共享区域占用或己方已有场地区卡片；发现这些情况会先停止，不打开操作菜单。双方区域观察已经纳入状态，不代表已经实现对手场面的战术应对规则。

预览颜色：橙色是模板推算，绿色是有画面证据的定位，青色是手动调整。横屏布局只需核对预览、勾选布局确认项并保存，无需逐项框选；有偏差时从下拉框选择对应区域调整。非标准横屏/竖屏仍需手动校准。己方回合颜色仍可通过下拉框设置，不从单张画面猜测玩家身份。

`referenceSize` 必须与当前游戏区域大小一致。自动草稿保持 `calibrated: false`，用户在校准窗口核对保存后才可执行。区域配置现为版本 2；旧版本 1 的自定义位置会保留并补齐新增区域，但须重新核对保存，不能直接沿用旧的已校准标志。`layout.items` 记录每项定位来源和启发式置信评分，该评分不是模型评测准确率。菜单文字及识别阈值可在 JSON 中调整。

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

执行器在点击前重新验证来源卡片和操作菜单，不把卡名本身当成操作合法性证明。素材、目标、召唤位置、中华锅攻击力选项由当前识别结果选择；看不到所需菜单、目标或合法高亮区域就停止。特殊/通常召唤、叠放、升阶、效果发动、盖放和结束回合均有对应分支。未覆盖的菜单变化需要修改适配器并验证。

状态跟踪以当前可见卡片为依据；超量素材和通常召唤次数在确认相关召唤后按固定路线推导，并记录在内存的 `inference_log`，不声称这些隐藏元数据每帧都能直接看见。附加素材额外打开素材界面检查；源数龙实际 ATK 通过 OCR 验证；中华锅需要观测实际 LP 增长和具名 No.43 效果提示。缺少证据不推进规则状态。

F8、Ctrl+C、鼠标移到屏幕左上角均可停止。失焦、最小化、动作中窗口移动/缩放、来源卡身份变化、未知操作或超时均会停止。只支持用户前台可见的窗口，不支持遮挡、后台输入或绕过模拟器输入机制。当前输入中断后不自动恢复，需要重新进入支持的起点。

日志 `events.jsonl` 保存决策、输入坐标及证据；`latest.png/json` 保存最近一帧；异常保存 `stopped.png/json`。日志中的 `executed` 表示鼠标步骤完成，只有 `confirmed` 才表示策略确认对应游戏结果，`complete` 必须由胜利界面支持。

## 验证

```powershell
.\.venv-automation\Scripts\python.exe -m unittest discover -s automation/tests -v
npm run test:strategy
```

测试包含真实 Rust WASM 工作进程、Python 状态到 Node 策略的交互、闭环调度、动作结果确认及失焦/超时等条件。鼠标与窗口控制测试使用替身，不会操作电脑；尚无模拟器实战端到端通过记录。
