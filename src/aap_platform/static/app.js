"use strict";

const state = {
  csrf: "",
  identity: "",
  activeView: "overview",
  dashboard: null,
  processes: [],
  adapters: [],
  bindings: [],
  agents: [],
  workflows: [],
  grants: [],
  plugins: [],
  models: [],
  audit: [],
  bearer: window.sessionStorage.getItem("aap-bearer-token") || "",
  authPrompted: false,
};

const TITLES = {
  overview: "Overview",
  applications: "Applications",
  swarm: "Agent swarm",
  workflows: "Workflows",
  forge: "Adapter Forge",
  grants: "Authority grants",
  plugins: "Plugins",
  audit: "Audit ledger",
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

function node(tag, options = {}, children = []) {
  const element = document.createElement(tag);
  if (options.className) element.className = options.className;
  if (options.text !== undefined) element.textContent = String(options.text);
  if (options.title) element.title = options.title;
  if (options.type) element.type = options.type;
  if (options.value !== undefined) element.value = options.value;
  if (options.dataset) Object.assign(element.dataset, options.dataset);
  if (options.attrs) {
    for (const [key, value] of Object.entries(options.attrs)) {
      if (value !== undefined && value !== null) element.setAttribute(key, String(value));
    }
  }
  if (options.onClick) element.addEventListener("click", options.onClick);
  const list = Array.isArray(children) ? children : [children];
  for (const child of list) {
    if (child === null || child === undefined) continue;
    element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
}

function clear(element) {
  element.replaceChildren();
  return element;
}

function empty(text) {
  return node("div", { className: "empty-state", text });
}

function truncate(value, length = 48) {
  const text = value === null || value === undefined ? "—" : String(value);
  return text.length > length ? `${text.slice(0, Math.max(1, length - 1))}…` : text;
}

function formatDate(value) {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString();
}

function formatBytes(value) {
  const bytes = Number(value || 0);
  if (!Number.isFinite(bytes) || bytes < 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let amount = bytes;
  let index = 0;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index += 1;
  }
  return `${amount.toFixed(index === 0 ? 0 : 1)} ${units[index]}`;
}

function toast(message, kind = "info") {
  const item = node("div", { className: `toast ${kind}`, text: message });
  $("#toast-stack").append(item);
  window.setTimeout(() => item.remove(), 4800);
}

async function api(path, options = {}, retryAuthentication = true) {
  const method = String(options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (options.body !== undefined && !(options.body instanceof FormData)) {
    headers.set("content-type", "application/json");
  }
  if (state.bearer) headers.set("authorization", `Bearer ${state.bearer}`);
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    headers.set("x-aap-csrf", state.csrf);
  }
  const response = await fetch(path, { ...options, method, headers });
  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json")
    ? await response.json()
    : await response.text();
  if (response.status === 401 && retryAuthentication && !state.authPrompted) {
    state.authPrompted = true;
    const token = window.prompt("This AAP host requires its remote bearer token:", "");
    if (token) {
      state.bearer = token.trim();
      window.sessionStorage.setItem("aap-bearer-token", state.bearer);
      state.authPrompted = false;
      return api(path, options, false);
    }
  }
  if (!response.ok) {
    const message = typeof payload === "object" && payload
      ? payload.detail || payload.message || JSON.stringify(payload)
      : String(payload || response.statusText);
    throw new Error(message);
  }
  return payload;
}

function jsonBody(value) {
  return JSON.stringify(value);
}

function statusBadge(value) {
  const normalized = String(value || "unknown").toLowerCase();
  const bad = ["failed", "blocked", "revoked", "expired", "offline", "invalid"].some((part) => normalized.includes(part));
  const warn = ["waiting", "stale", "pending", "exhausted", "disabled"].some((part) => normalized.includes(part));
  return node("span", {
    className: `status-badge${bad ? " bad" : warn ? " warn" : ""}`,
    text: normalized.replaceAll("_", " "),
  });
}

function metaCell(label, value, title = null) {
  return node("div", { className: "meta-cell" }, [
    node("span", { text: label }),
    node("strong", { text: truncate(value), title: title || String(value ?? "") }),
  ]);
}

function actionButton(label, handler, kind = "secondary") {
  return node("button", { className: kind, type: "button", text: label, onClick: handler });
}

function iconFor(name) {
  const safe = String(name || "A").trim();
  return safe ? safe[0].toUpperCase() : "A";
}

function goTo(view) {
  if (!TITLES[view]) return;
  state.activeView = view;
  $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.view === view));
  $$(".view").forEach((item) => item.classList.toggle("active", item.id === `view-${view}`));
  $("#page-title").textContent = TITLES[view];
  refreshView(view).catch((error) => toast(error.message, "error"));
}

