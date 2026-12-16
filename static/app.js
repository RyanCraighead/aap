"use strict";

const $ = (selector) => document.querySelector(selector);
const svgPaths = {
  box: "M12 2 3 7v10l9 5 9-5V7ZM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5",
  peers:
    "M15 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm4-4a4 4 0 0 1 0 8m2 4q4 1 4 6",
  shield: "M12 2 3 6v6q1 7 9 10 8-3 9-10V6ZM8 12l3 3 5-6",
  memory: "M3 6a9 4 0 1 0 18 0 9 4 0 1 0-18 0v12a9 4 0 0 0 18 0V6M3 12a9 4 0 0 0 18 0",
  radio:
    "M10 12a2 2 0 1 0 4 0 2 2 0 1 0-4 0M7 7a7 7 0 0 0 0 10M17 7a7 7 0 0 1 0 10M4 4a11 11 0 0 0 0 16M20 4a11 11 0 0 1 0 16",
  chat: "M5 4h14q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 2-2ZM8 9h8m-8 4h5",
  play: "M6 4v16l14-8Z",
  search: "M3 10a7 7 0 1 0 14 0 7 7 0 1 0-14 0M15 15l6 6",
  external: "M6 18 18 6M7 6h11v11",
  server: "M3 4h18v6H3zM3 14h18v6H3zM7 7h1m-1 10h1",
  copy: "M9 9h12v12H9zM15 5V3H3v12h2",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3",
  hello: "M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0m6 2q4 5 8 0M9 9h.1M15 9h.1",
  get_app_info: "M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0M12 11v6m0-10v.1",
  send_to_peer: "M3 9 21 3l-6 18-4-8ZM11 13 21 3",
  request_peer_action: "M3 7h17l-4-4m5 14H4l4 4",
  inspect_target_repo: "M3 18V4h7l2 3h9v4M10 16a4 4 0 1 0 8 0 4 4 0 1 0-8 0M17 19l4 3",
  reload_sidecar: "M4 10a8 8 0 0 1 14-4l2 3M20 4v5h-5m5 5a8 8 0 0 1-14 4l-2-3m0 5v-5h5",
  write_sidecar_config: "M11 4H4v16h16v-7M9 15l1-4L19 2l3 3-9 9Z",
};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function icon(name) {
  const namespace = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(namespace, "svg");
  const path = document.createElementNS(namespace, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", Object.hasOwn(svgPaths, name) ? svgPaths[name] : svgPaths.box);
  svg.append(path);
  return svg;
}

document
  .querySelectorAll("[data-icon]")
  .forEach((node) => node.replaceWith(icon(node.dataset.icon)));

let noticeTimer;
function notify(message) {
  $("#notice").textContent = message;
  $("#notice").hidden = false;
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => {
    $("#notice").hidden = true;
  }, 4500);
}

