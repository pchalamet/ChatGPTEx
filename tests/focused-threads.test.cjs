const { test } = require('node:test');
const assert = require('node:assert/strict');
const createPolicy = require('../focused-threads.cjs');
const coding = createPolicy('codex');
const chat = createPolicy('chatgpt');

test('ownership follows thread provenance, including older Codex tasks', () => {
  for (const [entry, owner] of [
    [{ sourceKind: 'chatgpt', conversationOrigin: null }, 'chatgpt'],
    [{ sourceKind: 'chatgpt', conversationOrigin: 'tpp' }, 'codex'],
    [{ sourceKind: 'local', hostId: 'local' }, 'codex'],
    [{ sourceKind: 'cloud', hostId: 'cloud' }, 'codex'],
  ]) {
    assert.equal(coding.allows(entry), owner === 'codex');
    assert.equal(chat.allows(entry), owner === 'chatgpt');
  }
  assert.equal(coding.allows(null), false);
  assert.equal(chat.allows(null), false);
});

test('titles do not determine ownership', () => {
  assert.equal(chat.allows({ sourceKind: 'chatgpt', displayTitle: 'Fix a coding bug' }), true);
  assert.equal(coding.allows({ sourceKind: 'local', displayTitle: 'Plan a vacation' }), true);
});

test('pagination filters intersect the requested product and retain project constraints', () => {
  const filter = { projectId: 'project', includeThreadIds: ['pinned'], excludeThreadIds: ['archived'] };
  assert.deepEqual(chat.pageFilter('chatgpt:account:user', filter), {
    includeAll: true, cwdValues: [], cwdPrefixes: [], ...filter, conversationOrigin: 'non-tpp',
  });
  assert.equal(coding.pageFilter('chatgpt:account:user').conversationOrigin, 'tpp');
  assert.equal(coding.conflicts('chatgpt:account:user', { conversationOrigin: 'non-tpp' }), true);
  assert.equal(chat.conflicts('chatgpt:account:user', { conversationOrigin: 'tpp' }), true);
  assert.equal(chat.conflicts('chatgpt:account:user', filter), false);
  assert.equal(chat.allowsHost('local'), false);
  assert.equal(chat.allowsHost('ssh:server'), false);
  assert.equal(chat.allowsHost('chatgpt:account:user'), true);
  assert.equal(coding.allowsHost('ssh:server'), true);
});

test('Dot keeps its existing catalog behavior', () => {
  const dot = createPolicy('dot');
  const filter = { projectId: 'project' };
  assert.equal(dot.pageFilter('chatgpt:account:user', filter), filter);
  assert.equal(dot.allowsHost('local'), true);
  assert.equal(dot.allows({ sourceKind: 'chatgpt' }), true);
});

test('search filters local, cloud, ChatGPT and Dot results while retaining actions', () => {
  for (const [result, codex, chatgpt] of [
    [{ kind: 'local', threadId: 'coding' }, true, false],
    [{ kind: 'local', isAeonThread: true }, false, false],
    [{ kind: 'chatgpt', conversationId: 'chat' }, false, true],
    [{ kind: 'chatgpt', conversationOrigin: 'tpp' }, true, false],
    [{ kind: 'dot' }, false, false],
    [{ kind: 'action' }, true, true],
  ]) {
    assert.equal(coding.allowsSearchResult(result), codex);
    assert.equal(chat.allowsSearchResult(result), chatgpt);
  }
});