async function initializeSession() {
  const session = await api("/api/v1/session");
  state.csrf = session.csrf_token;
  state.identity = session.identity_fingerprint;
  $("#identity-short").textContent = `${session.identity_fingerprint.slice(0, 18)}… · ${session.loopback_only ? "loopback" : "remote enabled"}`;
}

async function loadCore() {
  const [dashboard, bindings, agents, models, workflows] = await Promise.all([
    api("/api/v1/dashboard"),
    api("/api/v1/bindings"),
    api("/api/v1/agents"),
    api("/api/v1/models"),
    api("/api/v1/workflows"),
  ]);
  state.dashboard = dashboard;
  state.bindings = bindings.bindings || [];
  state.agents = agents.agents || [];
  state.models = models.models || [];
  state.workflows = workflows.workflows || [];
  renderStatus();
}

function renderStatus() {
  if (!state.dashboard) return;
  const a2a = $("#a2a-pill");
  a2a.textContent = state.dashboard.a2a_available ? "A2A 1.0 ready" : "A2A optional SDK missing";
  a2a.className = `pill ${state.dashboard.a2a_available ? "" : "neutral"}`.trim();
  $("#model-pill").textContent = `${state.dashboard.model_profiles} model profile${state.dashboard.model_profiles === 1 ? "" : "s"}`;
}

function renderOverview() {
  const dashboard = state.dashboard;
  if (!dashboard) return;
  const metrics = [
    [dashboard.bindings, "App projections"],
    [dashboard.agents, "Logical agents"],
    [dashboard.workflows, "Workflows"],
    [dashboard.active_grants, "Active grants"],
    [dashboard.plugins, "Plugins"],
  ];
  clear($("#metrics"));
  for (const [value, label] of metrics) {
    $("#metrics").append(node("div", { className: "metric" }, [
      node("strong", { text: value }),
      node("span", { text: label }),
    ]));
  }

  const bindingRoot = clear($("#overview-bindings"));
  bindingRoot.className = state.bindings.length ? "timeline" : "empty-state";
  if (!state.bindings.length) {
    bindingRoot.textContent = "No applications attached yet.";
  } else {
    for (const binding of state.bindings.slice(0, 6)) {
      bindingRoot.append(node("div", { className: "timeline-item" }, [
        node("span", { className: "timeline-dot" }),
        node("div", {}, [
          node("strong", { text: binding.display_name }),
          node("span", { text: `${binding.process.name} · PID ${binding.process.pid}` }),
        ]),
        node("span", { text: binding.status }),
      ]));
    }
  }

  const auditRoot = clear($("#overview-audit"));
  const events = dashboard.recent_audit || [];
  if (!events.length) {
    auditRoot.append(empty("No authority events recorded yet."));
  } else {
    for (const event of events) {
      auditRoot.append(node("div", { className: "timeline-item" }, [
        node("span", { className: "timeline-dot" }),
        node("div", {}, [
          node("strong", { text: event.action }),
          node("span", { text: `${event.actor} → ${truncate(event.target, 28)}` }),
        ]),
        node("span", { text: formatDate(event.timestamp) }),
      ]));
    }
  }
}

async function loadProcesses() {
  const query = $("#process-search").value.trim();
  const [processes, adapters] = await Promise.all([
    api(`/api/v1/processes?query=${encodeURIComponent(query)}&limit=300`),
    api("/api/v1/adapters"),
  ]);
  state.processes = processes.processes || [];
  state.adapters = adapters.adapters || [];
  renderProcesses();
}