async function api(url, body) {
  const res = await fetch(
    url,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await res.json().catch(() => null);
  if (!res.ok || data == null) {
    const reason = data?.detail;
    throw new Error(
      Array.isArray(reason)
        ? reason.map((e) => e.msg).join(", ")
        : reason || "Request failed (" + res.status + ")",
    );
  }
  return data;
}

function button(label, onClick, style) {
  const node = element("button", label, style);
  node.onclick = async () => {
    node.disabled = true;
    try {
      await onClick();
    } catch (error) {
      notify(error.message);
    } finally {
      node.disabled = false;
    }
  };
  return node;
}

let tools = [];
let selected;
let conversation;
let responseText = "";
let pendingToolId;
let currentView;
let currentStatus;

async function refreshStatus() {
  try {
    const status = await api("/agent/status");
    currentStatus = status;
    $("#connection").textContent = "Online";
    $(".status").className = "status online";
    $("#identity").textContent = status.name + "  ·  " + status.protocol.toUpperCase();
    $("#pending").textContent = status.pending_requests;
    $("#pending").hidden = !status.pending_requests;
    $("#chat-window").hidden = !status.chat_enabled;
    $("#chat-setup").hidden = status.chat_enabled;
    $("#broadcast").hidden = !status.discovery_enabled;
    $("#discovery-note").hidden = status.discovery_enabled;
  } catch (error) {
    $("#connection").textContent = "Offline";
    $(".status").className = "status offline";
    throw error;
  }
}

async function loadTools() {
  const [manifest, sidecar] = await Promise.all([
    api("/.well-known/agent.json"),
    api("/sidecar/status"),
  ]);
  tools = manifest.capabilities;
  $("#total").textContent = tools.length;
  $("#mode").textContent = sidecar.enabled ? "Sidecar mode" : "Native mode";
  const active = tools.find((tool) => tool.name === selected?.name);
  if (!active || JSON.stringify(active) !== JSON.stringify(selected)) {
    selectTool(active || tools.find((tool) => tool.name === "get_app_info") || tools[0]);
  } else {
    renderList();
  }
}

function renderList() {
  const list = $("#tool-list");
  list.replaceChildren();
  const query = $("#filter").value.trim().toLowerCase();
  for (const tool of tools) {
    if (!tool.name.toLowerCase().includes(query)) continue;
    const item = element("button");
    item.setAttribute("aria-pressed", tool.name === selected.name);
    item.append(icon(tool.name), element("span", tool.name));
    if (tool.requires_approval) {
      const lock = icon("lock");
      lock.classList.add("lock");
      item.append(lock);
      item.setAttribute("aria-label", tool.name + ", requires approval");
    }
    item.onclick = () => {
      selectTool(tool);
      if (matchMedia("(max-width: 760px)").matches) $("#runner").scrollIntoView({ block: "start" });
    };
    list.append(item);
  }
  if (!list.childElementCount) list.append(element("p", "No tools match your filter.", "empty"));
}
$("#filter").oninput = renderList;

function selectTool(tool) {
  selected = tool;
  pendingToolId = null;
  renderList();
  $("#tool-name").textContent = tool.name;
  $("#description").textContent = tool.description;
  $("#run-label").textContent = tool.requires_approval ? "Request approval" : "Run tool";
  $("#review-note").textContent = tool.requires_approval ? "Review before execution" : "";
  $("#run").disabled = false;
  const fields = $("#fields");
  fields.replaceChildren();
  for (const [name, schema] of Object.entries(tool.parameters.properties || {})) {
    const label = element("label", name);
    const json = ["object", "array"].includes(schema.type);
    const input = element(json ? "textarea" : "input");
    input.name = name;
    input.dataset.kind = schema.type || "string";
    input.required = tool.parameters.required?.includes(name) || false;
    input.placeholder = schema.description || (json ? "Enter JSON" : name);
    if (!input.required) label.append(element("small", "optional"));
    label.append(input);
    fields.append(label);
  }
  if (!fields.childElementCount)
    fields.append(element("p", "No parameters required.", "no-params"));
  showResult("", null);
}

function readFields() {
  const params = Object.create(null);
  for (const input of document.querySelectorAll("#fields input, #fields textarea")) {
    if (!input.value.trim()) continue;
    if (input.dataset.kind === "string") {
      params[input.name] = input.value;
      continue;
    }
    try {
      const value = JSON.parse(input.value);
      const kind = Array.isArray(value) ? "array" : typeof value;
      if (
        value == null ||
        (kind !== input.dataset.kind &&
          !(input.dataset.kind === "integer" && Number.isInteger(value)))
      )
        throw new Error();
      params[input.name] = value;
    } catch {
      throw new Error("Enter a valid " + input.dataset.kind + " for " + input.name + ".");
    }
  }
  return params;
}

function showResult(status, data, time) {
  const output = $("#response");
  $("#result-status").textContent = status;
  $("#result-status").dataset.state = status;
  $("#duration").textContent = time == null ? "" : Math.round(time) + " ms";
  $("#copy").disabled = data == null;
  responseText = data == null ? "" : JSON.stringify(data, null, 2);
  output.textContent =
    status === "Running" ? "Calling the agent…" : "Run this tool to see its response.";
  if (!responseText) return;
  if (responseText.length > 100000) {
    output.textContent = responseText;
    return;
  }
  output.replaceChildren();
  // Color JSON tokens using text nodes, including strings returned by remote agents.
  const parts = responseText.split(/("(?:\\.|[^"\\])*":?|\b(?:true|false|null|\d+)\b)/g);
  parts.forEach((part, i) => {
    if (i % 2 === 0) output.append(part);
    else
      output.append(
        element(
          "span",
          part,
          part.endsWith(":") ? "key" : part.startsWith('"') ? "string" : "value",
        ),
      );
  });
  output.scrollTop = 0;
}

async function runTool() {
  const tool = selected;
  const start = performance.now();
  $("#run").disabled = true;
  showResult("Running", null);
  try {
    const data = await api("/agent/execute", { tool: tool.name, parameters: readFields() });
    if (selected !== tool) return;
    const state = data.success ? "Success" : data.status === "pending" ? "Pending" : "Failed";
    showResult(state, data.success ? data.result : data, performance.now() - start);
    if (state === "Pending") {
      pendingToolId = data.request_id;
      $("#review-note").replaceChildren(element("a", "Open Approvals →"));
      $("#review-note a").href = "#approvals";
      await refreshStatus();
    }
  } catch (error) {
    if (selected === tool) showResult("Failed", { error: error.message });
  } finally {
    if (selected === tool) $("#run").disabled = false;
  }
}

$("#run-form").onsubmit = (event) => {
  event.preventDefault();
  runTool();
};
$("#copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(responseText);
    notify("Response copied");
  } catch {
    notify("Copy unavailable. Select the response text to copy it.");
  }
};

