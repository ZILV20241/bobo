(function initQAContextMemory(root) {
  "use strict";

  const textApi =
    root.QAMessageText ||
    (typeof require === "function" ? require("./message-text.js") : null);
  const CUSTOMER_ROLES = new Set(["customer", "user", "player", "客户", "顾客", "玩家"]);
  const AGENT_ROLES = new Set(["agent", "staff", "service", "客服", "坐席"]);

  function normalizeRole(value) {
    const role = String(value || "").trim().toLowerCase();
    if (CUSTOMER_ROLES.has(role)) {
      return "customer";
    }
    if (AGENT_ROLES.has(role)) {
      return "agent";
    }
    return "";
  }

  function normalizeMessage(message) {
    const role = normalizeRole(message?.role);
    const text = textApi
      .sanitizeMessageText(String(message?.text || ""))
      .slice(0, 1200);
    if (
      role === "agent" &&
      textApi.isSystemGeneratedMessage?.(text)
    ) {
      return null;
    }
    const images = role === "customer" && Array.isArray(message.images)
      ? message.images.filter((item) => item && item.url).slice(0, 4)
      : [];
    if (!role || (!text && !images.length)) {
      return null;
    }
    return {
      role,
      text,
      ...(images.length ? { images } : {}),
    };
  }

  function normalizeMessages(messages) {
    const result = [];
    for (const raw of Array.isArray(messages) ? messages : []) {
      const message = normalizeMessage(raw);
      if (!message) {
        continue;
      }
      result.push(message);
    }
    return result;
  }

  function messageKey(message) {
    const imageKeys = (message.images || [])
      .map((image) => image.url_hash || image.url || "")
      .join(",");
    return `${message.role}\u0000${message.text}\u0000${imageKeys}`;
  }

  function findLongestCommonBlock(leftKeys, rightKeys) {
    let best = { left: 0, right: 0, length: 0 };
    if (!leftKeys.length || !rightKeys.length) {
      return best;
    }
    const previous = new Array(rightKeys.length + 1).fill(0);
    for (let leftIndex = 1; leftIndex <= leftKeys.length; leftIndex += 1) {
      for (let rightIndex = 1; rightIndex <= rightKeys.length; rightIndex += 1) {
        if (leftKeys[leftIndex - 1] !== rightKeys[rightIndex - 1]) {
          previous[rightIndex] = 0;
          continue;
        }
        const length = previous[rightIndex - 1] + 1;
        previous[rightIndex] = length;
        if (length > best.length) {
          best = {
            left: leftIndex - length,
            right: rightIndex - length,
            length,
          };
        }
      }
    }
    return best;
  }

  function isSessionScopedIdentity(identity) {
    return /^session:/i.test(String(identity || "").trim());
  }

  function hasContinuityOverlap(block, existing, snapshot) {
    if (!block.length) {
      return false;
    }
    if (block.length >= 2) {
      return true;
    }
    // A single repeated greeting such as “你好” is common across different
    // sessions of the same customer and must not reconnect an old transcript.
    const left = existing[block.left] || "";
    const right = snapshot[block.right] || "";
    const text = String(left?.text || "");
    if (text !== String(right?.text || "")) {
      return false;
    }
    const compact = text.replace(/\s+/g, "");
    return compact.length >= 12 && /[\dA-Za-z]/.test(compact);
  }

  function mergeTranscript(existing, snapshot, maxMessages) {
    if (!existing.length) {
      return snapshot.slice(-maxMessages);
    }
    if (!snapshot.length) {
      return existing.slice(-maxMessages);
    }
    const leftKeys = existing.map(messageKey);
    const rightKeys = snapshot.map(messageKey);
    const overlap = findLongestCommonBlock(leftKeys, rightKeys);
    if (!overlap.length) {
      return normalizeMessages([...existing, ...snapshot]).slice(-maxMessages);
    }

    const leftExisting = existing.slice(0, overlap.left);
    const leftSnapshot = snapshot.slice(0, overlap.right);
    const middle =
      rightKeys.slice(overlap.right, overlap.right + overlap.length).length ===
      overlap.length
        ? snapshot.slice(overlap.right, overlap.right + overlap.length)
        : existing.slice(overlap.left, overlap.left + overlap.length);
    const rightExisting = existing.slice(overlap.left + overlap.length);
    const rightSnapshot = snapshot.slice(overlap.right + overlap.length);

    // A full DOM snapshot may recover older turns that were previously
    // virtualized away; prefer the longer prefix/suffix on each side.
    const left =
      leftSnapshot.length > leftExisting.length ? leftSnapshot : leftExisting;
    const right =
      rightSnapshot.length > rightExisting.length
        ? rightSnapshot
        : rightExisting;
    return normalizeMessages([...left, ...middle, ...right]).slice(-maxMessages);
  }

  function detectAppendedMessages(previousMessages, currentMessages) {
    const previous = normalizeMessages(previousMessages);
    const current = normalizeMessages(currentMessages);
    if (!previous.length || current.length < previous.length) {
      return { overlap: 0, messages: [] };
    }
    const previousKeys = previous.map(messageKey);
    const currentKeys = current.map(messageKey);
    const maxOverlap = Math.min(previous.length, current.length - 1);
    let overlap = 0;
    for (let size = maxOverlap; size >= 1; size -= 1) {
      const previousTail = previousKeys.slice(-size);
      const currentHead = currentKeys.slice(0, size);
      if (previousTail.every((key, index) => key === currentHead[index])) {
        overlap = size;
        break;
      }
    }
    if (!overlap) {
      return { overlap: 0, messages: [] };
    }
    return {
      overlap,
      messages: current.slice(overlap),
    };
  }

  function detectAppendedAgentMessages(previousMessages, currentMessages) {
    const appended = detectAppendedMessages(previousMessages, currentMessages);
    return {
      overlap: appended.overlap,
      messages: appended.messages.filter((message) => message.role === "agent"),
    };
  }

  class ConversationMemory {
    constructor(options = {}) {
      this.maxMessages = Math.max(8, Number(options.maxMessages || 64));
      this.maxConversations = Math.max(2, Number(options.maxConversations || 12));
      this.maxSessionGapMs = Math.max(
        60 * 1000,
        Number(options.maxSessionGapMs || 8 * 60 * 60 * 1000),
      );
      this.entries = [];
      this.activeId = "";
      this.nextId = 1;
    }

    active() {
      return this.entries.find((item) => item.id === this.activeId) || null;
    }

    observe(rawSnapshot, options = {}) {
      const snapshot = normalizeMessages(rawSnapshot);
      const now = Number(options.now || Date.now());
      const identity = String(options.identity || "").trim().slice(0, 200);
      const activeBefore = this.active();
      const forceNew = Boolean(options.forceNew);

      if (!snapshot.length) {
        const current = forceNew ? null : this.active();
        return {
          id: current?.id || "",
          messages: current ? [...current.messages] : [],
          isNew: false,
        };
      }

      const snapshotKeys = snapshot.map(messageKey);
      let entry = null;
      if (!forceNew) {
        if (identity) {
          const sessionScopedIdentity = isSessionScopedIdentity(identity);
          const matchingEntries = this.entries
            .filter((item) => item.identity === identity)
            .sort((left, right) => right.lastSeenAt - left.lastSeenAt);
          let bestEntry = null;
          let bestOverlap = 0;
          for (const candidate of matchingEntries) {
            const block = findLongestCommonBlock(
              candidate.messages.map(messageKey),
              snapshotKeys,
            );
            const meaningfulOverlap = hasContinuityOverlap(
              block,
              candidate.messages,
              snapshot,
            );
            if (meaningfulOverlap && block.length > bestOverlap) {
              bestEntry = candidate;
              bestOverlap = block.length;
            } else if (
              sessionScopedIdentity &&
              !bestEntry &&
              now - candidate.lastSeenAt <= this.maxSessionGapMs
            ) {
              bestEntry = candidate;
            }
          }
          if (bestEntry) {
            // Only an explicit session id may continue without an overlap.
            // A customer id/title is stable across separate sessions, so it
            // must never pull 12/02 history into a new 12/16 conversation.
            entry = bestEntry;
          } else if (activeBefore && !activeBefore.identity) {
            // The page may reveal the conversation title after its first
            // message renders. Bind only when the same message is still
            // present; otherwise it is a different, unseen conversation.
            const activeBlock = findLongestCommonBlock(
              activeBefore.messages.map(messageKey),
              snapshotKeys,
            );
            if (
              hasContinuityOverlap(
                activeBlock,
                activeBefore.messages,
                snapshot,
              )
            ) {
              entry = activeBefore;
            }
          }
        } else {
          // Anonymous snapshots must never attach to a conversation that has
          // already been identified as a specific customer. Without an
          // identity, only an identical repeat of the active snapshot is safe;
          // a shared phrase such as "你好" is not enough evidence to merge.
          const active = this.active();
          const activeKeys = active && !active.identity
            ? active.messages.map(messageKey)
            : [];
          const matchesExactActive =
            active &&
            !active.identity &&
            activeKeys.length === snapshotKeys.length &&
            activeKeys.every((key, index) => key === snapshotKeys[index]);
          entry = matchesExactActive ? active : null;
        }
      }

      let isNew = false;
      if (!entry) {
        entry = {
          id: `conv-${this.nextId++}`,
          identity,
          messages: [],
          createdAt: now,
          lastSeenAt: now,
        };
        this.entries.push(entry);
        isNew = true;
      }

      if (identity && !entry.identity) {
        entry.identity = identity;
      }
      entry.messages = mergeTranscript(entry.messages, snapshot, this.maxMessages);
      entry.lastSeenAt = now;
      this.activeId = entry.id;
      this.entries = this.entries
        .sort((left, right) => right.lastSeenAt - left.lastSeenAt)
        .slice(0, this.maxConversations);
      if (!this.entries.some((item) => item.id === this.activeId)) {
        this.activeId = "";
      }
      return {
        id: entry.id,
        messages: [...entry.messages],
        isNew,
      };
    }

    resetActive() {
      const active = this.active();
      if (active) {
        active.messages = [];
        active.lastSeenAt = 0;
      }
      this.activeId = "";
    }
  }

  const api = {
    ConversationMemory,
    normalizeRole,
    normalizeMessage,
    normalizeMessages,
    messageKey,
    isSessionScopedIdentity,
    hasContinuityOverlap,
    findLongestCommonBlock,
    mergeTranscript,
    detectAppendedMessages,
    detectAppendedAgentMessages,
  };
  root.QAContextMemory = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(globalThis);