function renderProcesses() {
  const root = clear($("#process-table"));
  root.append(node("div", { className: "table-row header" }, [
    node("span", { text: "Application" }),
    node("span", { text: "PID" }),
    node("span", { text: "Executable" }),
    node("span", { text: "Status" }),
    node("span", { text: "Actions" }),
  ]));
  if (!state.processes.length) {
    root.append(empty("No matching processes were found."));
    return;
  }
  const boundPids = new Set(state.bindings.filter((item) => item.status === "attached").map((item) => item.process.pid));
  for (const process of state.processes) {
    const attached = boundPids.has(process.pid);
    const title = node("div", { className: "table-main" }, [
      node("span", { className: "app-icon", text: iconFor(process.name) }),
      node("div", { className: "truncate", title: process.name }, [
        node("strong", { text: process.name }),
        node("div", { className: "meta-cell", text: truncate(process.username || process.platform, 28) }),
      ]),
    ]);
    const actions = node("div", { className: "table-actions" }, [
      actionButton("Forge", () => selectForForge(process.pid)),
      actionButton(attached ? "Attached" : "Attach", () => attachProcess(process), attached ? "secondary" : "primary"),
    ]);
    if (attached) actions.lastElementChild.disabled = true;
    root.append(node("div", { className: "table-row" }, [
      title,
      node("span", { text: process.pid }),
      node("span", { className: "truncate", text: process.exe || "Unavailable", title: process.exe || "" }),
      node("span", { text: process.status || "unknown" }),
      actions,
    ]));
  }
}

async function attachProcess(process) {
  const preferred = state.adapters.find((adapter) => adapter.id === "builtin.generic-process") || state.adapters[0];
  if (!preferred) throw new Error("No adapter is available");
  const result = await api("/api/v1/bindings", {
    method: "POST",
    body: jsonBody({ pid: process.pid, adapter_id: preferred.id, display_name: process.name }),
  });
  toast(`Projected ${result.binding.display_name} as an app agent`, "success");
  await loadCore();
  renderProcesses();
  renderBindings();
}

function selectForForge(pid) {
  $("#forge-pid").value = String(pid);
  goTo("forge");
}

function renderBindings() {
  const root = clear($("#binding-grid"));
  if (!state.bindings.length) {
    root.append(empty("Select a running process above to project an agent onto it."));
    return;
  }
  for (const binding of state.bindings) {
    const card = node("article", { className: "entity-card" }, [
      node("div", { className: "entity-top" }, [
        node("div", { className: "entity-title" }, [
          node("span", { className: "app-icon", text: iconFor(binding.display_name) }),
          node("div", {}, [
            node("h3", { text: binding.display_name }),
            node("p", { text: `${binding.process.name} · PID ${binding.process.pid}` }),
          ]),
        ]),
        statusBadge(binding.status),
      ]),
      node("div", { className: "entity-meta" }, [
        metaCell("Adapter", binding.adapter_id, binding.adapter_id),
        metaCell("Agent", binding.agent_id, binding.agent_id),
        metaCell("Attached", formatDate(binding.attached_at)),
        metaCell("Executable", binding.process.exe || "Unavailable", binding.process.exe || ""),
      ]),
      node("div", { className: "entity-actions" }, [
        actionButton("Inspect safely", () => inspectBinding(binding), "primary"),
        actionButton("Open Forge", () => selectForForge(binding.process.pid)),
        actionButton("Detach", () => detachBinding(binding), "danger"),
      ]),
    ]);
    root.append(card);
  }
}

