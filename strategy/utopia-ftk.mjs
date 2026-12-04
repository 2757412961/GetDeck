import { readFileSync } from 'node:fs';
import { RuleEngine } from './engine.mjs';

export const CARD = Object.freeze({
    sage: 15964, utopia: 9575, ray: 9914, dragonar: 16471,
    numeron: 12544, manipulator: 11076, rankup: 16473, wok: 5978,
});
const NORMALS = new Set([6400, 9621, 9979, 15964, 16467, 21414, 21773]);
const catalog = JSON.parse(readFileSync(new URL('./routes.json', import.meta.url), 'utf8'));
const STEPS = catalog.routes['utopia-ftk'].steps;

const card = (s, id) => s.cards.find(c => c.instanceId === id);
const inZone = (s, id, zone) => card(s, id)?.zone === zone && card(s, id)?.owner === 'self';
const monster = (s, id) => inZone(s, id, 'monster') && card(s, id).faceUp === true
    && card(s, id).negated !== true;
const witnessedTrigger = s => s.lastEvent?.canTrigger === true && (s.lastEvent.chainLink === 1
    || (s.lastEvent.chainLink === null && s.lastEvent.timingEvidence === 'named-trigger'
        && s.promptPending === true && s.prompt?.effect === 'manipulatorBurn'));
const materials = (s, id) => card(s, id)?.materials ?? [];
const contains = (values, expected) => expected.every(v => values.includes(v));
const same = (a, b) => Array.isArray(a) && a.length === b.length && contains(a, b);

/** Complete semantic actions are supplied by an observer/executor adapter, never raw clicks. */
export class UtopiaFtkStrategy {
    constructor({ actionTimeoutMs = 15000, now = () => performance.now() } = {}) {
        if (!Number.isFinite(actionTimeoutMs) || actionTimeoutMs <= 0) throw new Error('actionTimeoutMs must be positive');
        this.actionTimeoutMs = actionTimeoutMs;
        this.now = now;
        this.pendingSince = null;
        this.index = 0;
        this.bindings = null;
        this.startTurn = null;
        this.revision = -1;
        this.engine = new RuleEngine({
            deckId: 'utopia-ftk',
            canAct: s => this.windowAllowed(s),
            rules: STEPS.map(([id], index) => ({
                id: `utopia-ftk:${id}`, priority: STEPS.length - index,
                matches: s => this.index === index && Boolean(this.select(s, id)),
                choose: s => this.select(s, id),
                confirmed: (before, after, action) => this.confirm(id, before, after, action),
            })),
        });
    }

    get step() { return STEPS[this.index]?.[0] ?? 'victory'; }

