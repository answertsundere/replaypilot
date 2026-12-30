// @ts-check
/**
 * Browser storage helpers for Sidepanel Workbench (v0.54.0):
 * session ID generator, readonly domain parser, and IndexedDB wrappers.
 */
(function (root) {
  "use strict";

  /** @returns {string} */
  function newConv() {
    return "c-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 8);
  }

  /** @param {any} raw @returns {string[]} */
  function parseReadonlyDomains(raw) {
    if (Array.isArray(raw)) return raw.map((x) => String(x || "").trim()).filter(Boolean);
    return String(raw || "").split(/[\s,;，；]+/).map((s) => s.trim()).filter(Boolean);
  }

  /** @returns {Promise<IDBDatabase>} */
  function sessDb() {
    return new Promise((res, rej) => {
      const q = indexedDB.open("yh-ops-sessions", 1);
      q.onupgradeneeded = () => {
        const db = q.result;
        if (!db.objectStoreNames.contains("sessions")) db.createObjectStore("sessions", { keyPath: "id" });
      };
      q.onsuccess = () => res(q.result);
      q.onerror = () => rej(q.error);
    });
  }

  /** @returns {Promise<IDBDatabase>} */
  function bbDb() {
    return new Promise((res, rej) => {
      const q = indexedDB.open("yh-ops-blackbox", 1);
      q.onupgradeneeded = () => {
        const db = q.result;
        if (!db.objectStoreNames.contains("traces")) db.createObjectStore("traces", { keyPath: "id", autoIncrement: true });
      };
      q.onsuccess = () => res(q.result);
      q.onerror = () => rej(q.error);
    });
  }

  const api = { newConv, parseReadonlyDomains, sessDb, bbDb };
  if (typeof root === "object" && root) root.__SPStorage = api;
  if (typeof module === "object" && module && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : (typeof globalThis !== "undefined" ? globalThis : this));