async function inspectBinding(binding) {
  const grant = await api("/api/v1/grants", {
    method: "POST",
    body: jsonBody({
      subject_agent_id: binding.agent_id,
      audience_agent_id: binding.agent_id,
      capability_ids: ["process.inspect"],
      constraints: {},
      max_invocations: 1,
      expires_in_seconds: 120,
      reason: "One-time inspection requested from the AAP dashboard",
    }),
  });
  const result = await api("/api/v1/actions/execute", {
    method: "POST",
    body: jsonBody({
      binding_id: binding.id,
      caller_agent_id: binding.agent_id,
      capability_id: "process.inspect",
      parameters: {},
      grant_id: grant.id,
    }),
  });
  toast(result.success ? `Inspection complete: ${formatBytes(result.result?.memory_rss)} RSS` : result.error || "Inspection failed", result.success ? "success" : "error");
  await loadCore();
  renderOverview();
}

async function detachBinding(binding) {
  await api(`/api/v1/bindings/${encodeURIComponent(binding.id)}/detach`, { method: "POST" });
  toast(`${binding.display_name} detached`, "success");
  await loadCore();
  renderBindings();
  await loadProcesses();
}

function renderAgents() {
  const root = clear($("#agent-grid"));
  if (!state.agents.length) {
    root.append(empty("Create a Virtual Swarm or attach an application to create logical agents."));
    return;
  }
  const bindingById = new Map(state.bindings.map((item) => [item.id, item]));
  for (const agent of state.agents) {
    const binding = bindingById.get(agent.binding_id);
    const caps = agent.capability_ids || [];
    root.append(node("article", { className: "entity-card" }, [
      node("div", { className: "entity-top" }, [
        node("div", { className: "entity-title" }, [
          node("span", { className: "app-icon", text: iconFor(agent.role) }),
          node("div", {}, [
            node("h3", { text: agent.name }),
            node("p", { text: `${agent.role.replaceAll("_", " ")} · ${binding ? binding.display_name : "unbound"}` }),
          ]),
        ]),
        statusBadge(agent.status),
      ]),
      node("div", { className: "capabilities" }, caps.length
        ? caps.slice(0, 8).map((capability) => node("span", { className: "cap-chip", text: capability }))
        : [node("span", { className: "cap-chip", text: "conversation-only" })]),
      node("div", { className: "entity-meta" }, [
        metaCell("Model", agent.model_profile_id),
        metaCell("Context", "isolated mailbox"),
        metaCell("Agent ID", agent.id, agent.id),
        metaCell("Created", formatDate(agent.created_at)),
      ]),
      node("div", { className: "entity-actions" }, [
        actionButton("Test turn", () => testAgent(agent), "primary"),
        actionButton("A2A card", () => openAgentCard(agent)),
      ]),
    ]));
  }
}

async function testAgent(agent) {
  const message = window.prompt(`Send a private turn to ${agent.name}:`, "State your role and what you can contribute to an app workflow.");
  if (!message) return;
  const result = await api(`/api/v1/agents/${encodeURIComponent(agent.id)}/chat`, {
    method: "POST",
    body: jsonBody({ message }),
  });
  toast(truncate(result.message, 220), "success");
}

function openAgentCard(agent) {
  window.open(`/a2a/agents/${encodeURIComponent(agent.id)}/.well-known/agent-card.json`, "_blank", "noopener,noreferrer");
}

function populateSwarmDialog() {
  const modelSelect = clear($("#swarm-model"));
  for (const profile of state.models) {
    modelSelect.append(node("option", { value: profile.id, text: `${profile.name} · ${profile.provider}` }));
  }
  const bindingSelect = clear($("#swarm-binding"));
  bindingSelect.append(node("option", { value: "", text: "No specific application" }));
  for (const binding of state.bindings.filter((item) => item.status === "attached")) {
    bindingSelect.append(node("option", { value: binding.id, text: binding.display_name }));
  }
}

function showSwarmDialog() {
  populateSwarmDialog();
  $("#swarm-dialog").showModal();
}

async function createSwarm(event) {
  event.preventDefault();
  const payload = {
    name: $("#swarm-name").value.trim() || "Local App Swarm",
    model_profile_id: $("#swarm-model").value || "model_default",
    binding_id: $("#swarm-binding").value || null,
  };
  const result = await api("/api/v1/virtual-swarms", { method: "POST", body: jsonBody(payload) });
  $("#swarm-dialog").close();
  toast(`Created ${result.agents.length} logical agents and workflow ${result.workflow.name}`, "success");
  await loadCore();
  renderAgents();
  renderWorkflows();
  goTo("swarm");
}

