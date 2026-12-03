import { test } from 'node:test';
import assert from 'node:assert/strict';
import { RuleEngine } from '../strategy/engine.mjs';

const action = { id: 'summon:instance-1', kind: 'normalSummon', cardInstanceId: 'instance-1' };
const state = (revision, extra = {}) => ({
    revision, deckId: 'fixture', stable: true, turnPlayer: 'self', phase: 'main1',
    chainPending: false, promptPending: false, legalActions: [action],
    hand: ['instance-1'], monsters: [], ...extra,
});
const rule = (id, priority) => ({
    id, priority,
    matches: s => s.hand.includes('instance-1'),
    choose: s => s.legalActions[0],
    confirmed: (before, after, selected) => before.hand.includes(selected.cardInstanceId)
        && !after.hand.includes(selected.cardInstanceId)
        && after.monsters.includes(selected.cardInstanceId),
});
const engine = () => new RuleEngine({ deckId: 'fixture', rules: [rule('summon', 1)] });

test('priority selects one action; repeated observations cannot dispatch it again', () => {
    const e = new RuleEngine({ deckId: 'fixture', rules: [rule('low', 1), rule('high', 2)] });
    assert.equal(e.next(state(1)).ruleId, 'high');
    assert.equal(e.next(state(1)).status, 'wait');
    assert.equal(e.next(state(2)).status, 'wait');
    assert.equal(e.next(state(3, { hand: [], monsters: ['instance-1'] })).status, 'confirmed');
    assert.equal(e.next(state(4, { hand: [], monsters: ['instance-1'] })).status, 'unsupported');
});

test('animation, opponent turn, chain and selection prompt block dispatch', () => {
    for (const extra of [{ stable: false }, { turnPlayer: 'opponent' },
        { chainPending: true }, { promptPending: true }, { phase: 'battle' }]) {
        assert.equal(engine().next(state(1, extra)).status, 'wait');
    }
});

test('deck mismatch and unavailable action pause execution', () => {
    assert.equal(engine().next(state(1, { deckId: 'other' })).status, 'paused');
    const invalid = { ...rule('invalid', 1), choose: () => ({ id: 'not-available' }) };
    const e = new RuleEngine({ deckId: 'fixture', rules: [invalid] });
    assert.equal(e.next(state(1)).status, 'paused');
});

test('timeout pauses rather than retrying, and recovery requires a fresh observation', () => {
    const e = engine();
    e.next(state(1));
    assert.equal(e.fail().status, 'paused');
    assert.equal(e.next(state(2)).status, 'paused');
    e.resume();
    assert.equal(e.next(state(1)).status, 'wait');
    assert.equal(e.next(state(3, { hand: [], monsters: ['instance-1'] })).status, 'unsupported');
});

test('mutating caller state or returned action does not alter pending confirmation', () => {
    const e = engine();
    const before = state(1);
    const decision = e.next(before);
    before.hand.length = 0;
    decision.action.cardInstanceId = 'wrong';
    assert.equal(e.next(state(2, { hand: [], monsters: ['instance-1'] })).status, 'confirmed');
});
