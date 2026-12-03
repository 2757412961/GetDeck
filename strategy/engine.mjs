/**
 * A single-deck, single-action rule runner. It does not infer legal moves:
 * the observer must provide the currently available actions from the UI.
 *
 * State: { revision, deckId, stable, turnPlayer, phase, chainPending,
 *          promptPending, legalActions, ...deckSpecificFacts }
 * Action: { id, kind, ...parameters }
 * Rule: { id, priority, matches(state), choose(state), confirmed(before, after, action) }
 */
export class RuleEngine {
    constructor({ deckId, rules, canAct = state => state.turnPlayer === 'self'
        && ['main1', 'main2'].includes(state.phase) && state.promptPending === false }) {
        if (!deckId) throw new Error('deckId is required');
        const ids = rules.map(rule => rule.id);
        if (ids.some(id => !id) || new Set(ids).size !== ids.length) {
            throw new Error('Rule IDs must be unique and nonempty');
        }
        this.deckId = deckId;
        this.canAct = canAct;
        this.rules = [...rules].sort((a, b) => b.priority - a.priority || a.id.localeCompare(b.id));
        this.pending = null;
        this.lastRevision = -1;
        this.paused = false;
    }

    /** Call once per complete observation. Action IDs identify immutable UI choices. */
    next(state) {
        if (this.paused) return { status: 'paused', reason: '需要人工检查后恢复' };
        if (!Number.isSafeInteger(state.revision) || state.revision <= this.lastRevision) {
            return { status: 'wait', reason: '等待更新的完整画面' };
        }
        this.lastRevision = state.revision;
        if (state.deckId !== this.deckId) return this.pause('当前卡组与策略不匹配');
        if (!state.stable) return { status: 'wait', reason: '等待画面稳定' };
        if (state.chainPending !== false) return { status: 'wait', reason: '等待连锁处理完成' };

        if (this.pending) {
            const { rule, before, action } = this.pending;
            // Confirmation is specific to the selected rule; a new frame alone is insufficient.
            if (!rule.confirmed(before, state, action)) {
                return { status: 'wait', reason: '等待上一步操作结果', ruleId: rule.id };
            }
            this.pending = null;
            return { status: 'confirmed', ruleId: rule.id, action };
        }

        if (!this.canAct(state)) {
            return { status: 'wait', reason: '当前阶段或弹窗不属于策略允许的操作窗口' };
        }
        if (!Array.isArray(state.legalActions)) return this.pause('缺少可执行操作列表');
        const legalIds = state.legalActions.map(action => action.id);
        if (legalIds.some(id => !id) || new Set(legalIds).size !== legalIds.length) {
            return this.pause('可执行操作 ID 无效或重复');
        }
        for (const rule of this.rules) {
            if (!rule.matches(state)) continue;
            const proposed = rule.choose(state);
            const action = state.legalActions.find(candidate => candidate.id === proposed?.id);
            if (!action) return this.pause(`规则 ${rule.id} 未选择当前可执行操作`);
            // Preserve the observed parameters, rather than trusting rule-generated coordinates.
            const selected = structuredClone(action);
            this.pending = { rule, before: structuredClone(state), action: selected };
            return { status: 'action', ruleId: rule.id, action: structuredClone(selected) };
        }
        return { status: 'unsupported', reason: '没有覆盖当前局面的规则，交由人工处理' };
    }

    /** Executor calls this on timeout/failure. Never automatically repeat a click. */
    fail(reason = '操作超时或执行失败') {
        return this.pause(reason);
    }

    pause(reason) {
        this.paused = true;
        return { status: 'paused', reason };
    }

    /** Resume only after the caller has re-observed and reconciled the game state. */
    resume() {
        this.pending = null;
        this.paused = false;
    }
}
