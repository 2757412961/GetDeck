import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { UtopiaFtkStrategy, CARD } from '../strategy/utopia-ftk.mjs';
import { demoObservations } from '../strategy/examples/utopia-demo.mjs';

const card = (s, id) => s.cards.find(c => c.instanceId === id);
function atAction(id, options) {
    const strategy = new UtopiaFtkStrategy();
    for (const frame of demoObservations(options)) {
        if (frame.legalActions[0]?.id === id) return { strategy, frame };
        const decision = strategy.next(frame);
        assert.ok(['action', 'confirmed', 'wait'].includes(decision.status), JSON.stringify(decision));
    }
    throw Error(`Missing action ${id}`);
}

test('full route dispatches and confirms all actions, then requires a victory observation', () => {
    const strategy = new UtopiaFtkStrategy();
    const frames = demoObservations();
    const results = frames.map(frame => strategy.next(frame));
    assert.equal(results.filter(r => r.status === 'action').length, 15);
    assert.equal(results.filter(r => r.status === 'confirmed').length, 15);
    assert.equal(results.at(-2).status, 'confirmed');
    const waiting = structuredClone(frames.at(-2)); waiting.revision = 100;
    assert.equal(strategy.next(waiting).status, 'wait');
    assert.equal(strategy.next({ ...frames.at(-1), revision: 101 }).status, 'complete');
});

test('drawn rank-up declines the unnecessary search prompt', () => {
    const strategy = new UtopiaFtkStrategy();
    const results = demoObservations({ rankupInHand: true }).map(frame => strategy.next(frame));
    assert.equal(results.find(r => r.ruleId === 'utopia-ftk:search').action.kind, 'declineEffect');
    assert.equal(results.at(-1).status, 'complete');
});

test('drawn rank-up without a prompt skips searching; absent second attach prompt is skipped', () => {
    const frames = demoObservations({ rankupInHand: true, attachPrompt: false });
    const strategy = new UtopiaFtkStrategy();
    for (const s of frames) {
        if (s.legalActions[0]?.id === 'search-rankup' || s.revision === 8) continue;
        if (s.revision === 6) { s.promptPending = false; delete s.prompt; }
        const result = strategy.next(s);
        assert.ok(!['paused', 'unsupported'].includes(result.status), JSON.stringify(result));
    }
    assert.equal(strategy.step, 'victory');
});

test('missing starter, unavailable normal summon or occupied field leaves route unsupported', () => {
    for (const mutate of [
        s => { s.cards = s.cards.filter(c => c.cardId !== CARD.wok); },
        s => { s.normalSummonAvailable = false; },
        s => { card(s, 'normal').zone = 'monster'; },
    ]) {
        const s = demoObservations()[0]; mutate(s);
        assert.equal(new UtopiaFtkStrategy().next(s).status, 'unsupported');
    }
});

test('unknown prompts and no quick-effect response window never dispatch an action', () => {
    const { strategy, frame } = atAction('summon-manipulator');
    frame.responseWindow = false;
    assert.equal(strategy.next(frame).status, 'wait');
    frame.revision++; frame.responseWindow = true; frame.promptPending = true;
    frame.prompt = { effect: 'unrelated', sourceInstanceId: 'dragonar' };
    assert.equal(strategy.next(frame).status, 'wait');
});

test('named Dragonar prompt can prepare the correct summon on either turn', () => {
    for (const id of ['summon-numeron', 'summon-manipulator']) {
        const { strategy, frame } = atAction(id);
        frame.promptPending = true;
        frame.prompt = { effect: 'dragonarSummon', sourceInstanceId: 'dragonar' };
        assert.equal(strategy.next(frame, { prepareOnly: true }).status, 'probe');
        assert.equal(strategy.next(frame).status, 'action');
    }
});

test('entering End does not confirm that the opponent turn has started', () => {
    const { strategy, frame } = atAction('end-turn');
    assert.equal(strategy.next(frame).status, 'action');
    assert.equal(strategy.next({ ...frame, revision: frame.revision + 1, phase: 'end' }).status, 'wait');
    assert.equal(strategy.step, 'end');
    assert.equal(strategy.next({ ...frame, revision: frame.revision + 2, turnNumber: 2, turnPlayer: 'opponent', phase: 'draw' }).status,
        'confirmed');
});