    next(state, { prepareOnly = false } = {}) {
        if (this.engine.paused) return { status: 'paused', reason: '需要人工检查后重新开始策略' };
        if (this.pendingSince !== null && this.now() - this.pendingSince >= this.actionTimeoutMs) {
            return this.engine.pause('操作结果确认超时，停止并等待人工检查');
        }
        if (!Number.isSafeInteger(state?.revision) || state.revision <= this.revision) {
            return { status: 'wait', reason: '等待更新的完整观察' };
        }
        if (!prepareOnly) this.revision = state.revision;
        const error = this.validate(state);
        if (error) return this.engine.pause(error);
        if (state.deckId !== 'utopia-ftk') return this.engine.pause('卡组与霍普 FTK 策略不匹配');
        if (state.interrupted) return this.engine.pause('观察到干扰或效果失败，停止当前路线');
        if (state.winner === 'opponent') return this.engine.pause('对局已失败');
        if (state.winner === 'self') {
            if (this.index === STEPS.length) return { status: 'complete', reason: '路线已确认，且观察到己方胜利' };
            if (this.step === 'burn' && this.engine.pending && state.terminalOpponentLp === 0) {
                const terminal = { ...state, stable: true, chainPending: false, opponentLp: 0 };
                const decision = this.engine.next(terminal);
                if (decision.status === 'confirmed') { this.index++; this.pendingSince = null; }
                return decision;
            }
            return this.engine.pause('观察到胜利，但未确认完整路线');
        }
        if (!state.stable || state.chainPending) return { status: 'wait', step: this.step, reason: '等待画面和连锁稳定' };

        if (!this.bindings) {
            if (state.turnPlayer !== 'self' || state.phase !== 'main1' || state.promptPending) {
                return { status: 'wait', reason: '等待先攻主要阶段 1 的空场起手' };
            }
            if (!this.bind(state)) return { status: 'unsupported', reason: '起手不满足升华贤者、四星怪、中华锅路线' };
        }
        // Only the first two turns are covered. Never reuse an old route after an unexpected turn.
        if (state.turnNumber < this.startTurn || state.turnNumber > this.startTurn + 1) {
            return this.engine.pause('回合超出首版路线范围');
        }
        if (this.index === STEPS.length) return { status: 'wait', step: 'victory', reason: '等待胜利界面确认' };
        // Search is unnecessary if the configured copy was drawn. Do not skip an in-flight effect.
        if (this.step === 'search' && !this.engine.pending && !state.promptPending && inZone(state, this.bindings.rankup, 'hand')) this.index++;
        if (this.step === 'settleManipulator' && !this.engine.pending && (!state.promptPending
            || (state.prompt?.effect === 'wokActivate' && state.prompt.sourceInstanceId === this.bindings.wok))) this.index++;
        if (prepareOnly) {
            const offer = this.proposal(state);
            const action = offer && !this.engine.pending && this.select({ ...state, legalActions: [offer] }, this.step);
            return action ? { status: 'probe', action } : { status: 'wait' };
        }
        const result = this.engine.next(state);
        if (result.status === 'action') this.pendingSince = this.now();
        if (result.status === 'confirmed') { this.index++; this.pendingSince = null; }
        return { ...result, step: this.step, label: STEPS[this.index]?.[1] ?? '等待胜利界面' };
    }

    fail(reason) { return this.engine.fail(reason); }

    validate(s) {
        if (!Array.isArray(s.cards) || !Array.isArray(s.legalActions)
            || !Number.isSafeInteger(s.turnNumber) || s.turnNumber < 1
            || !['self', 'opponent'].includes(s.turnPlayer)
            || typeof s.phase !== 'string'
            || !['stable', 'chainPending', 'promptPending', 'interrupted', 'normalSummonAvailable'].every(k => typeof s[k] === 'boolean')
            || !Number.isFinite(s.selfLp) || !Number.isFinite(s.opponentLp)
            || s.selfLp < 0 || s.opponentLp < 0) return '观察缺少完整局面字段';
        const ids = s.cards.map(c => c?.instanceId);
        if (ids.some(id => typeof id !== 'string' || !id) || new Set(ids).size !== ids.length) return '卡片实例 ID 无效或重复';
        if (s.cards.some(c => !Number.isSafeInteger(c.cardId) || !['self', 'opponent'].includes(c.owner)
            || !['hand', 'monster', 'spell', 'grave', 'extra', 'deck', 'material', 'banished'].includes(c.zone)
            || (c.atk !== undefined && !Number.isFinite(c.atk))
            || (c.rank !== undefined && (!Number.isSafeInteger(c.rank) || c.rank < 1))
            || (c.materials !== undefined && (!Array.isArray(c.materials)
                || new Set(c.materials).size !== c.materials.length || c.materials.some(id => !ids.includes(id)))))) return '卡片区域或素材数据无效';
        const actionIds = s.legalActions.map(a => a?.id);
        if (actionIds.some(id => typeof id !== 'string' || !id) || new Set(actionIds).size !== actionIds.length) return '可执行操作 ID 无效或重复';
        return null;
    }

