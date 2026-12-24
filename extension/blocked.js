const API = "http://127.0.0.1:8765";
const q = new URLSearchParams(location.search);
const host = (q.get("host") || "").toLowerCase();
const dest = q.get("dest") || "";
const reason = q.get("reason") || "site";
const list = "allowlist";
document.getElementById("host").textContent = host;
const msg = document.getElementById("msg");

if (reason === "video") {
  document.getElementById("title").textContent = "Video is blocked on this site";
  document.getElementById("desc").innerHTML = '<code id="host"></code> isn\'t on the trusted video list yet, so video can\'t play here. The rest of the page is unaffected.';
  document.getElementById("host").textContent = host;
  document.getElementById("summary").textContent = "Allow video on this site";
  document.getElementById("subdesc").textContent = "Only the person who manages the filter should do this. Enter the PIN to trust video on this site going forward.";
  document.querySelector("#allow").textContent = "Allow video";
}

document.getElementById("back").onclick = () => {
  if (history.length > 1) history.back(); else window.close();
};

async function allow() {
  msg.textContent = "";
  try {
    const r = await fetch(API + "/admin/list", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-PIN": document.getElementById("pin").value },
      body: JSON.stringify({ list, action: "add", domain: host }),
    });
    if (r.status === 401) { msg.textContent = "That PIN isn't right."; return; }
    if (r.status === 429) { msg.textContent = "Too many attempts. Wait a few minutes."; return; }
    if (r.status === 428) { msg.textContent = "No PIN is set yet. Open the dashboard at 127.0.0.1:8765 to choose one."; return; }
    if (!r.ok) { msg.textContent = "Something went wrong. Try again."; return; }
    await chrome.runtime.sendMessage({ type: "refresh" });
    location.href = /^https?:\/\//i.test(dest) ? dest : "https://" + host;
  } catch (e) {
    msg.textContent = "The filter service isn't running, so the site can't be allowed right now.";
  }
}
document.getElementById("allow").onclick = allow;
document.getElementById("pin").addEventListener("keydown", (e) => { if (e.key === "Enter") allow(); });
