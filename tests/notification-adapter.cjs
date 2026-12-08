// Execute the actual selectors and native delivery guards extracted from the
// patched installed bundle, with mixed unread sources and no real OS alerts.
const vm = require('node:vm');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const createPolicy = require('../focused-notifications.cjs');
const fixtures = JSON.parse(fs.readFileSync(0, 'utf8'));
const state = {
  primary: { id: 'my-dot', active_root_thread_id: 'dot-root', is_primary: true },
  room: { data: { hasUnread: true, unreadMessageCount: 3 } },
  profiles: [{ active_root_thread_id: 'dot-root' }, { active_root_thread_id: 'other-dot-root' }],
  subagents: new Set(['subagent']),
  automations: { unreadRunCount: 2, unreadAutomationThreadIds: new Set(['automation']) },
  sidebar: { allSidebarThreadKeys: ['coding', 'dot-root', 'other-dot-root', 'subagent', 'automation'] },
  unread: ['coding', 'dot-root', 'other-dot-root', 'subagent', 'automation'],
  primaryFeature: false,
  unreadLegacyCodex: [],
  host: 'chatgpt:account:user',
  catalog: [
    { sourceKind: 'chatgpt', hostId: 'chatgpt:account:user', threadId: 'chat', asyncStatus: 4 },
    { sourceKind: 'chatgpt', hostId: 'chatgpt:account:user', threadId: 'read-chat', asyncStatus: 4 },
    { sourceKind: 'chatgpt', hostId: 'chatgpt:other:user', threadId: 'other-account', asyncStatus: 4 },
    { sourceKind: 'chatgpt', hostId: 'chatgpt:account:user', threadId: 'work', conversationOrigin: 'tpp', asyncStatus: 4 },
  ],
};
const get = (atom, arg) => atom === 'conversationId' ? arg : atom === 'override'
  ? arg === 'read-chat' ? { hostId: state.host, status: null } : null
  : state[atom];
const codingContext = {
  A: { un: (_, fn) => fn({ get }) }, k: { u: null }, pm: 'subagents',
  pp: { P: 'automations' }, pv: 'unreadLegacyCodex', pf: { bd: 'sidebar' }, po: { Tr: 'profiles' },
  pd: { DU: 'primary' }, pe: { Qh: 'unread' }, o7: { lP: 'product' },
  uW: { Pc: threadId => ({ kind: 'local', threadId }) }, uL: { ic: 'conversationId' },
};
function badge(mode) {
  return vm.runInNewContext(fixtures[mode].badge, {
    focusedNotifications: createPolicy(mode), get,
    A: { un: (_, fn) => fn({ get: (atom, arg) => atom === 'codingBadge'
      ? vm.runInNewContext(fixtures.codex.codingBadge, codingContext) : get(atom, arg) }) },
    py: 'codingBadge', pd: { DU: 'primary' }, pM: { ZK: 'room' },
    ij: { n: 'host' }, ih: { zS: 'catalog', uX: entries => entries }, h8: { Tp: 'override' },
    C: { un: (_, fn) => fn({ get }) }, k: { u: null },
    hH: { DU: 'primary', aB: 'primaryFeature' }, pt: { ZK: 'room' },
    st: { n: 'host' }, rJ: { zS: 'catalog', uX: entries => entries }, hO: { Tp: 'override' },
    h$: 'subagents', hK: { P: 'automations' }, hX: { bd: 'sidebar' },
    hG: { Tr: 'profiles' }, hM: { Qh: 'unread' },
    um: { Pc: threadId => ({ kind: 'local', threadId }), OC: key => key },
    uN: { ic: 'conversationId' },
  });
}
assert.equal(badge('codex'), 3);
state.primaryFeature = true;
assert.equal(badge('codex'), 3);
assert.equal(badge('chatgpt'), 1);
assert.equal(badge('dot'), 3);
state.room.data.hasUnread = false;
assert.equal(badge('dot'), 0);
state.primary = null;
assert.equal(badge('dot'), 0);
state.catalog = [];
assert.equal(badge('chatgpt'), 0);
state.unread = [];
state.automations.unreadRunCount = 0;
assert.equal(badge('codex'), 0);

for (const mode of Object.keys(fixtures)) {
  const deliver = new Function('globalThis', `return function(e,t,r,n,i,s){${fixtures[mode].nativeGuard}return 'delivered';}`)(
    { __focusedNotifications: createPolicy(mode) });
  for (const [owner, notification] of [
    ['codex', { kind: 'question', hostId: 'local' }],
    ['chatgpt', { kind: 'turn-complete', hostId: state.host }],
    ['dot', { kind: 'agent-message', primaryDotMessage: { roomId: 'my-room' } }],
  ]) {
    const reasons = [];
    const result = deliver(notification, null, null, () => {}, null, reason => reasons.push(reason));
    assert.equal(result === 'delivered', owner === mode);
    assert.deepEqual(reasons, owner === mode ? [] : ['disabled']);
  }
}