    bind(s) {
        if (s.turnNumber !== 1 || !s.normalSummonAvailable
            || s.cards.some(c => ['monster', 'spell'].includes(c.zone))) return false;
        const find = (id, zones) => s.cards.find(c => c.owner === 'self' && c.cardId === id && zones.includes(c.zone));
        const b = {};
        for (const [key, id] of Object.entries(CARD)) {
            const zones = key === 'rankup' ? ['hand', 'deck'] : ['sage', 'wok'].includes(key) ? ['hand'] : ['extra'];
            const c = find(id, zones);
            if (!c) return false;
            b[key] = c.instanceId;
        }
        const other = s.cards.find(c => c.owner === 'self' && c.zone === 'hand'
            && c.instanceId !== b.sage && NORMALS.has(c.cardId) && c.level === 4);
        if (!other) return false;
        b.normal = other.instanceId;
        this.bindings = b;
        this.startTurn = s.turnNumber;
        return true;
    }

    windowAllowed(s) {
        const opponentStep = ['manipulator', 'settleManipulator', 'wok', 'burn'].includes(this.step);
        const rightTurn = opponentStep
            ? s.turnPlayer === 'opponent' && s.turnNumber === this.startTurn + 1 && ['draw', 'standby'].includes(s.phase)
            : s.turnPlayer === 'self' && s.turnNumber === this.startTurn && s.phase === 'main1';
        if (!rightTurn) return false;
        if (!s.promptPending) return !opponentStep || s.responseWindow === true;
        // Only accept the exact expected optional-effect prompt, never arbitrary target menus.
        const effects = { search: ['ascendedSearch', 'utopia'], attach: ['attachUtopiforce', 'rankup'],
            settleManipulator: ['attachUtopiforce', 'rankup'], burn: ['manipulatorBurn', 'manipulator'],
            numeron: ['dragonarSummon', 'dragonar'], manipulator: ['dragonarSummon', 'dragonar'],
            wok: ['wokActivate', 'wok'] };
        const expected = effects[this.step];
        return Boolean(expected && s.prompt?.effect === expected[0]
            && s.prompt?.sourceInstanceId === this.bindings[expected[1]]);
    }

    proposal(s) {
        const b = this.bindings;
        const id = s.revision + ':' + this.step;
        const act = (kind, key, params = {}) => ({ id, kind, cardInstanceId: b[key], ...params });
        switch (this.step) {
            case 'sage': return act('specialSummon', 'sage');
            case 'normal': return act('normalSummon', 'normal');
            case 'utopia': return act('xyzSummon', 'utopia', { materialInstanceIds: [b.sage, b.normal] });
            case 'ray': return act('xyzSummon', 'ray', { materialInstanceIds: [b.utopia] });
            case 'rankup': return act('activateSpell', 'rankup', { targetInstanceId: b.ray, summonInstanceId: b.dragonar });
            case 'numeron': case 'manipulator':
                return act('activateEffect', 'dragonar', { effect: 'dragonarSummon', summonInstanceId: b[this.step],
                    detachInstanceIds: this.step === 'numeron' ? [b.sage, b.normal] : materials(s, b.dragonar).slice(0, 2) });
            case 'search': return act(inZone(s, b.rankup, 'hand') ? 'declineEffect' : 'activateEffect',
                'utopia', { effect: 'ascendedSearch', searchCardId: CARD.rankup });
            case 'attach': case 'settleManipulator': return act(this.step === 'attach' ? 'activateEffect' : 'declineEffect',
                'rankup', { effect: 'attachUtopiforce', targetInstanceId: b.numeron });
            case 'boost': return act('activateEffect', 'numeron', { effect: 'numeronBoost', detachInstanceIds: [b.rankup] });
            case 'set': return act('setSpell', 'wok');
            case 'end': return { id, kind: 'endTurn' };
            case 'wok': return act('activateSpell', 'wok', { tributeInstanceId: b.numeron, stat: 'atk' });
            case 'burn': return act('activateEffect', 'manipulator', { effect: 'manipulatorBurn' });
            default: return null;
        }
    }

