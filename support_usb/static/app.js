"use strict";
const $ = (id) => document.getElementById(id);
let token = sessionStorage.getItem("support-usb-token") || "";
let selected = null, snapshot = { devices: [], jobs: [], catalog: [], audit: [], hermes: {} }, scanned = null;
const pendingHermes = new Set();
const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has("token")) { token = fragment.get("token"); sessionStorage.setItem("support-usb-token", token); history.replaceState(null, "", location.pathname); }
function element(tag, text, className) { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (className) e.className = className; return e; }
function externalLink(text, url) {
  const link = element("a", text);
  link.href = url; link.target = "_blank"; link.rel = "noopener noreferrer";
  return link;
}
function message(text, error = false) { $("message").textContent = text; $("message").className = error ? "error" : ""; $("message").hidden = false; }
async function api(path, body) {
  const response = await fetch("/api/" + path, { method: body === undefined ? "GET" : "POST", headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Check the entered values.");
  return data;
}
const current = () => snapshot.devices.find(d => d.id === selected);
function selectDevice(id) { selected = id; $("output-title").textContent = "Diagnostic output"; $("output").textContent = "Select a diagnostic. Results will appear here."; $("plan").hidden = true; $("command").value = ""; }
function render() {
  const device = current();
  $("devices").replaceChildren();
  if (!snapshot.devices.length) $("devices").append(element("p", "No computers paired. Start a support session on your target, then choose Pair a computer.", "empty"));
  for (const d of snapshot.devices) {
    const b = element("button", undefined, "device" + (d.id === selected ? " selected" : ""));
    b.append(element("strong", d.label), element("span", d.host + " · " + d.platform), element("span", d.active ? "● Session active" : "Session ended", d.active ? "active" : ""));
    b.onclick = () => { selectDevice(d.id); render(); }; $("devices").append(b);
  }
  $("target-name").textContent = device?.label || "Choose a computer";
  $("target-status").textContent = device ? device.host + " · " + device.platform : "Pairing stays under your control";
  $("connection-label").textContent = device?.active ? "Paired · key pinned" : "No active session";
  $("work-title").textContent = device?.label || "Ready when you are";
  $("session-detail").textContent = device ? (device.active ? (device.mode === "delegated" ? "Timed AI control enabled" : device.mode === "assisted" ? "Approved repairs enabled" : "Diagnostics only") + " · expires " + new Date(device.expires * 1000).toLocaleTimeString() : "This session has ended. Pair again to restore access.") : "Pair a computer to run diagnostics and request repairs.";
  const hermesEligible = device?.active && device.platform === "linux" &&
    device.transport === "ssh" && device.mode !== "diagnostics";
  const hermesUrl = hermesEligible && snapshot.hermes[device.id];
  $("open-hermes").hidden = !hermesEligible || Boolean(hermesUrl);
  $("open-hermes").disabled = pendingHermes.has(selected);
  $("open-hermes").textContent = pendingHermes.has(selected) ? "Connecting…" : "Open Hermes";
  $("hermes-link").hidden = !hermesUrl;
  if (hermesUrl) $("hermes-link").href = hermesUrl;
  else $("hermes-link").removeAttribute("href");
  $("close-hermes").hidden = !hermesUrl;
  $("close-hermes").disabled = pendingHermes.has(selected);
  $("revoke").disabled = !device?.active;
  $("reconnect-open").disabled = !device?.active;
  $("command").disabled = $("propose").disabled = !device?.active || device.mode === "diagnostics";
  document.querySelectorAll("[data-diagnostic]").forEach(b => {
    const linux = device?.platform === "linux";
    const name = b.dataset.diagnostic;
    if (name === "hermes") b.hidden = !linux || device?.transport !== "ssh";
    b.disabled = !device?.active || b.hidden || (name === "installer" && !linux);
  });
  $("jobs").replaceChildren();
  for (const job of snapshot.jobs.filter(j => j.device_id === selected).slice(0, 8)) {
    const box = element("div", undefined, "job"), top = element("header");
    const pending = job.status === "pending" && job.expires * 1000 > Date.now() && device?.active;
    top.append(element("strong", pending ? "Waiting for your approval" : job.status === "pending" ? "Request expired" : "Command " + job.status));
    box.append(top, element("pre", job.command), element("small", "Target: " + device.label + " · " + device.host));
    if (pending) {
      const approve = element("button", "Approve and run", "primary");
      approve.onclick = async () => { approve.disabled = true; approve.textContent = "Running…"; try { await api("jobs/" + job.id + "/approve", {digest: job.digest}); await refresh(); } catch (e) { message(e.message, true); await refresh(); } };
      box.append(approve);
    }
    if (job.result) box.append(element("pre", formatResult(job.result)));
    $("jobs").append(box);
  }
  $("catalog").replaceChildren();
  for (const distro of snapshot.catalog) {
    const card = element("article", undefined, "distro");
    card.append(element("div", distro.name[0], "distro-icon"), element("h3", distro.name), element("span", distro.desktop, "muted"), element("p", distro.description));
    card.append(externalLink("Download ↗", distro.url), externalLink("Verify ↗", distro.verify));
    const plan = element("button", "Create a plan"); plan.disabled = !device?.active;
    plan.onclick = async () => {
      const target = selected;
      try {
        const result = await api("devices/" + target + "/plans/" + distro.id, {});
        if (selected !== target) return;
        const panel = $("plan");
        const steps = element("ol");
        for (const step of result.next_steps) steps.append(element("li", step));
        const links = element("div", undefined, "button-row");
        links.append(externalLink("Download installer ↗", result.installer_url),
                     externalLink("Verify installer ↗", distro.verify));
        if (result.guide_url) links.append(externalLink(result.guide_label + " ↗", result.guide_url));
        panel.replaceChildren(element("h2", result.distribution.name + " on " + result.device_label), steps, links);
        panel.hidden = false;
        panel.scrollIntoView({block: "nearest"});
      } catch (e) { message(e.message, true); }
    };
    card.append(plan); $("catalog").append(card);
  }
  $("audit").replaceChildren();
  for (const event of snapshot.audit.slice(0, 12)) { const row = element("div", undefined, "audit-row"); row.append(element("time", new Date(event.at * 1000).toLocaleTimeString()), element("span", event.event.replaceAll("_", " ")), element("small", event.device_id?.slice(0, 8) || "controller")); $("audit").append(row); }
  if (!snapshot.audit.length) $("audit").append(element("p", "Pairing, diagnostics, approvals, and revocations will appear here.", "muted"));
}
function formatResult(r) { return "Exit " + r.exit_code + (r.timed_out ? " · timed out" : "") + (r.truncated ? " · output limited to 64 KiB per stream" : "") + "\n\n" + (r.stdout || "") + (r.stderr ? "\nSTDERR\n" + r.stderr : ""); }
async function refresh() { snapshot = await api("overview"); if (!selected && snapshot.devices.length) selected = snapshot.devices[0].id; render(); }
async function unlock() { await refresh(); const key = await api("controller-key"); $("controller-key").textContent = key.public_key; if ($("login").open) $("login").close(); }
$("login").addEventListener("cancel", e => e.preventDefault());
$("login-form").onsubmit = async e => { e.preventDefault(); token = $("token").value.trim(); try { await unlock(); sessionStorage.setItem("support-usb-token", token); $("token").value = ""; } catch (e) { $("login-error").textContent = e.message; } };
$("lock").onclick = () => { sessionStorage.removeItem("support-usb-token"); token = ""; location.reload(); };
$("refresh").onclick = () => refresh().catch(e => message(e.message, true));
$("pair-open").onclick = () => $("pair-dialog").showModal();
$("pair-close").onclick = () => $("pair-dialog").close();
$("reconnect-open").onclick = () => {
  const device = current();
  const form = $("reconnect-form");
  form.dataset.target = device.id;
  form.elements.host.value = device.host;
  form.elements.local_hostname.value = device.local_hostname || "";
  $("reconnect-target").textContent = device.label + " · " + device.fingerprint;
  $("reconnect-error").textContent = "";
  $("reconnect-dialog").showModal();
  form.elements.host.select();
};
$("reconnect-close").onclick = () => $("reconnect-dialog").close();
$("reconnect-dialog").addEventListener("cancel", e => {
  if ($("reconnect-submit").disabled) e.preventDefault();
});
$("reconnect-form").onsubmit = async e => {
  e.preventDefault();
  const form = e.currentTarget;
  const submit = $("reconnect-submit");
  submit.disabled = true;
  $("reconnect-close").disabled = true;
  $("reconnect-error").textContent = "";
  try {
    const device = await api("devices/" + form.dataset.target + "/reconnect", {
      host: form.elements.host.value.trim(),
      local_hostname: form.elements.local_hostname.value.trim()
    });
    $("reconnect-dialog").close();
    await refresh();
    message("Verified and reconnected " + device.label + " at " + device.host + ".");
  } catch (error) {
    if ($("reconnect-dialog").open) $("reconnect-error").textContent = error.message;
    else message(error.message, true);
  } finally {
    submit.disabled = false;
    $("reconnect-close").disabled = false;
  }
};
$("pair-form").elements.platform.onchange = e => { if (e.target.value === "windows") { $("pair-form").elements.transport.value = "ssh"; $("pair-form").elements.port.value = 22; $("pair-form").elements.username.value = ""; } };
$("load-connection-card").onclick = async () => {
  const button = $("load-connection-card");
  button.disabled = true;
  $("pair-error").textContent = "";
  try {
    let card;
    try {
      card = JSON.parse($("connection-card").value);
    } catch {
      throw new Error("Paste the complete JSON connection card shown on the target.");
    }
    const result = await api("connection-card", card);
    const fields = $("pair-form").elements;
    fields.platform.value = result.platform;
    fields.transport.value = result.transport;
    fields.username.value = result.username;
    fields.mode.value = result.mode;
    fields.port.value = result.port;
    fields.minutes.value = result.minutes;
    fields.local_hostname.value = "";
    fields.host.value = result.addresses[0];
    fields.verified_fingerprint.value = result.fingerprint;
    $("target-addresses").replaceChildren(...result.addresses.map(address => new Option(address, address)));
    scanned = null;
    $("scan-result").textContent = "Choose the reachable IP address, then read the host key and compare the fingerprint.";
    fields.label.focus();
  } catch (error) {
    $("pair-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
$("scan").onclick = async () => {
  const fields = $("pair-form").elements;
  const host = fields.host.value.trim();
  const port = Number(fields.port.value);
  $("scan").disabled = true;
  $("pair-error").textContent = "";
  scanned = null;
  $("scan-result").textContent = "";
  try {
    const result = await api("scan", {host, port});
    scanned = {...result, inputHost: host};
    $("scan-result").textContent = result.fingerprint + "\nCompare the fingerprint with the target before pairing.";
  } catch (error) {
    $("pair-error").textContent = error.message;
  } finally {
    $("scan").disabled = false;
  }
};
$("pair-form").onsubmit = async event => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.target));
  data.port = Number(data.port);
  data.minutes = Number(data.minutes);
  if (!scanned || scanned.inputHost !== data.host.trim() || scanned.port !== data.port) {
    $("pair-error").textContent = "Read the host key for this address and port first.";
    return;
  }
  data.host = scanned.host;
  data.host_key = scanned.host_key;
  try {
    const device = await api("devices", data);
    selected = device.id;
    $("pair-dialog").close();
    await refresh();
    message("Paired " + device.label + ". Run a diagnostic to check the connection.");
  } catch (error) {
    $("pair-error").textContent = error.message;
  }
};
$("copy-key").onclick = async () => { try { await navigator.clipboard.writeText($("controller-key").textContent); message("Public key copied."); } catch { message("Select and copy the public key shown above."); } };
async function changeHermes(close) {
  const target = selected;
  pendingHermes.add(target);
  render();
  try {
    await api("devices/" + target + "/hermes" + (close ? "/close" : ""), {});
    await refresh();
    if (!close && selected === target && !$("hermes-link").hidden) $("hermes-link").focus();
  } catch (error) {
    message(error.message, true);
  } finally {
    pendingHermes.delete(target);
    render();
  }
}
$("open-hermes").onclick = () => changeHermes(false);
$("close-hermes").onclick = () => changeHermes(true);
$("revoke").onclick = async () => { try { await api("devices/" + selected + "/revoke", {}); await refresh(); message("Access revoked in this console. Running commands may finish. Stop the target session to close its SSH listener."); } catch (e) { message(e.message, true); } };
document.querySelectorAll("[data-diagnostic]").forEach(button => button.onclick = async () => { const target = selected; button.disabled = true; $("output-title").textContent = button.textContent; $("output").textContent = "Connecting to the selected computer…"; try { const result = await api("devices/" + target + "/diagnose/" + button.dataset.diagnostic, {}); if (selected === target) $("output").textContent = formatResult(result); await refresh(); } catch (e) { $("output").textContent = e.message; message(e.message, true); } finally { render(); } });
$("command-form").onsubmit = async e => { e.preventDefault(); try { await api("devices/" + selected + "/commands", {command:$("command").value}); $("command").value = ""; await refresh(); message("Request created. Review the target and exact command before approving."); } catch (e) { message(e.message, true); } };
render();
if (token) unlock().catch(() => $("login").showModal()); else $("login").showModal();
setInterval(() => { if (token && !$("login").open && !$("pair-dialog").open) refresh().catch(() => {}); }, 10000);