test('a named Wok response does not get stuck at an absent optional attachment', () => {
    const { strategy, frame } = atAction('activate-wok', { attachPrompt: false });
    assert.equal(strategy.step, 'settleManipulator');
    frame.promptPending = true;
    frame.prompt = { effect: 'wokActivate', sourceInstanceId: 'wok' };
    assert.equal(strategy.next(frame, { prepareOnly: true }).status, 'probe');
    assert.equal(strategy.next(frame).status, 'action');
});

test('unrelated victory cannot complete a route and a terminal burn requires a readable zero LP', () => {
    const first = demoObservations()[0];
    assert.equal(new UtopiaFtkStrategy().next({ ...first, winner: 'self' }).status, 'paused');
    for (const terminalOpponentLp of [0, null]) {
        const { strategy, frame } = atAction('burn');
        assert.equal(strategy.next(frame).status, 'action');
        const terminal = { ...frame, revision: frame.revision + 1, winner: 'self', terminalOpponentLp };
        assert.equal(strategy.next(terminal).status, terminalOpponentLp === 0 ? 'confirmed' : 'paused');
        if (terminalOpponentLp === 0) assert.equal(strategy.next({ ...terminal, revision: terminal.revision + 1 }).status, 'complete');
    }
});

test('repeated frames, unstable animation and unresolved chains do not advance or duplicate actions', () => {
    const strategy = new UtopiaFtkStrategy();
    const [before, after] = demoObservations();
    assert.equal(strategy.next(before).status, 'action');
    assert.equal(strategy.next(before).status, 'wait');
    assert.equal(strategy.next({ ...after, stable: false }).status, 'wait');
    assert.equal(strategy.next({ ...after, revision: 3, chainPending: true }).status, 'wait');
    assert.equal(strategy.step, 'sage');
    assert.equal(strategy.next({ ...after, revision: 4 }).status, 'confirmed');
});

test('detach cost without successful summon does not confirm dragonar effect', () => {
    const { strategy, frame } = atAction('summon-numeron');
    assert.equal(strategy.next(frame).status, 'action');
    frame.revision++; card(frame, 'dragonar').materials = ['ray', 'utopia'];
    card(frame, 'sage').zone = card(frame, 'normal').zone = 'grave';
    assert.equal(strategy.next(frame).status, 'wait');
    assert.equal(strategy.step, 'numeron');
});

test('wrong target, missing material, reused material and wrong stat are rejected', () => {
    const mutations = [
        ['rank-up', s => { s.legalActions[0].targetInstanceId = 'utopia'; }],
        ['summon-numeron', s => { s.legalActions[0].detachInstanceIds = ['sage', 'sage']; }],
        ['boost-numeron', s => { card(s, 'numeron').materials = []; }],
        ['activate-wok', s => { s.legalActions[0].stat = 'def'; }],
        ['activate-wok', s => { card(s, 'manipulator').owner = 'opponent'; }],
    ];
    for (const [id, mutate] of mutations) {
        const { strategy, frame } = atAction(id); mutate(frame);
        assert.equal(strategy.next(frame).status, 'unsupported', id);
    }
});

test('wok cannot fire from hand, from a current-turn set or without lethal ATK', () => {
    for (const mutate of [
        s => { card(s, 'wok').zone = 'hand'; },
        s => { card(s, 'wok').setTurn = 2; },
        s => { card(s, 'numeron').atk = 1000; },
        s => { card(s, 'manipulator').negated = true; },
    ]) {
        const { strategy, frame } = atAction('activate-wok'); mutate(frame);
        assert.equal(strategy.next(frame).status, 'unsupported');
    }
});