function renderWorkflows() {
  const root = clear($("#workflow-list"));
  if (!state.workflows.length) {
    root.append(empty("Create a Virtual Swarm to generate a four-role workflow, or post a custom DAG through the API."));
    return;
  }
  for (const workflow of state.workflows) {
    const nodes = [];
    workflow.nodes.forEach((item, index) => {
      if (index) nodes.push(node("span", { className: "workflow-arrow", text: "→" }));
      nodes.push(node("div", { className: "workflow-node" }, [
        node("strong", { text: item.name }),
        node("span", { text: item.kind }),
      ]));
    });
    root.append(node("article", { className: "workflow-card" }, [
      node("div", { className: "workflow-head" }, [
        node("div", {}, [
          node("h3", { text: workflow.name }),
          node("p", { text: `${workflow.execution_mode} · ${workflow.nodes.length} nodes · ${workflow.description || "No description"}` }),
        ]),
        actionButton("Run", () => runWorkflow(workflow), "primary"),
      ]),
      node("div", { className: "workflow-nodes" }, nodes),
    ]));
  }
}

async function runWorkflow(workflow) {
  const goal = window.prompt(`Goal for ${workflow.name}:`, "Analyze the attached application and produce a safe, verifiable execution plan.");
  if (!goal) return;
  toast(`Running ${workflow.name}…`);
  const run = await api(`/api/v1/workflows/${encodeURIComponent(workflow.id)}/run`, {
    method: "POST",
    body: jsonBody({ input: { goal } }),
  });
  renderRun(run);
  toast(`Workflow ${run.status}`, run.status === "completed" ? "success" : run.status === "failed" ? "error" : "info");
}

function renderRun(run) {
  const root = $("#last-run");
  root.classList.remove("hidden");
  clear(root).append(
    node("div", { className: "panel-head" }, [
      node("div", {}, [node("p", { className: "eyebrow", text: "LATEST RUN" }), node("h3", { text: `${run.id} · ${run.status}` })]),
      statusBadge(run.status),
    ]),
    node("pre", { className: "json-block", text: JSON.stringify(run, null, 2) }),
  );
}

async function runForge() {
  const pid = Number($("#forge-pid").value);
  if (!Number.isInteger(pid) || pid < 1) throw new Error("Choose a valid process ID");
  const report = await api("/api/v1/forge/analyze", {
    method: "POST",
    body: jsonBody({
      pid,
      include_static_inspection: $("#forge-static").checked,
      include_uia_probe: $("#forge-uia").checked,
    }),
  });
  renderForge(report);
  toast(`Adapter Forge ranked ${report.surfaces.length} integration surfaces`, "success");
}

function renderForge(report) {
  const root = clear($("#forge-report"));
  const surfaces = node("article", { className: "panel" }, [
    node("p", { className: "eyebrow", text: "RANKED SURFACES" }),
    node("h3", { text: `${report.process.name} · PID ${report.process.pid}` }),
  ]);
  for (const surface of report.surfaces || []) {
    surfaces.append(node("div", { className: "surface" }, [
      node("div", { className: "score", text: `${Math.round(surface.score * 100)}` }),
      node("div", {}, [
        node("h4", { text: surface.method.replaceAll("_", " ") }),
        node("p", { text: surface.description }),
        node("p", { text: (surface.evidence || []).join(" · ") || "No extra evidence" }),
      ]),
    ]));
  }
  const candidate = node("article", { className: "panel" }, [
    node("p", { className: "eyebrow", text: "DISABLED CANDIDATE" }),
    node("h3", { text: report.candidate_adapter.name }),
    node("p", { className: "dialog-note", text: "Forge output is intentionally disabled until a user reviews, tests, pins, and signs the adapter." }),
    node("pre", { className: "json-block", text: JSON.stringify(report.candidate_adapter, null, 2) }),
  ]);
  root.className = "forge-report";
  root.append(surfaces, candidate);
}

