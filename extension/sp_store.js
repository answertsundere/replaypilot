// @ts-check
/**
 * Centralized reactive Sidepanel state store (v0.54.0).
 * Keeps core runtime identifiers and UI state in one predictable object so
 * DOM widgets, SSE handlers, and E2E probes always read the same truth.
 */
(function (root) {
  "use strict";

  /**
   * @typedef {Object} SidepanelState
   * @property {string} convId
   * @property {string} activeRunId
   * @property {boolean} busy
   * @property {string} mode
   * @property {string} lastNonResearchMode
   * @property {string} safetyMode
   * @property {boolean} followAi
   * @property {number} aiTabId
   * @property {number} lastEventSeq
   * @property {any} liveBrainData
   * @property {any} planDockData
   * @property {string} turnStatusState
   * @property {boolean} turnStoppedManual
   */

  /**
   * @param {Partial<SidepanelState>} [initial]
   */
  function createSidepanelStore(initial) {
    /** @type {SidepanelState} */
    let state = Object.assign({
      convId: "",
      activeRunId: "",
      busy: false,
      mode: "chat",
      lastNonResearchMode: "chat",
      safetyMode: "auto",
      followAi: true,
      aiTabId: 0,
      lastEventSeq: 0,
      liveBrainData: null,
      planDockData: null,
      turnStatusState: "",
      turnStoppedManual: false,
    }, initial || {});

    /** @type {Set<(next: SidepanelState, prev: SidepanelState, keys: string[]) => void>} */
    const listeners = new Set();

    return {
      /** @returns {SidepanelState} */
      get() {
        return Object.assign({}, state);
      },
      /**
       * @param {Partial<SidepanelState>} patch
       * @returns {SidepanelState}
       */
      set(patch) {
        if (!patch || typeof patch !== "object") return state;
        /** @type {string[]} */
        const changed = [];
        const prev = state;
        const next = Object.assign({}, state);
        const keys = /** @type {(keyof SidepanelState)[]} */ (Object.keys(patch));
        for (const k of keys) {
          if (prev[k] !== patch[k]) {
            /** @type {any} */ (next)[k] = patch[k];
            changed.push(k);
          }
        }
        if (!changed.length) return state;
        state = next;
        for (const fn of listeners) {
          try { fn(Object.assign({}, state), prev, changed); } catch (_) {}
        }
        return state;
      },
      /**
       * @param {(next: SidepanelState, prev: SidepanelState, keys: string[]) => void} fn
       * @returns {() => void}
       */
      subscribe(fn) {
        if (typeof fn !== "function") return () => {};
        listeners.add(fn);
        return () => { listeners.delete(fn); };
      },
      /**
       * @param {string} newConvId
       * @returns {SidepanelState}
       */
      resetForNewChat(newConvId) {
        return this.set({
          convId: String(newConvId || ""),
          activeRunId: "",
          lastEventSeq: 0,
          liveBrainData: null,
          planDockData: null,
          turnStatusState: "",
          turnStoppedManual: false,
          aiTabId: 0,
        });
      },
    };
  }

  const store = createSidepanelStore();
  if (typeof root === "object" && root) {
    root.createSidepanelStore = createSidepanelStore;
    root.__SPStore = store;
    root.__SP_DEBUG = { getState: () => store.get() };
  }
  if (typeof module === "object" && module && module.exports) {
    module.exports = { createSidepanelStore };
  }
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this));