test('burn requires the correct LP gain, last chain link and live trigger timing', () => {
    for (const mutate of [
        s => { s.lastEvent.chainLink = 2; },
        s => { s.lastEvent.canTrigger = false; },
        s => { s.lastEvent.sourceInstanceId = 'unrelated'; },
        s => { s.lastEvent.amount = 1000; },
    ]) {
        const { strategy, frame } = atAction('burn'); mutate(frame);
        assert.equal(strategy.next(frame).status, 'unsupported');
    }
});

test('interruption, malformed observations, turn overflow and timeout pause the route', () => {
    for (const mutate of [
        s => { s.interrupted = true; },
        s => { delete s.opponentLp; },
        s => { s.cards.push(structuredClone(s.cards[0])); },
        s => { s.legalActions.push(structuredClone(s.legalActions[0])); },
        s => { card(s, 'numeron').atk = Infinity; },
    ]) {
        const s = demoObservations()[0]; mutate(s);
        assert.equal(new UtopiaFtkStrategy().next(s).status, 'paused');
    }
    const { strategy, frame } = atAction('normal-summon');
    assert.equal(strategy.next({ ...frame, turnNumber: 3 }).status, 'paused');
    const other = new UtopiaFtkStrategy(); other.next(demoObservations()[0]);
    assert.equal(other.fail('timeout').status, 'paused');
    assert.equal(other.next({ ...demoObservations()[0], revision: 10 }).status, 'paused');
});

test('reference deck counts and IDs match the recognition database', async () => {
    const load = path => readFile(new URL(path, import.meta.url), 'utf8').then(JSON.parse);
    const [deck, database] = await Promise.all([load('../strategy/decks/utopia-ftk.json'), load('../public/card_data.json')]);
    assert.equal(deck.main.reduce((sum, c) => sum + c.count, 0), 40);
    assert.equal(deck.extra.reduce((sum, c) => sum + c.count, 0), 9);
    const ids = new Set(database.map(c => c.id));
    for (const c of [...deck.main, ...deck.extra]) assert.ok(ids.has(c.konamiId) && c.nameZh);
});

test('confirmation timeout is bounded even when only stale frames arrive', () => {
    let time = 0;
    const strategy = new UtopiaFtkStrategy({ actionTimeoutMs: 100, now: () => time });
    const frame = demoObservations()[0];
    assert.equal(strategy.next(frame).status, 'action');
    time = 99;
    assert.equal(strategy.next(frame).status, 'wait');
    time = 100;
    assert.equal(strategy.next(frame).status, 'paused');
    time = 101;
    assert.equal(strategy.next(demoObservations()[1]).status, 'paused');
});

test('CLI demo succeeds; invalid JSON exits with an error', () => {
    const cli = fileURLToPath(new URL('../strategy/cli.mjs', import.meta.url));
    const demo = spawnSync(process.execPath, [cli, '--demo'], { encoding: 'utf8' });
    assert.equal(demo.status, 0, demo.stderr);
    const decisions = demo.stdout.trim().split('\n').map(JSON.parse);
    assert.equal(decisions.at(-1).status, 'complete');
    const invalid = spawnSync(process.execPath, [cli], { input: '{invalid}\n', encoding: 'utf8' });
    assert.equal(invalid.status, 1);
});

test('menu preparation proposes each move and only confirmed observations advance the route', () => {
    for (const options of [{}, {rankupInHand: true, attachPrompt: false}]) {
        const strategy = new UtopiaFtkStrategy();
        const frames = demoObservations(options);
        for (const frame of frames) {
            const expectedAction = frame.legalActions[0];
            frame.legalActions = [];
            if (expectedAction) {
                const plan = strategy.next(frame, {prepareOnly: true});
                assert.equal(plan.status, 'probe');
                assert.equal(plan.action.kind, expectedAction.kind);
                assert.equal(plan.action.cardInstanceId, expectedAction.cardInstanceId);
                frame.legalActions = [plan.action];
            }
            const decision = strategy.next(frame);
            assert.ok(['confirmed', 'action', 'wait', 'complete'].includes(decision.status), JSON.stringify(decision));
            if (expectedAction) assert.equal(decision.status, 'action');
        }
        assert.equal(strategy.step, 'victory');
    }
});
