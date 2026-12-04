const { test } = require('node:test');
const assert = require('node:assert/strict');
const createPolicy = require('../focused-notifications.cjs');

const policies = Object.fromEntries(['codex', 'chatgpt', 'dot'].map(mode => [mode, createPolicy(mode)]));
function deliveredTo(notification, context) {
  return Object.entries(policies).filter(([, p]) => p.allows(notification, context)).map(([mode]) => mode);
}

test('each notification reaches only its owning product', () => {
  const cases = [
    [{ kind: 'turn-complete', hostId: 'local' }, 'codex'],
    [{ kind: 'permission', hostId: 'ssh:work' }, 'codex'],
    [{ kind: 'question', hostId: 'cloud' }, 'codex'],
    [{ kind: 'turn-complete', hostId: 'chatgpt:account:user' }, 'chatgpt'],
    [{ navigationPath: '/c/conversation' }, 'chatgpt'],
    [{ kind: 'agent-message', primaryDotMessage: { roomId: 'mine' } }, 'dot'],
    [{ kind: 'permission', hostId: 'cloud', fromDot: true }, 'dot'],
    [{ id: 'worktree-init-failed-123' }, 'codex'],
  ];
  for (const [notification, target] of cases) assert.deepEqual(deliveredTo(notification), [target]);
});

test('other Dots and unclassified notifications are suppressed', () => {
  assert.deepEqual(deliveredTo({ kind: 'agent-message', conversationId: 'other-dot' }), []);
  assert.deepEqual(deliveredTo({ fromDot: true, hostId: 'cloud' }, { primaryDot: false }), []);
  assert.deepEqual(deliveredTo({ kind: 'turn-complete' }), []);
  assert.deepEqual(deliveredTo({ fromDot: true }, { primaryDot: true }), ['dot']);
});

test('thread source metadata identifies ChatGPT on a shared host', () => {
  assert.deepEqual(deliveredTo({ kind: 'turn-complete', hostId: 'shared-host' }, { sourceKind: 'chatgpt' }), ['chatgpt']);
});

test('ChatGPT count excludes Codex, Work threads, other accounts, read entries and duplicates', () => {
  const hostId = 'chatgpt:account:user';
  const entries = [
    { sourceKind: 'chatgpt', hostId, threadId: 'unread', asyncStatus: 4 },
    { sourceKind: 'chatgpt', hostId, threadId: 'unread', asyncStatus: 4 },
    { sourceKind: 'chatgpt', hostId, threadId: 'read', asyncStatus: null },
    { sourceKind: 'chatgpt', hostId, threadId: 'optimistically-read', asyncStatus: 4 },
    { sourceKind: 'chatgpt', hostId, threadId: 'work', conversationOrigin: 'tpp', asyncStatus: 4 },
    { sourceKind: 'app-server', hostId: 'local', threadId: 'codex', asyncStatus: 4 },
    { sourceKind: 'chatgpt', hostId: 'chatgpt:other:user', threadId: 'other', asyncStatus: 4 },
  ];
  const status = e => e.threadId === 'optimistically-read' ? null : e.asyncStatus;
  assert.equal(policies.chatgpt.chatgptCount(entries, hostId, status), 1);
  assert.equal(policies.chatgpt.chatgptCount(entries, null, status), 0);
  entries[0].asyncStatus = entries[1].asyncStatus = null;
  assert.equal(policies.chatgpt.chatgptCount(entries, hostId, status), 0);
});

test('Dot count follows its room unread state, mute state and unavailable message count', () => {
  assert.equal(policies.dot.dotCount({ hasUnread: true, unreadMessageCount: 3 }), 3);
  assert.equal(policies.dot.dotCount({ hasUnread: true, unreadMessageCount: null }), 1);
  assert.equal(policies.dot.dotCount({ hasUnread: false, unreadMessageCount: 3 }), 0);
  assert.equal(policies.dot.dotCount(null), 0);
});