function rows(selector, items, empty, render) {
  const list = $(selector);
  list.replaceChildren();
  if (!items.length) list.append(element("p", empty, "empty"));
  for (const item of items) {
    const row = element("div", null, "entry");
    render(row, item);
    list.append(row);
  }
}

async function connect(base_url) {
  await api("/agent/peers/register", { base_url });
  $("#peer-url").value = "";
  notify("Peer connected");
  if (currentView !== "peers") location.hash = "peers";
  else await loadPeers();
}

$("#connect-form").onsubmit = async (event) => {
  event.preventDefault();
  const submit = $("#connect-form button");
  submit.disabled = true;
  try {
    await connect($("#peer-url").value.trim());
  } catch (error) {
    notify(error.message);
  } finally {
    submit.disabled = false;
  }
};

async function loadPeers() {
  const { peers } = await api("/agent/peers");
  rows(
    "#peer-list",
    peers,
    "No connected peers. Enter a running agent’s URL above.",
    (row, peer) => {
      row.append(element("h2", peer.name), element("p", peer.base_url + " · " + peer.relationship));
      const controls = element("div", null, "row controls");
      const policy = element("select");
      policy.setAttribute("aria-label", "Permission for " + peer.name);
      for (const [value, label] of Object.entries({
        ask_always: "Always ask",
        tools_only: "Selected tools",
        auto_approve: "Auto-approve",
      })) {
        policy.add(new Option(label, value, false, peer.permission === value));
      }
      const allowed = element("div", null, "allowed");
      for (const tool of tools.filter((t) => !t.requires_approval)) {
        const label = element("label", tool.name);
        const input = element("input");
        input.type = "checkbox";
        input.value = tool.name;
        input.checked = peer.allowed_tools.includes(tool.name);
        label.prepend(input);
        allowed.append(label);
      }
      policy.onchange = () => {
        allowed.hidden = policy.value !== "tools_only";
      };
      policy.onchange();
      controls.append(
        policy,
        button("Save policy", async () => {
          const allowed_tools =
            policy.value === "tools_only"
              ? [...allowed.querySelectorAll(":checked")].map((box) => box.value)
              : [];
          await api("/agent/permissions", {
            peer_agent_id: peer.agent_id,
            level: policy.value,
            allowed_tools,
          });
          notify("Permission saved");
        }),
        button(
          "Disconnect",
          async () => {
            await api("/agent/peers/unregister?agent_id=" + encodeURIComponent(peer.agent_id), {});
            await loadPeers();
            await refreshStatus();
          },
          "danger",
        ),
      );
      row.append(controls, allowed);
    },
  );
}

