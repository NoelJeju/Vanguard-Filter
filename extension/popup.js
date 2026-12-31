const API = "http://127.0.0.1:8765";
const DOWNLOAD = chrome.runtime.getURL("setup.html#install");
const $ = (id) => document.getElementById(id);
let checking = false;
async function json(path, base = API) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 4000);
  try {
    const r = await fetch(base + path, {signal: ctl.signal, cache: "no-store"});
    if (!r.ok) throw new Error("Service unavailable");
    return await r.json();
  } finally { clearTimeout(timer); }
}
async function show() {
  if (checking) return;
  checking = true;
  $("retry").disabled = true;
  $("open").disabled = true;
  $("title").textContent = "Checking connection…";
  $("protection").hidden = true;
  $("last-close").hidden = true;
  try {
    const [health, stats] = await Promise.all([json("/health"), json("/stats")]);
    if (health.ok !== true || typeof stats.enabled !== "boolean") throw new Error("Invalid response");
    $("open").disabled = false;
    const parts = String(health.version || "0").split(".").map(Number);
    const current = parts.length >= 3 && parts.every(Number.isInteger) && (parts[0] > 0 || parts[1] > 3);
    $("download").hidden = current;
    $("setup").hidden = !current;
    $("dot").className = current && stats.enabled ? "dot" : "dot warn";
    $("title").textContent = !current ? "Companion update needed" : stats.enabled ? "Filtering is on" : "Filtering is paused";
    $("detail").textContent = !current
      ? "Download the updated Windows companion. Store updates only update the extension. Keep your existing PIN."
      : stats.enabled
        ? `Connected to Windows companion ${health.version}. Today: ${stats.blocked_images || 0} images and ${stats.blocked_sites || 0} sites blocked.`
        : "Content filtering is paused. Private-window controls are separate; use settings to resume filtering.";
    if (current && stats.enabled) {
      const worker = await json("/health", "http://127.0.0.1:8766").catch(() => null);
      if (!worker || worker.ok !== true) {
        $("dot").className = "dot warn";
        $("title").textContent = "Image filtering unavailable";
        $("detail").textContent = "The enforcement service is connected. Check the VanguardFiltering task.";
      }
    }
    if (/OPR\//.test(navigator.userAgent) && (parts[0] > 0 || parts[1] > 3 || parts[2] >= 7)) {
      let guard = null;
      try { guard = await json('/browser-protection'); } catch (e) { }
      $("protection").hidden = false;
      const healthy = guard && guard.state === 'protected' && guard.mode === 'enforcing';
      $("protection").textContent = healthy
        ? 'Opera guard: enrolled settings verified. ' + (guard.profile_warning || 'Private windows are closed by the enabled extension.')
        : 'Opera guard: ' + (guard && guard.mode === 'audit' ? 'read-only test mode. ' : 'needs attention. ') + (guard && guard.reason || 'Status unavailable; open Setup instructions & help.');
      if (!healthy || guard.profile_warning) $("dot").className = 'dot warn';
      if (guard && guard.last_close_reason) {
        $("last-close").hidden = false;
        $("last-close").textContent = 'Last guard closure: ' + guard.last_close_reason;
      }
    }
  } catch (e) {
    $("dot").className = "dot bad";
    $("title").textContent = "Windows companion not connected";
    $("detail").textContent = "This extension needs a separate Windows app. If you have not installed it, choose Companion setup below. If already installed, follow the troubleshooting steps. Images may remain hidden while disconnected.";
    $("download").hidden = false;
    $("setup").hidden = true;
  } finally {
    checking = false;
    $("retry").disabled = false;
  }
}
function openTab(url) { chrome.tabs.create({url}); window.close(); }
$("open").onclick = () => openTab(API + "/");
$("download").onclick = () => openTab(DOWNLOAD);
$("setup").onclick = () => openTab(chrome.runtime.getURL("setup.html"));
$("retry").onclick = show;
show();
