# Pilot Rule Checks Implementation Plan

> **For agentic workers:** Use executing-plans for implementation and request an independent review at the end.

**Goal:** Apply the first set of shared turn, timing and action evidence checks to the existing Utopia route.

**Architecture:** Classify visible prompts and check proposed actions in Python before menu probing. The executor binds its verification to one complete action and checks the current frame again before the first action click. Node continues to choose and confirm the route steps.

**Tech Stack:** Python, Node, unittest and node:test.

- [x] Reproduce ambiguous prompt handling, confirmation during a chain, and reuse of menu evidence across different actions. Add regressions for named responses, blocked turns and stale evidence.
- [x] Connect timing and action checks to both live entry points through the shared runtime. Keep evidence failures visible and bounded.
- [x] Distinguish a dispatched normal summon, visible summon result and unknown effect state. Check placement evidence and limit follow-up input in unknown prompts.
- [x] Review the normal path and adverse cases. Record unresolved live-client evidence in the [rule flow audit](../../research/2026-12-04-pilot-rule-flow-mapping.md#首轮实现对账).