async function loadGrants() {
  const payload = await api("/api/v1/grants");
  state.grants = payload.grants || [];
  renderGrants();
}

function renderGrants() {
  const root = clear($("#grant-list"));
  if (!state.grants.length) {
    root.append(empty("No signed grants exist. AAP creates them only after an explicit action is approved."));
    return;
  }
  for (const grant of state.grants) {
    root.append(node("article", { className: "grant-card" }, [
      node("div", { className: "grant-head" }, [
        node("div", {}, [
          node("h3", { text: grant.capability_ids.join(", ") }),
          node("p", { text: `${truncate(grant.subject_agent_id, 28)} → ${truncate(grant.audience_agent_id, 28)}` }),
        ]),
      ]),
      node("div", {}, [
        node("strong", { text: grant.reason || "No reason supplied" }),
        node("p", { text: `Expires ${formatDate(grant.expires_at)}` }),
      ]),
      node("div", {}, [
        node("strong", { text: `${grant.used_invocations}/${grant.max_invocations}` }),
        node("p", { text: "invocations" }),
      ]),
      node("div", { className: "grant-state" }, [
        statusBadge(grant.state),
        ...(grant.state === "active" ? [actionButton("Revoke", () => revokeGrant(grant), "danger")] : []),
      ]),
    ]));
  }
}

async function revokeGrant(grant) {
  await api(`/api/v1/grants/${encodeURIComponent(grant.id)}/revoke`, { method: "POST" });
  toast(`Grant ${truncate(grant.id, 16)} revoked`, "success");
  await loadGrants();
}

async function loadPlugins() {
  const payload = await api("/api/v1/plugins");
  state.plugins = payload.plugins || [];
  renderPlugins();
}

function renderPlugins() {
  const root = clear($("#plugin-grid"));
  if (!state.plugins.length) {
    root.append(empty("No Agent Plugin packages were found in the configured plugin directory."));
    return;
  }
  for (const plugin of state.plugins) {
    const capabilities = plugin.adapter_manifest?.capabilities || [];
    root.append(node("article", { className: "entity-card" }, [
      node("div", { className: "entity-top" }, [
        node("div", { className: "entity-title" }, [
          node("span", { className: "app-icon", text: iconFor(plugin.name) }),
          node("div", {}, [node("h3", { text: plugin.name }), node("p", { text: `${plugin.id} · ${plugin.version || "unversioned"}` })]),
        ]),
        statusBadge(plugin.valid ? "valid" : "invalid"),
      ]),
      node("p", { className: "dialog-note", text: plugin.description || "No description" }),
      node("div", { className: "entity-meta" }, [
        metaCell("Skills", plugin.skills.length),
        metaCell("MCP servers", plugin.mcp_servers.length),
        metaCell("AAP adapter", plugin.adapter_manifest?.id || "none"),
        metaCell("Capabilities", capabilities.length),
      ]),
      node("div", { className: "capabilities" }, [
        ...(plugin.skills || []).map((skill) => actionButton(`skill:${skill.name}`, () => openSkill(plugin, skill), "cap-chip")),
        ...capabilities.map((capability) => node("span", { className: "cap-chip", text: capability.id })),
      ]),
      ...((plugin.errors || []).length ? [node("pre", { className: "json-block", text: plugin.errors.join("\n") })] : []),
      ...((plugin.warnings || []).length ? [node("pre", { className: "json-block warning-block", text: plugin.warnings.join("\n") })] : []),
    ]));
  }
}


async function openSkill(plugin, skill) {
  const payload = await api(`/api/v1/plugins/${encodeURIComponent(plugin.id)}/skills/${encodeURIComponent(skill.name)}`);
  $("#skill-dialog-title").textContent = `${plugin.name} · ${skill.name}`;
  $("#skill-dialog-description").textContent = skill.description || "No description";
  $("#skill-dialog-body").textContent = payload.instructions || "";
  $("#skill-dialog").showModal();
}

