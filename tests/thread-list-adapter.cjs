const vm = require('node:vm');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const createPolicy = require('../focused-threads.cjs');
const fixtures = JSON.parse(fs.readFileSync(0, 'utf8'));

for (const [mode, fixture] of Object.entries(fixtures)) {
  const atoms = {
    vP: (_, value) => ({ value }),
    bD: (_, initial) => ({ initial, keyed: new Map() }),
    A4: (_, read, write) => ({ read, write }),
  };
  const get = (atom, key) => atom.read ? atom.read({ get })
    : atom.keyed ? atom.keyed.has(key) ? atom.keyed.get(key)
      : typeof atom.initial === 'function' ? atom.initial(key) : atom.initial : atom.value;
  const set = (atom, ...args) => {
    if (atom.write) return atom.write(args[0], { get, set });
    if (atom.keyed) return atom.keyed.set(args[0], args[1]);
    atom.value = typeof args[0] === 'function' ? args[0](atom.value) : args[0];
  };
  const focusedThreads = createPolicy(mode);
  const load = name => {
    const exports = {};
    const require = id => id === 'Q840' ? atoms : id === 'OWtl' ? { u: null }
      : id === 'QYuq' ? { $: initial => ({ initial, keyed: new Map() }) } : {};
    require.d = (_, getters, values) => {
      for (const [name, get] of Object.entries(getters)) Object.defineProperty(exports, name, { get });
      Object.assign(exports, values);
    };
    vm.runInNewContext('(' + fixture.modules[name] + ')', { focusedThreads })(null, exports, require);
    return exports;
  };
  const history = load('p0Ph');
  set(history.f4, 'coding', 'tpp');
  set(history.f4, 'chat', null);
  set(history.mD, ['coding', 'chat']);
  assert.deepEqual(Array.from(get(history.mD)), ['coding', 'chat']);
  // Updater writes must see the unfiltered underlying cache. Otherwise one
  // product's read view can accidentally discard the other product's history.
  let seen;
  set(history.mD, old => { seen = old; return [...old, 'new-chat']; });
  assert.deepEqual(Array.from(seen), ['coding', 'chat']);
  assert.equal(get(history.mD).includes('coding'), true);
  assert.equal(get(history.mD).includes('new-chat'), true);

  const origins = load('VrzK');
  assert.equal(origins.r('tpp', 'all'), mode !== 'chatgpt');
  assert.equal(origins.r(null, 'all'), mode !== 'codex');
  assert.equal(origins.r('tpp', 'chats'), false);
  const visible = get(history.mD).filter(id => origins.r(get(history.f4, id), 'all'));
  assert.deepEqual(Array.from(visible), mode === 'codex' ? ['coding']
    : mode === 'chatgpt' ? ['chat', 'new-chat'] : ['coding', 'chat', 'new-chat']);

  const readPage = new Function('globalThis', `return function(e,r){${fixture.pageGuard}return {filter:r};}`)(
    { __focusedThreads: focusedThreads });
  const local = readPage('local', undefined);
  assert.equal(local.entries?.length === 0, mode === 'chatgpt');
  const query = readPage('chatgpt:account:user', { projectId: 'project', includeThreadIds: ['pinned'] });
  assert.equal(query.filter.projectId, 'project');
  assert.deepEqual(query.filter.includeThreadIds, ['pinned']);
  assert.equal(query.filter.conversationOrigin, mode === 'dot' ? undefined : mode === 'codex' ? 'tpp' : 'non-tpp');
  if (mode !== 'dot') {
    const wrongOrigin = mode === 'codex' ? 'non-tpp' : 'tpp';
    assert.deepEqual(readPage('chatgpt:account:user', { conversationOrigin: wrongOrigin }),
      { entries: [], nextCursor: null, hasSourceMore: false });
    assert.match(fixture.modules.B5Qz, /filter\(key=>focusedThreads\.allows\(n\(key\)\)\)/);
  }
  for (const mergeSource of fixture.search) {
    const merge = vm.runInNewContext('(' + mergeSource + ')', {
      globalThis: { __focusedThreadView: focusedThreads },
    });
    const results = merge([
      { kind: 'local', id: 'coding' },
      { kind: 'chatgpt', id: 'chat' },
      { kind: 'dot', id: 'dot' },
      { kind: 'local', id: 'coding', searchPreview: 'matched content' },
    ], result => result.id);
    assert.deepEqual(Array.from(results, r => r.id), mode === 'codex' ? ['coding']
      : mode === 'chatgpt' ? ['chat'] : ['coding', 'chat', 'dot']);
    if (mode !== 'chatgpt') assert.equal(results[0].searchPreview, 'matched content');
  }
}
