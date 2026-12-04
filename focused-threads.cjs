// Match the official conversation-origin classification: legacy "tpp" chats
// belong to Codex even though they are stored by the ChatGPT history service.
module.exports = function createFocusedThreadPolicy(mode) {
  return {
    allows(entry) {
      if (mode === 'dot') return true;
      if (!entry) return false;
      const owner = entry.sourceKind === 'chatgpt'
        ? entry.conversationOrigin === 'tpp' ? 'codex' : 'chatgpt'
        : 'codex';
      return owner === mode;
    },
    allowsHost(hostId) {
      return mode !== 'chatgpt' || hostId.startsWith('chatgpt:');
    },
    allowsSearchResult(result) {
      if (mode === 'dot') return true;
      if (result.kind === 'dot') return false;
      if (result.kind === 'local') return mode === 'codex' && !result.isAeonThread;
      if (result.kind === 'chatgpt') return this.allows({
        sourceKind: 'chatgpt', conversationOrigin: result.conversationOrigin,
      });
      return true;
    },
    pageFilter(hostId, filter) {
      if (mode === 'dot' || !hostId.startsWith('chatgpt:')) return filter;
      return {
        includeAll: true, cwdValues: [], cwdPrefixes: [], includeThreadIds: [], excludeThreadIds: [],
        ...filter, conversationOrigin: mode === 'codex' ? 'tpp' : 'non-tpp',
      };
    },
    conflicts(hostId, filter) {
      if (mode === 'dot' || !hostId.startsWith('chatgpt:') || filter?.conversationOrigin == null) return false;
      return filter.conversationOrigin !== (mode === 'codex' ? 'tpp' : 'non-tpp');
    },
  };
};