async function scanPlugins() {
  const payload = await api("/api/v1/plugins/scan", { method: "POST" });
  state.plugins = payload.plugins || [];
  renderPlugins();
  toast(`Scanned ${state.plugins.length} integration package${state.plugins.length === 1 ? "" : "s"}`, "success");
}

async function loadAudit() {
  const payload = await api("/api/v1/audit?limit=300");
  state.audit = payload.events || [];
  renderAudit();
}

function renderAudit() {
  const root = clear($("#audit-table"));
  root.append(node("div", { className: "table-row header" }, [
    node("span", { text: "Event" }),
    node("span", { text: "Seq" }),
    node("span", { text: "Target" }),
    node("span", { text: "Actor" }),
    node("span", { text: "Timestamp" }),
  ]));
  if (!state.audit.length) {
    root.append(empty("No audit events have been written."));
    return;
  }
  for (const event of state.audit) {
    root.append(node("div", { className: "table-row" }, [
      node("div", { className: "table-main" }, [node("span", { className: "app-icon", text: "✓" }), node("strong", { text: event.action })]),
      node("span", { text: event.sequence ?? "—" }),
      node("span", { className: "truncate", text: event.target, title: event.target }),
      node("span", { text: event.actor }),
      node("span", { text: formatDate(event.timestamp) }),
    ]));
  }
}

async function verifyAudit() {
  const result = await api("/api/v1/audit/verify");
  const root = clear($("#audit-verification"));
  const ok = Boolean(result.valid);
  root.append(node("div", { className: `verification${ok ? "" : " bad"}`, text: ok
    ? `Hash chain and signatures verified across ${result.events ?? result.count ?? state.audit.length} event(s).`
    : `Audit verification failed: ${result.error || result.reason || "unknown integrity error"}` }));
  toast(ok ? "Audit ledger verified" : "Audit ledger verification failed", ok ? "success" : "error");
}

async function refreshView(view = state.activeView) {
  await loadCore();
  switch (view) {
    case "overview":
      renderOverview();
      break;
    case "applications":
      await loadProcesses();
      renderBindings();
      break;
    case "swarm":
      renderAgents();
      break;
    case "workflows":
      renderWorkflows();
      break;
    case "forge":
      break;
    case "grants":
      await loadGrants();
      break;
    case "plugins":
      await loadPlugins();
      break;
    case "audit":
      await loadAudit();
      break;
    default:
      break;
  }
}

function wireEvents() {
  $("#nav").addEventListener("click", (event) => {
    const button = event.target.closest("[data-view]");
    if (button) goTo(button.dataset.view);
  });
  $$('[data-goto]').forEach((button) => button.addEventListener("click", () => goTo(button.dataset.goto)));
  $("#refresh-button").addEventListener("click", () => refreshView().catch((error) => toast(error.message, "error")));
  $("#process-refresh").addEventListener("click", () => loadProcesses().catch((error) => toast(error.message, "error")));
  $("#process-search").addEventListener("keydown", (event) => {
    if (event.key === "Enter") loadProcesses().catch((error) => toast(error.message, "error"));
  });
  $("#forge-run").addEventListener("click", () => runForge().catch((error) => toast(error.message, "error")));
  $("#create-swarm-button").addEventListener("click", showSwarmDialog);
  $("#hero-create-swarm").addEventListener("click", showSwarmDialog);
  $("#swarm-form").addEventListener("submit", (event) => createSwarm(event).catch((error) => toast(error.message, "error")));
  $("#plugin-scan").addEventListener("click", () => scanPlugins().catch((error) => toast(error.message, "error")));
  $("#verify-audit").addEventListener("click", () => verifyAudit().catch((error) => toast(error.message, "error")));
}

async function boot() {
  wireEvents();
  try {
    await initializeSession();
    await refreshView("overview");
  } catch (error) {
    toast(`AAP failed to initialize: ${error.message}`, "error");
    $("#a2a-pill").textContent = "Control plane unavailable";
    $("#a2a-pill").className = "pill bad";
  }
}

document.addEventListener("DOMContentLoaded", boot);
