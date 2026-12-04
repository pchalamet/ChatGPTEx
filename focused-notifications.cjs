// Shared by the renderer and Electron's native notification boundary.
module.exports = function createFocusedNotificationPolicy(mode) {
  function target(notification, context = {}) {
    if (notification.primaryDotMessage) return 'dot';
    if (notification.fromDot || notification.kind === 'agent-message') {
      // Renderer context distinguishes the user's companion from other Dots.
      // At the native boundary, fromDot has already passed that check.
      return context.primaryDot === false ? null : notification.fromDot ? 'dot' : null;
    }
    const hostId = notification.hostId ?? context.hostId;
    if (context.sourceKind === 'chatgpt' || hostId?.startsWith('chatgpt:')) return 'chatgpt';
    if (hostId || context.sourceKind) return 'codex';
    if (notification.navigationPath?.startsWith('/c/')) return 'chatgpt';
    if (notification.id?.startsWith('worktree-init-failed-')) return 'codex';
    return null;
  }
  return {
    allows: (notification, context) => target(notification, context) === mode,
    dotCount(room) {
      if (!room?.hasUnread) return 0;
      return Number.isFinite(room.unreadMessageCount) ? Math.max(1, room.unreadMessageCount) : 1;
    },
    chatgptCount(entries, hostId, getStatus) {
      if (!hostId) return 0;
      const unread = new Set();
      for (const entry of entries) {
        if (entry.sourceKind !== 'chatgpt' || entry.hostId !== hostId || entry.conversationOrigin === 'tpp') continue;
        if (getStatus(entry) === 4) unread.add(entry.threadId);
      }
      return unread.size;
    },
  };
};
