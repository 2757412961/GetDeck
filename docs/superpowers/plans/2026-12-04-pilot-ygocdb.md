# Pilot 百鸽 MCP Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 为 Pilot 的观察和执行状态补充通过百鸽 MCP 查询的卡片资料。

**Architecture:** 独立 Node 包封装 MCP SDK 和固定版本百鸽服务，Python 后台线程复用 NodeBridge。按本地卡名搜索并精确核对返回的 CID，避免将 CID 误当密码。主循环仅提交 CID 并读取已完成结果；缓存和错误写入用户数据目录与运行事件。

**Tech Stack:** Python 3.11、Node.js 20、MCP TypeScript SDK、ygocdb-mcp-server 1.1.0。

**Spec:** `docs/superpowers/specs/2026-12-04-pilot-ygocdb-design.md`

## Global Constraints

- 不改变固定路线、视觉身份或合法动作规则。
- 网络查询不得阻塞采集、决策或停止；断网可继续运行。
- 本地 CID 必须映射到密码并精确校验百鸽返回身份。
- 保留已有 README 修改，不提交或推送本次变更。

## Review Focus

- 未知、盖放或错误密码不产生虚假资料。
- 网络挂起时停止仍及时释放工作进程。
- 重复帧不重复查询；失败有退避；缓存损坏可恢复。
- 半帧或 HUD 不完整仍可收集资料，且不改变识别结果。
- EXE 构建包含 Node 服务及其依赖，不依赖用户安装 npm。

## Task 1: MCP 边界与后台缓存

Files: `automation/mcp/{package.json,package-lock.json,worker.mjs}`、`automation/card_knowledge.py`、`automation/tests/test_card_knowledge.py`。

Interface: `CardKnowledge(enabled=True, cache_path=None)`; `update(result)` 非阻塞提交；`snapshot()` 返回 CID 字典；`drain_events()` 返回完成/失败记录；`close()` 终止后台查询。记录包含 source、cid、password、fetchedAt、name、text、data。

- [x] 先写测试：精确身份、未知卡跳过、缓存跨会话、去重、错误退避、查询挂起时关闭、损坏缓存。
- [x] 执行测试确认功能缺失，再实现后台缓存及 MCP worker。
- [x] 运行测试以及真实百鸽查询验证。

## Task 2: Pilot 状态、打包和文档

Files: `automation/runtime.py`、`automation/GetDeck.spec`、`automation/build-exe.ps1`、`automation/README.md`、相关运行测试。

Interface: `result.cardKnowledge` 和 `state.cardKnowledge` 均为额外参考资料；`card-knowledge` 事件记录查询状态。profile 的 `cardKnowledge.enabled` 可关闭查询。

- [x] 先写运行测试：资料出现在策略输入和最新报告，错误不改变决策，停止释放资源。
- [x] 接入主循环并更新构建资源和安装文档。
- [x] 运行 Python 全套、策略全套和真实 worker 冒烟检查，审查 diff；无需操作真实模拟器。

## Verification ledger

- Python 全套：65/65；策略：20/20；真实 MCP + 本地 HTTP 接口集成：1/1。
- 真实百鸽：CID 4007、15964、9979、5978 均成功精确匹配并得到效果与基础数值。
- 独立审查发现安装树的仓库根 Junction 会误入 EXE；已删除无用 file 依赖、重新锁定依赖，并加入打包拒绝 junction/symlink 的回归测试，RED→GREEN。
- MCP 独立依赖包 npm audit：0 vulnerabilities。Windows 普通资源清单 4148 个文件，均位于 automation/mcp。
- EXE 已重新构建成功；从临时工作目录启动离线自检，exit 0、ok true、frozen true，包内 MCP 成功枚举三个工具。验证记录：automation/local/exe-mcp-check/result.json。
- 对已有 README.md 和 TODO.md 修改保持原样；未提交或推送。
