/* Agentic App Template — Frontend with AAP v2.0 Agent Bar */

const $one = (sel) => document.querySelector(sel);
const $all = (sel) => document.querySelectorAll(sel);

function esc(str) { const d = document.createElement("div"); d.textContent = str || ""; return d.innerHTML; }

function renderMarkdown(text) {
    let html = esc(text);
    html = html.replace(/```(\w*)\n([\s\S]*?)```/g, '<pre><code>$2</code></pre>');
    html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
    html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');
    html = html.replace(/^- (.+)$/gm, '<li>$1</li>');
    html = html.replace(/((?:<li>.*?<\/li>\s*)+)/g, '<ul>$1</ul>');
    html = html.replace(/\n/g, '<br>');
    return html;
}

function toast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $one("#toast-container").appendChild(el);
    setTimeout(() => el.remove(), 4000);
}

async function api(url, options = {}) {
    const res = await fetch(url, options);
    if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(err.detail || "Request failed");
    }
    return await res.json();
}

// ============ AGENT BAR STATE ============
let agentConversationId = null;
let activePanel = null; // "peers" | "requests" | "memory" | "discovery" | null

function togglePanel(name) {
    const panels = ["peers", "requests", "memory", "discovery"];
    panels.forEach(p => {
        const el = $one(`#agent-panel-${p}`);
        if (el) el.style.display = (p === name && activePanel !== name) ? "block" : "none";
    });
    activePanel = activePanel === name ? null : name;
    if (name === "peers" && activePanel === "peers") loadPeers();
    if (name === "requests" && activePanel === "requests") loadPendingRequests();
    if (name === "memory" && activePanel === "memory") loadMemory();
    if (name === "discovery" && activePanel === "discovery") loadDiscovered();
}

// ============ AGENT BAR TOGGLE ============
$one("#agent-bar-toggle").addEventListener("click", () => {
    const bar = $one("#agent-bar");
    bar.classList.toggle("expanded");
    if (bar.classList.contains("expanded")) $one("#agent-input").focus();
});

$one("#btn-agent-expand").addEventListener("click", (e) => {
    e.stopPropagation();
    const bar = $one("#agent-bar");
    bar.classList.toggle("expanded");
    if (bar.classList.contains("expanded")) $one("#agent-input").focus();
});

document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "/") {
        e.preventDefault();
        const bar = $one("#agent-bar");
        bar.classList.toggle("expanded");
        if (bar.classList.contains("expanded")) $one("#agent-input").focus();
    }
    if (e.key === "Escape") {
        $one("#agent-bar").classList.remove("expanded");
        activePanel = null;
        ["peers", "requests", "memory", "discovery"].forEach(p => {
            const el = $one(`#agent-panel-${p}`);
            if (el) el.style.display = "none";
        });
    }
});

// ============ PANEL BUTTONS ============
$one("#btn-agent-peers").addEventListener("click", (e) => { e.stopPropagation(); togglePanel("peers"); });
$one("#btn-agent-requests").addEventListener("click", (e) => { e.stopPropagation(); togglePanel("requests"); });
$one("#btn-agent-memory").addEventListener("click", (e) => { e.stopPropagation(); togglePanel("memory"); });
$one("#btn-agent-discovery").addEventListener("click", (e) => { e.stopPropagation(); togglePanel("discovery"); });

