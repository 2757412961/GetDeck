import { CARD } from '../utopia-ftk.mjs';

/** Synthetic observations, not a game simulator or captured Master Duel replay. */
export function demoObservations({ rankupInHand = false, attachPrompt = true } = {}) {
    const make = (instanceId, cardId, zone, extra = {}) => ({ instanceId, cardId, owner: 'self', zone, ...extra });
    const s = {
        revision: 0, deckId: 'utopia-ftk', turnNumber: 1, turnPlayer: 'self', phase: 'main1',
        stable: true, chainPending: false, promptPending: false, interrupted: false,
        normalSummonAvailable: true, selfLp: 8000, opponentLp: 8000, winner: null, legalActions: [],
        cards: [
            make('sage', CARD.sage, 'hand', { level: 4 }), make('normal', 9979, 'hand', { level: 4 }),
            make('wok', CARD.wok, 'hand'), make('rankup', CARD.rankup, rankupInHand ? 'hand' : 'deck'),
            ...['utopia', 'ray', 'dragonar', 'numeron', 'manipulator'].map((key, i) =>
                make(key, CARD[key], 'extra', { rank: [4, 4, 12, 1, 2][i], atk: key === 'numeron' ? 0 : 2500, materials: [] })),
        ],
    };
    const c = id => s.cards.find(c => c.instanceId === id);
    const onField = id => Object.assign(c(id), { zone: 'monster', faceUp: true, negated: false });
    const xyz = (id, ids) => {
        onField(id); c(id).materials = ids;
        ids.forEach(id => { c(id).zone = 'material'; c(id).materials = []; });
    };
    const prompt = (sourceInstanceId, effect) => { s.promptPending = true; s.prompt = { sourceInstanceId, effect }; };
    const clear = () => { s.promptPending = false; delete s.prompt; };
    const frames = [];
    const snapshot = () => { s.revision++; frames.push(structuredClone(s)); };
    const event = (id, action, apply) => {
        s.legalActions = [{ id, ...action }]; snapshot();
        apply(); s.legalActions = []; snapshot();
    };
    event('special-sage', { kind: 'specialSummon', cardInstanceId: 'sage' }, () => onField('sage'));
    event('normal-summon', { kind: 'normalSummon', cardInstanceId: 'normal' }, () => { onField('normal'); s.normalSummonAvailable = false; });
    event('xyz-utopia', { kind: 'xyzSummon', cardInstanceId: 'utopia', materialInstanceIds: ['sage', 'normal'] }, () => {
        xyz('utopia', ['sage', 'normal']); prompt('utopia', 'ascendedSearch');
    });
    event('search-rankup', rankupInHand
        ? { kind: 'declineEffect', cardInstanceId: 'utopia', effect: 'ascendedSearch' }
        : { kind: 'activateEffect', cardInstanceId: 'utopia', effect: 'ascendedSearch', searchCardId: CARD.rankup },
    () => { c('rankup').zone = 'hand'; clear(); });
    event('xyz-ray', { kind: 'xyzSummon', cardInstanceId: 'ray', materialInstanceIds: ['utopia'] }, () => xyz('ray', ['utopia', 'sage', 'normal']));
    event('rank-up', { kind: 'activateSpell', cardInstanceId: 'rankup', targetInstanceId: 'ray', summonInstanceId: 'dragonar' }, () => {
        xyz('dragonar', ['ray', 'utopia', 'sage', 'normal']); c('rankup').zone = 'grave';
    });
    event('summon-numeron', { kind: 'activateEffect', cardInstanceId: 'dragonar', effect: 'dragonarSummon', summonInstanceId: 'numeron', detachInstanceIds: ['sage', 'normal'] }, () => {
        c('dragonar').materials = ['ray', 'utopia']; c('sage').zone = c('normal').zone = 'grave';
        onField('numeron'); prompt('rankup', 'attachUtopiforce');
    });
    event('attach-rankup', { kind: 'activateEffect', cardInstanceId: 'rankup', effect: 'attachUtopiforce', targetInstanceId: 'numeron' }, () => {
        c('numeron').materials = ['rankup']; c('rankup').zone = 'material'; clear();
    });
    event('boost-numeron', { kind: 'activateEffect', cardInstanceId: 'numeron', effect: 'numeronBoost', detachInstanceIds: ['rankup'] }, () => {
        c('numeron').materials = []; c('rankup').zone = 'grave'; c('numeron').atk = 13000;
    });
    event('set-wok', { kind: 'setSpell', cardInstanceId: 'wok' }, () => Object.assign(c('wok'), { zone: 'spell', faceUp: false, setTurn: 1 }));
    event('end-turn', { kind: 'endTurn' }, () => {
        s.turnNumber = 2; s.turnPlayer = 'opponent'; s.phase = 'draw'; s.responseWindow = true;
    });
    event('summon-manipulator', { kind: 'activateEffect', cardInstanceId: 'dragonar', effect: 'dragonarSummon', summonInstanceId: 'manipulator', detachInstanceIds: ['ray', 'utopia'] }, () => {
        c('dragonar').materials = []; c('ray').zone = c('utopia').zone = 'grave'; onField('manipulator');
        if (attachPrompt) prompt('rankup', 'attachUtopiforce');
    });
    if (attachPrompt) event('decline-attach', { kind: 'declineEffect', cardInstanceId: 'rankup', effect: 'attachUtopiforce' }, clear);
    event('activate-wok', { kind: 'activateSpell', cardInstanceId: 'wok', tributeInstanceId: 'numeron', stat: 'atk' }, () => {
        c('numeron').zone = c('wok').zone = 'grave'; s.selfLp = 21000;
        s.lastEvent = { type: 'lpGain', player: 'self', sourceInstanceId: 'wok', amount: 13000, chainLink: 1, canTrigger: true };
        prompt('manipulator', 'manipulatorBurn');
    });
    event('burn', { kind: 'activateEffect', cardInstanceId: 'manipulator', effect: 'manipulatorBurn' }, () => {
        s.opponentLp = 0; clear();
    });
    s.winner = 'self'; snapshot();
    return frames;
}
