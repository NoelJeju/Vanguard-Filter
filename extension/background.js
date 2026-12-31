// Vanguard Filter background worker.
// Talks to the filter service on this computer (127.0.0.1). Nothing is sent to the internet.
const API = "http://127.0.0.1:8765";
const EXT_VERSION = chrome.runtime.getManifest().version;

let policy = {
  enabled: true, fail_mode: "closed", allowlist: [], scan_video: true,
  safesearch: true, block_adult_sites: true, pin_set: true, rules_version: "",
};
let blockDomains = new Set();
let blocklistVersion = null;
let mediaOnline = null;
let serverOnline = null; // null until we've heard from the service once
const cache = new Map();
let refreshing = null;
let lastBeat = 0;
let guardProfile = null;

const ready = init();

async function init() {
  try {
    const s = await chrome.storage.local.get(["policy", "blocklist"]);
    if (s.policy) policy = { ...policy, ...s.policy };
    if (s.blocklist) {
      blockDomains = new Set(s.blocklist.domains);
      blocklistVersion = s.blocklist.version;
    }
  } catch (e) { /* first run */ }
  chrome.alarms.get("tick").then((a) => { if (!a) chrome.alarms.create("tick", { periodInMinutes: 0.5 }); });
  const identity = await chrome.storage.local.get(["guardProfile"]);
  guardProfile = identity.guardProfile || crypto.randomUUID();
  await chrome.storage.local.set({guardProfile});
  heartbeat();
  await refresh();
}

// ---------- helpers ----------
function hostOf(url) { try { return new URL(url).hostname; } catch (e) { return ""; } }

function matchHost(host, set) {
  const parts = (host || "").toLowerCase().replace(/\.$/, "").split(".");
  for (let i = 0; i < parts.length - 1; i++) {
    const cand = parts.slice(i).join(".");
    if (set.has(cand)) return cand;
  }
  return null;
}
const allowSet = () => new Set(policy.allowlist || []);

function browserFamily() {
  const ua = navigator.userAgent;
  if (/Firefox\//.test(ua)) return "firefox";
  if (/Edg\//.test(ua)) return "edge";
  if (/OPR\//.test(ua)) return "opera";
  return "chromium";
}

function dataUrlToBytes(u) {
  const comma = u.indexOf(",");
  const bin = atob(u.slice(comma + 1));
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

async function getJson(path, timeoutMs = 4000) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(API + path, { signal: ctl.signal });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return await r.json();
  } finally { clearTimeout(t); }
}

// ---------- policy sync ----------
function refresh() {
  if (refreshing) return refreshing;
  refreshing = (async () => {
    try {
      const p = await getJson("/policy");
      serverOnline = true;
      if (p.rules_version !== policy.rules_version) cache.clear();
      policy = { ...policy, ...p };
      await chrome.storage.local.set({ policy });
      if (p.blocklist_version !== blocklistVersion) {
        const b = await getJson("/blocklist", 30000);
        blockDomains = new Set(b.domains);
        blocklistVersion = b.version;
        await chrome.storage.local.set({ blocklist: { version: b.version, domains: b.domains } });
      }
      await applySafeSearch();
    } catch (e) {
      serverOnline = false;
    } finally { refreshing = null; }
  })();
  return refreshing;
}

async function applySafeSearch() {
  const on = policy.enabled && policy.safesearch;
  try {
    await chrome.declarativeNetRequest.updateEnabledRulesets(
      on ? { enableRulesetIds: ["safesearch"] } : { disableRulesetIds: ["safesearch"] }
    );
  } catch (e) { /* ruleset missing in this browser */ }
}

async function privateAccessAllowed() {
  try { return (await chrome.extension.isAllowedIncognitoAccess()) === true; }
  catch (e) { return false; }
}

async function heartbeat() {
  if (!guardProfile) return; // onInstalled can fire before persisted identity is loaded
  if (Date.now() - lastBeat < 10000) return;
  lastBeat = Date.now();
  try {
    const r = await fetch(API + "/heartbeat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ browser: browserFamily(), ext_version: EXT_VERSION, guard_profile: guardProfile, private_allowed: await privateAccessAllowed() }),
    });
    serverOnline = r.ok;
  } catch (e) { serverOnline = false; }
}

chrome.alarms.onAlarm.addListener(async (a) => {
  if (a.name !== "tick") return;
  await closeExistingPrivateWindows();
  await ready;
  await Promise.all([heartbeat(), refresh()]);
});
chrome.runtime.onInstalled.addListener(async (details = {}) => {
  chrome.alarms.create("tick", { periodInMinutes: 0.5 });
  heartbeat();
  if (details.reason === "install" || details.reason === "update") {
    const saved = await chrome.storage.local.get(["setupGuideVersion"]);
    if (saved.setupGuideVersion !== 1) {
      await chrome.tabs.create({url: chrome.runtime.getURL("setup.html")});
      await chrome.storage.local.set({setupGuideVersion: 1});
    }
  }
});

// ---------- adult-site blocking ----------
chrome.webNavigation.onBeforeNavigate.addListener(async (d) => {
  if (d.frameId !== 0) return;
  await ready;
  if (!policy.enabled) return;
  let u;
  try { u = new URL(d.url); } catch (e) { return; }
  if (u.protocol !== "http:" && u.protocol !== "https:") return;
  if (u.hostname === "127.0.0.1" || u.hostname === "localhost") return;
  if (matchHost(u.hostname, allowSet())) return;
  if (matchHost(u.hostname, blockDomains)) {
    fetch(API + "/report", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: "blocked_site", host: u.hostname }),
    }).catch(() => {});
    chrome.tabs.update(d.tabId, {
      url: chrome.runtime.getURL("blocked.html") + "?host=" + encodeURIComponent(u.hostname) + "&dest=" + encodeURIComponent(d.url),
    });
  }
});

