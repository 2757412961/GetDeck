# 固定卡组规则策略

首版支持[霍普 FTK 的升华贤者＋另一只四星怪兽＋中华锅路线](./decks/utopia-ftk.md)。输入结构化局面，输出一个语义动作。独立使用时由调用方提供观察；[本地自动化原型](../automation/README.md)提供实战截图、OCR、状态跟踪和鼠标执行适配，尚未通过模拟器实战验证。现有网页的卡组截图不能直接提供完整对局状态。

## 运行

使用 Node.js 20，无需安装额外依赖：

```sh
npm run test:strategy
npm run strategy:demo
npm run strategy:run -- --replay observations.json
```

演示使用[合成观察序列](./examples/utopia-demo.mjs)，不是实战录像或独立游戏规则模拟器。`--replay` 接收 JSON 数组；无参数运行时，从标准输入逐行读取完整 JSON 观察，逐行输出 JSON 决策。

## 接口

```js
import { UtopiaFtkStrategy } from './strategy/utopia-ftk.mjs';
const strategy = new UtopiaFtkStrategy({ actionTimeoutMs: 15000 });
const decision = strategy.next(observation);
// action: 执行一次 decision.action；之后继续观察，不重复执行。
// confirmed: 上一步已确认，下一份观察可以继续决策。
// 执行器失败时调用 strategy.fail('原因')。
```

每场对局创建新实例。暂停后需人工检查；首版不支持从中途恢复路线。

| 观察字段 | 约定 |
| --- | --- |
| `revision` | 每份完整观察递增的安全整数，重复帧不推进 |
| `deckId` | `utopia-ftk` |
| `turnNumber` / `turnPlayer` / `phase` | 回合从 1 开始；玩家为 `self`/`opponent`；阶段如 `main1`、`draw`、`standby` |
| `stable` / `chainPending` / `promptPending` | 必填布尔值：画面稳定、连锁未处理完、存在选择提示 |
| `interrupted` | 必填布尔值；观察器发现干扰、无效或路线异常时为 true |
| `normalSummonAvailable` | 必填布尔值，是否还有通常召唤机会 |
| `selfLp` / `opponentLp` | 当前实际生命值，不得为负 |
| `cards` | 路线相关手牌、额外卡组和已追踪卡片；每张有唯一 `instanceId` |
| `legalActions` | 当前界面可执行的完整语义操作，每个有唯一 `id` |
| `responseWindow` | 对手回合获得合法快速效果窗口时为 true |
| `prompt` | 可选效果提示：`{ sourceInstanceId, effect }` |
| `lastEvent` | 回血事件：`{ type: 'lpGain', player: 'self', sourceInstanceId, amount, chainLink: 1, canTrigger: true }` |
| `winner` | 观察到结算胜利才填 `self`/`opponent`，其余为 null |

卡片使用 `cardId`（Konami ID，不是 YDK 密码）、`owner`、`zone`。区域为 `hand`、`monster`、`spell`、`grave`、`extra`、`deck`、`material`、`banished`。场上怪兽须有 `faceUp: true` 和 `negated: false`；通常召唤候选带 `level: 4`；超量怪兽带 `rank`、实际 `atk` 和素材实例 ID 数组 `materials`；盖放中华锅记录 `faceUp: false`、`setTurn`。素材同时以 `zone: 'material'` 保留各自实例身份。

不必虚构未知牌组顺序。可根据固定卡表及已观察手牌确认唯一乌托邦之力仍在牌组，以本地追踪实例代表它。无法确认的状态交给人工，不把识别候选当成确定结果。

动作参数及完整样例见[合成观察示例](./examples/utopia-demo.mjs)：

- `specialSummon`、`normalSummon`、`setSpell`：`cardInstanceId`。
- `xyzSummon`：`cardInstanceId`、`materialInstanceIds`。
- 升阶 `activateSpell`：魔法实例、`targetInstanceId`、`summonInstanceId`。
- 中华锅 `activateSpell`：魔法实例、`tributeInstanceId`、`stat: 'atk'`。
- `activateEffect` / `declineEffect`：来源实例、精确 `effect`，必要时带检索卡 ID、目标、召唤实例或去除素材列表。
- `endTurn`：准备完成后才返回。

这些是完整游戏操作。执行适配器负责分解点击、菜单、素材/目标/攻击力选择和确认窗口，逐步验证界面；`legalActions` 不能仅凭卡名推断。未知提示等待，未覆盖局面返回 `unsupported`，调用者应交给人工。每次只发一个动作，确认实际结果后才推进，不把支付成本当成结算成功。

`actionTimeoutMs` 默认为 15 秒，在下一次 `next()` 时检查。观察器应持续提供观察或心跳；执行器也须设置超时并调用 `fail()`。输入中断时不可继续操作；暂停、`unsupported` 或输入错误后均不得重放旧动作。

## 首版范围

覆盖自己第一回合主要阶段 1 展开、对手第二回合抽卡/准备阶段合法窗口收尾，以及升阶魔法已在手牌、必要可选效果提示和等待胜利确认。

不支持换手找启动、其他起手展开、破坏性药剂/陷阱诡计、受干扰后的补救、复杂连锁和中途重建路线。参考卡表的当前 Master Duel 收录与禁限状态尚未逐卡认证。回放通过不代表已在游戏中完成自动对局。