    select(s, step) {
        const b = this.bindings;
        if (!b || !this.windowAllowed(s)) return null;
        const effect = (a, source, key) => a.kind === 'activateEffect' && a.cardInstanceId === b[source] && a.effect === key;
        return s.legalActions.find(a => {
            switch (step) {
                case 'sage': return a.kind === 'specialSummon' && a.cardInstanceId === b.sage
                    && inZone(s, b.sage, 'hand') && !s.cards.some(c => c.owner === 'self' && ['monster', 'spell'].includes(c.zone));
                case 'normal': return a.kind === 'normalSummon' && a.cardInstanceId === b.normal
                    && s.normalSummonAvailable && monster(s, b.sage) && inZone(s, b.normal, 'hand');
                case 'utopia': return a.kind === 'xyzSummon' && a.cardInstanceId === b.utopia
                    && same(a.materialInstanceIds, [b.sage, b.normal]) && monster(s, b.sage) && monster(s, b.normal)
                    && inZone(s, b.utopia, 'extra');
                case 'search': return monster(s, b.utopia) && materials(s, b.utopia).includes(b.sage)
                    && (inZone(s, b.rankup, 'hand')
                        ? a.kind === 'declineEffect' && a.cardInstanceId === b.utopia && a.effect === 'ascendedSearch' && s.promptPending
                        : effect(a, 'utopia', 'ascendedSearch') && a.searchCardId === CARD.rankup && inZone(s, b.rankup, 'deck'));
                case 'ray': return a.kind === 'xyzSummon' && a.cardInstanceId === b.ray
                    && same(a.materialInstanceIds, [b.utopia]) && monster(s, b.utopia)
                    && materials(s, b.utopia).length === 2 && inZone(s, b.ray, 'extra');
                case 'rankup': return a.kind === 'activateSpell' && a.cardInstanceId === b.rankup
                    && a.targetInstanceId === b.ray && a.summonInstanceId === b.dragonar
                    && inZone(s, b.rankup, 'hand') && monster(s, b.ray)
                    && materials(s, b.ray).length === 3 && inZone(s, b.dragonar, 'extra');
                case 'numeron': case 'manipulator': {
                    const target = step === 'numeron' ? 'numeron' : 'manipulator';
                    const available = materials(s, b.dragonar);
                    return effect(a, 'dragonar', 'dragonarSummon') && a.summonInstanceId === b[target]
                        && monster(s, b.dragonar) && inZone(s, b[target], 'extra')
                        && Array.isArray(a.detachInstanceIds) && a.detachInstanceIds.length === 2
                        && new Set(a.detachInstanceIds).size === 2 && contains(available, a.detachInstanceIds)
                        && (step !== 'numeron' || available.length === 4);
                }
                case 'attach': return effect(a, 'rankup', 'attachUtopiforce') && a.targetInstanceId === b.numeron
                    && inZone(s, b.rankup, 'grave') && monster(s, b.numeron);
                case 'boost': return effect(a, 'numeron', 'numeronBoost') && monster(s, b.numeron)
                    && same(a.detachInstanceIds, [b.rankup]) && materials(s, b.numeron).includes(b.rankup);
                case 'set': return a.kind === 'setSpell' && a.cardInstanceId === b.wok
                    && inZone(s, b.wok, 'hand') && this.ready(s);
                case 'end': return a.kind === 'endTurn' && this.ready(s)
                    && inZone(s, b.wok, 'spell') && card(s, b.wok).faceUp === false && card(s, b.wok).setTurn === this.startTurn;
                case 'settleManipulator': return a.kind === 'declineEffect' && a.cardInstanceId === b.rankup
                    && a.effect === 'attachUtopiforce' && s.promptPending && monster(s, b.manipulator);
                case 'wok': return a.kind === 'activateSpell' && a.cardInstanceId === b.wok
                    && a.tributeInstanceId === b.numeron && a.stat === 'atk'
                    && inZone(s, b.wok, 'spell') && card(s, b.wok).faceUp === false
                    && card(s, b.wok).setTurn === this.startTurn && monster(s, b.numeron)
                    && monster(s, b.manipulator) && card(s, b.numeron).atk >= s.opponentLp;
                case 'burn': return effect(a, 'manipulator', 'manipulatorBurn') && monster(s, b.manipulator)
                    && s.lastEvent?.type === 'lpGain' && s.lastEvent.player === 'self'
                    && s.lastEvent.sourceInstanceId === b.wok && s.lastEvent.amount >= s.opponentLp
                    && witnessedTrigger(s);
                default: return false;
            }
        }) ?? null;
    }