// ============ CHAT ============
async function sendAgentMessage(message) {
    if (!message.trim()) return;
    const messagesEl = $one("#agent-messages");

    const userMsg = document.createElement("div");
    userMsg.className = "agent-msg agent-msg-user";
    userMsg.textContent = message;
    messagesEl.appendChild(userMsg);

    const loadingMsg = document.createElement("div");
    loadingMsg.className = "agent-msg agent-msg-loading";
    loadingMsg.innerHTML = `<div class="spinner"></div> Thinking...`;
    messagesEl.appendChild(loadingMsg);
    messagesEl.scrollTop = messagesEl.scrollHeight;

    $one("#agent-input").value = "";
    $one("#agent-suggestions").innerHTML = "";

    try {
        const res = await api("/agent/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ message, conversation_id: agentConversationId }),
        });
        agentConversationId = res.conversation_id;
        loadingMsg.remove();

        const agentMsg = document.createElement("div");
        agentMsg.className = "agent-msg agent-msg-agent";
        agentMsg.innerHTML = renderMarkdown(res.message);

        if (res.actions_taken && res.actions_taken.length > 0) {
            const actionsDiv = document.createElement("div");
            actionsDiv.className = "agent-msg-actions";
            res.actions_taken.forEach((a) => {
                const chip = document.createElement("span");
                chip.className = "action-chip";
                chip.textContent = `⚡ ${a.tool}`;
                actionsDiv.appendChild(chip);
            });
            agentMsg.appendChild(actionsDiv);
        }
        messagesEl.appendChild(agentMsg);

        if (res.suggestions && res.suggestions.length > 0) {
            $one("#agent-suggestions").innerHTML = res.suggestions
                .map((s) => `<button class="suggestion-chip" onclick="sendAgentMessage('${s.replace(/'/g, "\\'")}')">${esc(s)}</button>`)
                .join("");
        }
    } catch (e) {
        loadingMsg.remove();
        const errMsg = document.createElement("div");
        errMsg.className = "agent-msg agent-msg-system";
        errMsg.textContent = `⚠️ ${e.message}`;
        messagesEl.appendChild(errMsg);
    }
    messagesEl.scrollTop = messagesEl.scrollHeight;
}

$one("#agent-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendAgentMessage($one("#agent-input").value); }
});
$one("#btn-agent-send").addEventListener("click", () => sendAgentMessage($one("#agent-input").value));

// ============ PEERS PANEL ============
async function loadPeers() {
    try {
        const data = await api("/agent/peers");
        const peers = data.peers || [];
        $one("#peer-count").textContent = peers.length;
        const list = $one("#peers-list");
        if (peers.length === 0) {
            list.innerHTML = `<div class="peers-empty">No peers connected.</div>`;
            return;
        }
        list.innerHTML = peers.map((p) => `
            <div class="peer-card">
                <div class="peer-card-info">
                    <span class="peer-icon">${p.icon || "🤖"}</span>
                    <div class="peer-details">
                        <span class="peer-name">${esc(p.name)}</span>
                        <span class="peer-meta">${esc(p.relationship)} · ${esc(p.permission)}</span>
                    </div>
                </div>
                <div class="peer-card-actions">
                    <select class="perm-select" onchange="setPermission('${esc(p.agent_id)}', this.value)" title="Permission level">
                        <option value="ask_always" ${p.permission === "ask_always" ? "selected" : ""}>Ask Always</option>
                        <option value="auto_approve" ${p.permission === "auto_approve" ? "selected" : ""}>Auto Approve</option>
                        <option value="tools_only" ${p.permission === "tools_only" ? "selected" : ""}>Tools Only</option>
                    </select>
                    <button class="btn btn-xs btn-danger" onclick="disconnectPeer('${esc(p.agent_id)}')">×</button>
                </div>
            </div>`).join("");
    } catch (e) { console.error(e); }
}

$one("#btn-add-peer").addEventListener("click", async () => {
    const url = $one("#peer-url-input").value.trim();
    if (!url) return;
    try {
        await api("/agent/peers/register", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ base_url: url }),
        });
        $one("#peer-url-input").value = "";
        toast("Peer connected!", "success");
        loadPeers();
    } catch (e) { toast(`Failed: ${e.message}`, "error"); }
});

async function disconnectPeer(agentId) {
    try {
        await api(`/agent/peers/unregister?agent_id=${encodeURIComponent(agentId)}`, { method: "POST" });
        toast("Peer disconnected", "info");
        loadPeers();
    } catch (e) { toast(`Failed: ${e.message}`, "error"); }
}

async function setPermission(agentId, level) {
    try {
        await api("/agent/permissions", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ peer_agent_id: agentId, level }),
        });
        toast(`Permission set to ${level}`, "success");
    } catch (e) { toast(`Failed: ${e.message}`, "error"); }
}