async function loadApprovals() {
  const { requests } = await api("/agent/requests/pending");
  rows("#queue", requests, "No requests awaiting review.", (row, req) => {
    row.append(element("h2", req.tool), element("p", req.from_name + " · " + req.from_agent_id));
    if (req.reason) row.append(element("p", req.reason));
    row.append(element("pre", JSON.stringify(req.parameters, null, 2)));
    async function decide(approved) {
      const result = await api("/agent/approve", { request_id: req.request_id, approved });
      if (pendingToolId === result.request_id) {
        pendingToolId = null;
        $("#review-note").textContent = "Review before execution";
        showResult(result.status === "approved" ? "Success" : "Denied", result.result ?? result);
      }
      $("#decision").replaceChildren(
        element("h2", req.tool + " · " + result.status),
        element("p", result.message),
        element("pre", JSON.stringify(result.result ?? {}, null, 2)),
      );
      await Promise.all([loadApprovals(), refreshStatus(), loadTools()]);
    }
    row.append(
      button("Approve", () => decide(true), "primary"),
      button("Deny", () => decide(false), "danger"),
    );
  });
}

async function loadMemory() {
  const { entries } = await api("/agent/memory");
  rows("#entries", entries, "No shared memory entries.", (row, item) => {
    row.append(
      element("h2", item.key),
      element("p", item.source_name + " · " + new Date(item.timestamp).toLocaleString()),
      element("pre", item.value),
    );
  });
}

async function loadDiscovery() {
  const { discovered } = await api("/agent/discover");
  rows(
    "#agents",
    discovered,
    currentStatus?.discovery_enabled ? "No agents discovered yet." : "",
    (row, item) => {
      row.append(
        element("h2", item.name),
        element("p", item.base_url),
        button("Connect", () => connect(item.base_url)),
      );
    },
  );
}

$("#broadcast").onclick = async () => {
  try {
    await api("/agent/discover/broadcast", {});
    notify("Presence broadcast");
  } catch (error) {
    notify(error.message);
  }
};

$("#chat-form").onsubmit = async (event) => {
  event.preventDefault();
  const input = $("#message");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  const reply = element("p", "Thinking…");
  $("#messages").append(element("p", message, "user"), reply);
  $("#chat-form button").disabled = true;
  try {
    const data = await api("/agent/chat", { message, conversation_id: conversation });
    conversation = data.conversation_id;
    reply.textContent = data.message;
    for (const action of data.actions_taken) {
      reply.append(element("small", action.tool + " · " + action.result.status));
    }
    await refreshStatus();
  } catch (error) {
    reply.textContent = error.message;
  } finally {
    $("#chat-form button").disabled = false;
  }
  reply.scrollIntoView({ block: "nearest" });
};

const views = {
  tools: loadTools,
  peers: loadPeers,
  approvals: loadApprovals,
  memory: loadMemory,
  discovery: loadDiscovery,
  chat: () => $("#message").focus(),
};

async function navigate() {
  const hash = location.hash.slice(1);
  currentView = Object.hasOwn(views, hash) ? hash : "tools";
  document.querySelectorAll("section").forEach((section) => {
    section.hidden = section.id !== currentView;
  });
  document.querySelectorAll("nav a").forEach((link) => {
    if (link.hash === "#" + currentView) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  window.scrollTo(0, 0);
  try {
    await refreshStatus();
    const initial = !selected;
    if (initial && currentView !== "tools") await loadTools();
    await views[currentView]();
    if (initial && currentView === "tools" && selected?.name === "get_app_info") await runTool();
  } catch (error) {
    if (!selected) {
      $("#tool-name").textContent = "Runtime unavailable";
      $("#description").textContent = error.message;
    }
    notify(error.message);
  }
}
window.addEventListener("hashchange", navigate);
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === "/") {
    event.preventDefault();
    location.hash = "chat";
    $("#message").focus();
  }
});
navigate();
setInterval(async () => {
  if (document.hidden) return;
  try {
    await refreshStatus();
    if (!selected) await loadTools();
    if (["approvals", "discovery", "memory"].includes(currentView)) await views[currentView]();
  } catch (error) {
    console.warn(error.message);
  }
}, 10000);