// ---------- image classification ----------
let inflight = 0;
const waiters = [];
async function withSlot(fn) {
  if (inflight >= 4) await new Promise((r) => waiters.push(r));
  inflight++;
  try { return await fn(); } finally { inflight--; const w = waiters.shift(); if (w) w(); }
}

async function fetchImage(url) {
  if (!/^https?:/i.test(url)) throw new Error("scheme");
  const r = await fetch(url, { credentials: "omit", cache: "force-cache" });
  if (!r.ok) throw new Error("http");
  if (!(r.headers.get("content-type") || "").startsWith("image/")) throw new Error("type");
  const buf = await r.arrayBuffer();
  if (buf.byteLength > 8 * 1024 * 1024) throw new Error("size");
  return new Uint8Array(buf);
}

async function postClassify(bytes, host) {
  try {
    const r = await fetch("http://127.0.0.1:8766/classify", {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream", "X-Page-Host": host || "" },
      body: bytes,
    });
    if (r.status >= 400 && r.status < 500) return { status: "unscannable" };
    if (!r.ok) throw new Error("HTTP " + r.status);
    const j = await r.json();
    mediaOnline = true;
    return { status: "ok", blocked: !!j.blocked, label: j.label, confidence: j.confidence };
  } catch (e) {
    mediaOnline = false;
    return { status: "server_down" };
  }
}

function remember(key, res) {
  cache.set(key, res);
  if (cache.size > 3000) cache.delete(cache.keys().next().value);
}

async function classify(msg, sender) {
  if (!policy.enabled) return { status: "skip" };
  const host = hostOf(sender.tab && sender.tab.url) || hostOf(sender.url);
  if (host && matchHost(host, allowSet())) return { status: "skip" };
  const key = msg.url && /^https?:/i.test(msg.url) ? msg.url : null;
  if (key && cache.has(key)) return cache.get(key);
  let bytes;
  try { bytes = msg.dataUrl ? dataUrlToBytes(msg.dataUrl) : await fetchImage(msg.url); }
  catch (e) { return { status: "unscannable" }; }
  const res = await withSlot(() => postClassify(bytes, host));
  if (res.status === "ok" && key) remember(key, res);
  return res;
}


function getState(sender) {
  const host = hostOf(sender.tab && sender.tab.url) || hostOf(sender.url);
  const local = host === "127.0.0.1" || host === "localhost";
  const allowlisted = local || (!!host && !!matchHost(host, allowSet()));
  return {
    active: !!policy.enabled && !allowlisted,
    failClosed: policy.fail_mode === "closed",
    scanVideo: !!policy.scan_video,
    serverOnline: mediaOnline,
  };
}

async function handle(msg, sender) {
  await ready;
  switch (msg && msg.type) {
    case "getState": return getState(sender);
    case "lookup": return cache.get(msg.url) || null;
    case "classify": return classify(msg, sender);
    case "refresh": await refresh(); return { ok: true };
    case "status": return { serverOnline, mediaOnline, enabled: policy.enabled, failMode: policy.fail_mode, pinSet: policy.pin_set };
    default: return { status: "error" };
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  handle(msg, sender).then(sendResponse).catch(() => sendResponse({ status: "error" }));
  return true;
});

// Private windows are visible to an extension only after the user grants
// private/incognito access in the browser's extension settings. Includes Opera.
async function closePrivateWindow(win) {
  if (win.incognito) {
    try { await chrome.windows.remove(win.id); } catch (e) { /* already closed */ }
  }
}
async function closeExistingPrivateWindows() {
  try {
    const windows = await chrome.windows.getAll({ populate: false });
    await Promise.all(windows.filter((w) => w.incognito).map(closePrivateWindow));
  } catch (e) { /* permission or API unavailable */ }
}
try {
  chrome.windows.onCreated.addListener(closePrivateWindow);
  chrome.runtime.onStartup.addListener(closeExistingPrivateWindows);
  // Also catches private windows that existed before the worker was restarted.
  closeExistingPrivateWindows().catch(() => {});
} catch (e) { /* windows API unavailable */ }

globalThis.__lcf = { matchHost, dataUrlToBytes, hostOf, browserFamily };