// ============ PENDING REQUESTS PANEL ============
async function loadPendingRequests() {
    try {
        const data = await api("/agent/requests/pending");
        const reqs = data.requests || [];
        $one("#request-count").textContent = reqs.length;
        const list = $one("#requests-list");
        if (reqs.length === 0) {
            list.innerHTML = `<div class="peers-empty">No pending requests.</div>`;
            return;
        }
        list.innerHTML = reqs.map((r) => `
            <div class="request-card">
                <div class="request-info">
                    <span class="request-from">${esc(r.from_name)}</span>
                    <span class="request-tool">wants to run <strong>${esc(r.tool)}</strong></span>
                    ${r.reason ? `<span class="request-reason">${esc(r.reason)}</span>` : ""}
                </div>
                <div class="request-actions">
                    <button class="btn btn-xs btn-approve" onclick="approveRequest('${esc(r.request_id)}', true)">✓ Approve</button>
                    <button class="btn btn-xs btn-danger" onclick="approveRequest('${esc(r.request_id)}', false)">✗ Deny</button>
                </div>
            </div>`).join("");
    } catch (e) { console.error(e); }
}

async function approveRequest(requestId, approved) {
    try {
        await api("/agent/approve", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ request_id: requestId, approved }),
        });
        toast(approved ? "Request approved" : "Request denied", approved ? "success" : "info");
        loadPendingRequests();
    } catch (e) { toast(`Failed: ${e.message}`, "error"); }
}

// ============ SHARED MEMORY PANEL ============
async function loadMemory() {
    try {
        const data = await api("/agent/memory");
        const entries = data.entries || [];
        const list = $one("#memory-list");
        if (entries.length === 0) {
            list.innerHTML = `<div class="peers-empty">No shared memories yet.</div>`;
            return;
        }
        list.innerHTML = entries.map((m) => `
            <div class="memory-card">
                <div class="memory-source">${esc(m.source_name || m.source_agent_id)}</div>
                <div class="memory-key">${esc(m.key)}</div>
                <div class="memory-value">${esc(m.value)}</div>
                <div class="memory-time">${new Date(m.timestamp).toLocaleString()}</div>
            </div>`).join("");
    } catch (e) { console.error(e); }
}

// ============ DISCOVERY PANEL ============
async function loadDiscovered() {
    try {
        const data = await api("/agent/discover");
        const agents = data.discovered || [];
        const list = $one("#discovery-list");
        if (agents.length === 0) {
            list.innerHTML = `<div class="peers-empty">No agents discovered on the network.</div>`;
            return;
        }
        list.innerHTML = agents.map((a) => `
            <div class="discovery-card">
                <div class="discovery-info">
                    <span>${a.icon || "🤖"} ${esc(a.name)}</span>
                    <span class="discovery-url">${esc(a.base_url)}</span>
                </div>
                <button class="btn btn-xs btn-primary" onclick="connectDiscovered('${esc(a.base_url)}')">Connect</button>
            </div>`).join("");
    } catch (e) { console.error(e); }
}

async function connectDiscovered(url) {
    try {
        await api("/agent/peers/register", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ base_url: url }),
        });
        toast("Connected to discovered agent!", "success");
        loadPeers();
        loadDiscovered();
    } catch (e) { toast(`Failed: ${e.message}`, "error"); }
}

$one("#btn-broadcast").addEventListener("click", async () => {
    try {
        await api("/agent/discover/broadcast", { method: "POST" });
        toast("Presence broadcasted on network", "success");
    } catch (e) { toast(`Failed: ${e.message}`, "error"); }
});

// ============ POLL FOR PENDING REQUESTS ============
setInterval(async () => {
    try {
        const data = await api("/agent/requests/pending");
        const count = (data.requests || []).length;
        $one("#request-count").textContent = count;
        if (count > 0) $one("#btn-agent-requests").classList.add("has-pending");
        else $one("#btn-agent-requests").classList.remove("has-pending");
    } catch (e) { /* silent */ }
}, 10000);

// ============ INIT ============
if (!localStorage.getItem("aap-seen")) {
    setTimeout(() => { $one("#agent-bar").classList.add("expanded"); localStorage.setItem("aap-seen", "1"); }, 1000);
}

(async () => {
    try {
        const status = await api("/agent/status");
        $one("#agent-status-text").textContent = `Agent Online — ${status.capabilities_count} tools · ${status.peers_connected} peers`;
        $one("#peer-count").textContent = status.peers_connected;
        $one("#request-count").textContent = status.pending_requests;
        if (status.pending_requests > 0) $one("#btn-agent-requests").classList.add("has-pending");
    } catch (e) {
        $one("#agent-status-text").textContent = "Agent Offline";
    }
})();