    ready(s) {
        const b = this.bindings;
        return monster(s, b.dragonar) && materials(s, b.dragonar).length === 2
            && monster(s, b.numeron) && card(s, b.numeron).atk >= s.opponentLp;
    }

    confirm(step, before, after, action) {
        const b = this.bindings;
        const moved = (key, zone) => inZone(after, b[key], zone);
        switch (step) {
            case 'sage': case 'normal': return monster(after, b[step]) && !inZone(after, b[step], 'hand')
                && (step !== 'normal' || after.normalSummonAvailable === false);
            case 'utopia': return monster(after, b.utopia) && same(materials(after, b.utopia), [b.sage, b.normal])
                && moved('sage', 'material') && moved('normal', 'material');
            case 'search': return moved('rankup', 'hand') && (action.kind !== 'declineEffect' || !after.promptPending);
            case 'settleManipulator': return monster(after, b.manipulator) && !after.promptPending;
            case 'ray': return monster(after, b.ray) && same(materials(after, b.ray), [b.utopia, b.sage, b.normal]) && moved('utopia', 'material');
            case 'rankup': return monster(after, b.dragonar) && same(materials(after, b.dragonar), [b.ray, b.utopia, b.sage, b.normal])
                && moved('ray', 'material') && moved('rankup', 'grave');
            case 'numeron': case 'manipulator': {
                const expected = materials(before, b.dragonar).filter(id => !action.detachInstanceIds.includes(id));
                return monster(after, b[step]) && same(materials(after, b.dragonar), expected)
                    && action.detachInstanceIds.every(id => inZone(after, id, 'grave'));
            }
            case 'attach': return moved('rankup', 'material') && materials(after, b.numeron).includes(b.rankup);
            case 'boost': {
                const rankSum = before.cards.filter(c => c.zone === 'monster' && c.faceUp === true && Number.isFinite(c.rank))
                    .reduce((sum, c) => sum + c.rank, 0);
                return monster(after, b.numeron) && card(after, b.numeron).atk === card(before, b.numeron).atk + rankSum * 1000
                    && moved('rankup', 'grave') && !materials(after, b.numeron).includes(b.rankup);
            }
            case 'set': return moved('wok', 'spell') && card(after, b.wok).faceUp === false && card(after, b.wok).setTurn === this.startTurn;
            case 'end': return after.turnPlayer === 'opponent' && after.turnNumber === this.startTurn + 1;
            case 'wok': return moved('numeron', 'grave') && moved('wok', 'grave') && monster(after, b.manipulator)
                && after.selfLp - before.selfLp === card(before, b.numeron).atk
                && after.lastEvent?.type === 'lpGain' && after.lastEvent.sourceInstanceId === b.wok
                && after.lastEvent.amount === card(before, b.numeron).atk
                && after.lastEvent.player === 'self' && witnessedTrigger(after);
            case 'burn': return monster(after, b.manipulator)
                && after.opponentLp === Math.max(0, before.opponentLp - before.lastEvent.amount);
            default: return false;
        }
    }
}
