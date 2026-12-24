// Local Content Filter — content script.
// Images and videos stay blurred until the local service has checked them.
(() => {
  if (window.__lcfLoaded) return;
  window.__lcfLoaded = true;

  const MIN_SIDE = 48;       // ignore icons and spacers
  const MIN_AREA = 6000;
  const MAX_DIM = 512;       // downscale before checking
  const STYLE_ID = "lcf-style";
  const CSS = `
    img:not([data-lcf="ok"]), video:not([data-lcf="ok"]) { filter: blur(28px) !important; }
    img[data-lcf="blocked"], video[data-lcf="blocked"] { filter: blur(48px) brightness(.35) !important; }
    [data-lcf-bg="blocked"] { background-image: none !important; background-color: #1d1f1c !important; }
  `;

  let active = true, failClosed = true, scanVideo = true, started = false;

  // Video classification is intentionally more conservative than image classification.
  // A single false-positive frame should not permanently blur an entire video/Reel.
  const VIDEO_SCAN_INTERVAL_MS = 1000;
  const VIDEO_HISTORY_SIZE = 5;
  const VIDEO_BLOCK_HITS = 3;
  const VIDEO_SEEK_RESET_SECONDS = 4;
  const videoHistory = new WeakMap();
  let observer = null, retryTimer = null, videoTimer = null;
  const pageCache = new Map();
  const videos = new Set();

  // ---------- plumbing ----------
  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const st = document.createElement("style");
    st.id = STYLE_ID;
    st.textContent = CSS;
    (document.head || document.documentElement || document).appendChild(st);
  }
  function removeStyle() {
    const st = document.getElementById(STYLE_ID);
    if (st) st.remove();
  }
  function dispose() {
    active = false;
    removeStyle();
    if (observer) observer.disconnect();
    if (videoTimer) clearInterval(videoTimer);
    banner(false);
  }
  async function send(msg) {
    try { return await chrome.runtime.sendMessage(msg); }
    catch (e) {
      if (/context invalidated/i.test(String(e))) dispose();
      return { status: "error" };
    }
  }
  const setState = (el, s) => el.setAttribute("data-lcf", s);

  function banner(on) {
    if (window !== window.top) return;
    let b = document.getElementById("lcf-banner");
    if (!on) { if (b) b.remove(); return; }
    if (b) return;
    b = document.createElement("div");
    b.id = "lcf-banner";
    b.textContent = "Content filter isn't running, so images are hidden.";
    b.style.cssText = "position:fixed;left:0;right:0;top:0;z-index:2147483647;padding:8px 12px;background:#a3322f;color:#fff;font:600 14px system-ui,sans-serif;text-align:center";
    (document.documentElement || document.body).appendChild(b);
  }

  function toDataUrl(el, max) {
    const w = el.naturalWidth || el.videoWidth, h = el.naturalHeight || el.videoHeight;
    const k = Math.min(1, max / Math.max(w, h));
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round(w * k));
    c.height = Math.max(1, Math.round(h * k));
    c.getContext("2d").drawImage(el, 0, 0, c.width, c.height);
    return c.toDataURL("image/jpeg", 0.8); // throws if the image is cross-origin
  }

  function apply(el, res) {
    if (res.status === "ok") banner(false);
    if (res.status === "ok" && res.blocked) {
      setState(el, "blocked");
      if (el.tagName === "VIDEO") el.pause();
    } else if (res.status === "server_down" && failClosed) {
      setState(el, "offline");
      banner(true);
      scheduleRetry();
      if (el.tagName === "VIDEO") el.pause();
    } else {
      setState(el, "ok");
    }
  }

  // Video needs temporal context. Requiring several explicit detections over nearby
  // samples dramatically reduces false positives from a single swimsuit, pose,
  // thumbnail, or other borderline frame. A video is never permanently stuck blocked —
  // later safe samples can clear it, same as it can newly trip into blocked.
  function applyVideoResult(v, res) {
    if (res.status === "server_down" && failClosed) {
      setState(v, "offline");
      banner(true);
      scheduleRetry();
      v.pause();
      return;
    }
    if (res.status !== "ok") return;
    banner(false);

    const currentTime = Number.isFinite(v.currentTime) ? v.currentTime : 0;
    const src = v.currentSrc || v.src || "";
    let state = videoHistory.get(v);
    if (!state || state.src !== src || Math.abs(currentTime - state.lastTime) > VIDEO_SEEK_RESET_SECONDS) {
      state = { src, lastTime: currentTime, samples: [] };
    }

    state.samples.push(!!res.blocked);
    if (state.samples.length > VIDEO_HISTORY_SIZE) state.samples.shift();
    state.lastTime = currentTime;
    videoHistory.set(v, state);

    const hits = state.samples.filter(Boolean).length;
    if (hits >= VIDEO_BLOCK_HITS) {
      setState(v, "blocked");
      // Pause once, the moment consensus is first reached — a real, meaningful stop,
      // not just a visual blur. Don't re-pause on every later check while still above
      // threshold, or a user who manually resumes gets fought on every single sample
      // until the window fully clears, instead of being able to recover in one resume.
      if (!state.pausedOnce) { v.pause(); state.pausedOnce = true; }
    } else {
      state.pausedOnce = false;
      setState(v, "ok");
    }
  }

  function scheduleRetry() {
    if (retryTimer) return;
    retryTimer = setTimeout(() => {
      retryTimer = null;
      document.querySelectorAll('[data-lcf="offline"]').forEach((el) => {
        el.removeAttribute("data-lcf");
        if (el.tagName === "IMG") inspectImg(el);
        else { videoHistory.delete(el); setState(el, "pending"); }
      });
    }, 8000);
  }

  // ---------- images ----------
  function classifySrc(img, src) {
    if (pageCache.has(src)) return pageCache.get(src);
    const p = (async () => {
      const hit = await send({ type: "lookup", url: src });
      if (hit) return hit;
      let dataUrl = null;
      try { dataUrl = toDataUrl(img, MAX_DIM); } catch (e) { /* cross-origin: background fetches it instead */ }
      return send(dataUrl ? { type: "classify", url: src, dataUrl } : { type: "classify", url: src });
    })();
    pageCache.set(src, p);
    p.then((r) => { if (r.status !== "ok") pageCache.delete(src); });
    return p;
  }

  async function inspectImg(img) {
    if (!active) return;
    const cur = img.getAttribute("data-lcf");
    if (cur === "ok" || cur === "blocked" || cur === "busy") return;
    const src = img.currentSrc || img.src;
    if (!src || !img.complete) return;
    if (!img.naturalWidth) { setState(img, "ok"); return; } // broken image
    const w = img.naturalWidth, h = img.naturalHeight;
    if (Math.min(w, h) < MIN_SIDE || w * h < MIN_AREA || /^data:image\/svg|\.svg(\?|#|$)/i.test(src)) {
      setState(img, "ok");
      return;
    }
    setState(img, "busy");
    const res = await classifySrc(img, src);
    if ((img.currentSrc || img.src) !== src) { // source swapped while we were checking
      img.removeAttribute("data-lcf");
      inspectImg(img);
      return;
    }
    apply(img, res);
  }

  // ---------- video ----------
  function watchVideo(v) {
    if (v.__lcf) return;
    v.__lcf = true;
    if (!scanVideo) { setState(v, "ok"); return; }
    setState(v, "pending");
    videoHistory.delete(v);
    videos.add(v);
    if (!videoTimer) videoTimer = setInterval(checkVideos, VIDEO_SCAN_INTERVAL_MS);
  }
  let checking = false;
  async function checkVideos() {
    if (checking) return;
    checking = true;
    try { await checkVideosOnce(); } finally { checking = false; }
  }
  async function checkVideosOnce() {
    for (const v of Array.from(videos)) {
      if (!v.isConnected) { videos.delete(v); continue; }
      const st = v.getAttribute("data-lcf");
      if (st === "offline" || v.paused || v.ended || v.readyState < 2 || v.videoWidth < 160) continue;
      let dataUrl;
      try { dataUrl = toDataUrl(v, 320); }
      catch (e) { setState(v, "ok"); videos.delete(v); continue; } // frames not readable (cross-origin/DRM)
      applyVideoResult(v, await send({ type: "classify", dataUrl }));
    }
  }

  // ---------- CSS background images ----------
  const bgQueue = [];
  let bgScheduled = false;
  const idle = (fn) => (window.requestIdleCallback ? window.requestIdleCallback(fn) : setTimeout(fn, 100));

  function enqueueBg(el) {
    if (!el || el.__lcfQ || el.nodeType !== 1) return;
    el.__lcfQ = true;
    bgQueue.push(el);
    if (!bgScheduled) { bgScheduled = true; idle(pumpBg); }
  }
  function pumpBg() {
    bgScheduled = false;
    const t0 = performance.now();
    while (bgQueue.length && performance.now() - t0 < 8) {
      const el = bgQueue.shift();
      el.__lcfQ = false;
      try { scanBg(el); } catch (e) { /* ignore */ }
    }
    if (bgQueue.length) { bgScheduled = true; idle(pumpBg); }
  }
  function scanBg(el) {
    if (!active || !(el instanceof HTMLElement)) return;
    if (/^(IMG|VIDEO|SCRIPT|STYLE|HTML|HEAD)$/.test(el.tagName)) return;
    const bg = getComputedStyle(el).backgroundImage;
    if (!bg || bg === "none") return;
    const m = /url\((["']?)(.+?)\1\)/.exec(bg);
    if (!m) return;
    const url = m[2];
    if (el.__lcfBgUrl === url || /^data:image\/svg|\.svg(\?|#|$)/i.test(url)) return;
    el.__lcfBgUrl = url;
    const r = el.getBoundingClientRect();
    if (r.width < 100 || r.height < 100) return;
    (async () => {
      const hit = await send({ type: "lookup", url });
      const res = hit || (await send({ type: "classify", url }));
      if (res.status === "ok" && res.blocked) el.setAttribute("data-lcf-bg", "blocked");
    })();
  }

  // ---------- scanning ----------
  function scanTree(root) {
    if (!root || root.nodeType !== 1) return;
    if (root.tagName === "IMG") inspectImg(root);
    else if (root.tagName === "VIDEO") watchVideo(root);
    else enqueueBg(root);
    if (!root.querySelectorAll) return;
    root.querySelectorAll("img,video").forEach((x) => (x.tagName === "IMG" ? inspectImg(x) : watchVideo(x)));
    const all = root.querySelectorAll("*");
    for (let i = 0; i < Math.min(all.length, 400); i++) enqueueBg(all[i]);
  }

  function onMutations(list) {
    if (!active) return;
    injectStyle();
    for (const m of list) {
      if (m.type === "attributes") {
        const t = m.target;
        if (t.tagName === "IMG" && (m.attributeName === "src" || m.attributeName === "srcset")) {
          t.removeAttribute("data-lcf");
          inspectImg(t);
        } else if (m.attributeName === "style") enqueueBg(t);
      } else {
        m.addedNodes.forEach((n) => scanTree(n));
      }
    }
  }

  function start() {
    if (started) return;
    started = true;
    observer = new MutationObserver(onMutations);
    observer.observe(document, { childList: true, subtree: true, attributes: true, attributeFilter: ["src", "srcset", "style"] });
    const initial = () => scanTree(document.documentElement);
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initial, { once: true });
    else initial();
  }

  document.addEventListener("load", (e) => { if (e.target && e.target.tagName === "IMG") inspectImg(e.target); }, true);
  document.addEventListener("error", (e) => { if (e.target && e.target.tagName === "IMG") setState(e.target, "ok"); }, true);
  document.addEventListener("emptied", (e) => {
    if (e.target && e.target.tagName === "VIDEO" && scanVideo) {
      videoHistory.delete(e.target);
      setState(e.target, "pending");
    }
  }, true);

  async function init() {
    const st = await send({ type: "getState" });
    if (st.status === "error") return; // keep the default protective behaviour
    failClosed = st.failClosed;
    scanVideo = st.scanVideo;
    if (st.active) {
      active = true;
      injectStyle();
      start();
      if (!scanVideo) videos.forEach((v) => setState(v, "ok"));
    } else {
      active = false;
      removeStyle();
    }
  }

  // Blur first, ask questions after.
  injectStyle();
  start();
  init();

  try {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === "local" && changes.policy) {
        init().then(() => { if (active) scanTree(document.documentElement); });
      }
    });
  } catch (e) { /* storage not available in this frame */ }
})();
