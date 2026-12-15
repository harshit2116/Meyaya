"use strict";

let token = "", servers = [], selectedServer = null, requestCursor = null;
let requestVersion = 0, memoryOffset = null, nicknameOffset = null;
let healthLoading = false, healthVersion = 0;
const $ = id => document.getElementById(id);
const notice = message => { $("notice").textContent = message; };
let pageServerId = new URLSearchParams(location.search).get("server");
let selectedServerPanel = new URLSearchParams(location.search).get("panel") || "main";
let commandHistoryCursor = null, commandHistoryVersion = 0;
let voiceSummaryCursor = null, voiceSummaryVersion = 0;
const serverWindows = new Map();
const serverWindowTimers = new Map();
const apiCache = new Map(), apiPending = new Map();
let cacheRevision = 0, lastServerRender = "", overviewScrollY = 0;
function invalidateApiCache() { cacheRevision++; apiCache.clear(); apiPending.clear(); }
function apiTTL(path) {
  if (path === "/api/servers" || path === "/api/overview") return 15000;
  if (/^\/api\/servers\/\d+\/(details|summary)(\?|$)/.test(path)) return 60000;
  if (/^\/api\/servers\/\d+\/(requests|command-history|voice-summaries|commands|insights)(\?|$)/.test(path)) return 10000;
  return 0;
}
async function api(path, options = {}) {
  const method = options.method || "GET", ttl = method === "GET" ? apiTTL(path) : 0;
  const key = `${token}:${path}`, cached = apiCache.get(key);
  if (ttl && cached && cached.expires > Date.now()) return cached.data;
  if (ttl && apiPending.has(key)) return apiPending.get(key);
  const revision = cacheRevision;
  const task = fetchApi(path, options).then(data => {
    if (method !== "GET") invalidateApiCache();
    else if (ttl && revision === cacheRevision) {
      if (apiCache.size >= 128) apiCache.delete(apiCache.keys().next().value);
      apiCache.set(key, {expires: Date.now() + ttl, data});
    }
    return data;
  }).finally(() => { if (apiPending.get(key) === task) apiPending.delete(key); });
  if (ttl) apiPending.set(key, task);
  return task;
}
function saveOverviewSnapshot(data) {
  if (document.body.dataset.localDashboard !== "true") return;
  try { sessionStorage.setItem("meyaya:overview", JSON.stringify({at: Date.now(), data})); } catch (_) {}
}
function restoreOverviewSnapshot() {
  try {
    const snapshot = JSON.parse(sessionStorage.getItem("meyaya:overview"));
    if (snapshot && Date.now() - snapshot.at < 300000 && Array.isArray(snapshot.data?.servers)) {
      applyServerData(snapshot.data);
      $("connection").textContent = "● Showing recent data · updating…";
    }
  } catch (_) {}
}

async function fetchApi(path, options = {}) {
  const session = token;
  const response = await fetch(path, {signal: AbortSignal.timeout(20000), ...options, headers: {"Authorization": `Bearer ${token}`, "Content-Type": "application/json"}});
  if (token !== session) throw new Error("Dashboard locked. Sign in again.");
  if (!response.ok) {
    if (response.status === 401) lock();
    const detail = await response.text();
    throw new Error(response.status === 401 ? "Session expired. Sign in again with uwu owner or your access token." : detail || `Request failed (${response.status}).`);
  }
  const data = await response.json();
  if (token !== session) throw new Error("Dashboard locked. Sign in again.");
  return data;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function memberIdentity(item, nameTag = "strong") {
  const userId = item.user_id === null || item.user_id === undefined ? "" : String(item.user_id);
  const name = typeof item.user_name === "string" && item.user_name.trim()
    ? item.user_name : userId ? `Member ${userId}` : "Unknown member";
  const username = typeof item.user_username === "string" ? item.user_username.trim().replace(/^@/, "") : "";
  const identity = element("div", undefined, "member-identity");
  if (userId) identity.title = `Discord ID: ${userId}`;
  identity.append(element(nameTag, name, "member-display-name"),
    element("span", username ? `@${username}` : "Username unavailable", "member-username"));
  return identity;
}

function metric(label, value) {
  const node = element("div");
  node.append(element("span", label), element("b", String(value)));
  return node;
}

const known = value => value === null || value === undefined ? "Unavailable" : String(value);
const channelTypes = {0: "Text", 2: "Voice", 4: "Category", 5: "Announcements", 10: "Announcement thread", 11: "Thread", 12: "Private thread", 13: "Stage", 15: "Forum", 16: "Media"};

// Aggregate reports share a short-lived, owner-session-only snapshot.
let reportData = null, reportVersion = 0, reportTab = "growth", reportPeriod = 30;
const fmt = n => n == null ? "No data" : n.toLocaleString();
const percentage = (value, total) => total ? (100 * (value || 0) / total).toFixed(1) + "%" : "No data";
const change = n => n > 0 ? "+" + fmt(n) : fmt(n);
const sumField = (rows, key) => rows.reduce((n, row) => n + (row[key] || 0), 0);
function reportPanel(title, note = "") {
  const panel = element("section", undefined, "panel report-panel");
  panel.append(element("h2", title));
  if (note) panel.append(element("p", note, "details"));
  $("report-body").append(panel);
  return panel;
}
function figures(panel, entries) {
  const row = element("div", undefined, "figures");
  for (const [label, value] of entries) row.append(metric(label, fmt(value)));
  panel.append(row);
}
function reportTable(panel, headings, rows) {
  if (!rows.length) { panel.append(element("p", "No matching records.")); return; }
  const wrapper = element("div", undefined, "report-scroll");
  const table = element("table"), head = table.createTHead().insertRow();
  for (const heading of headings) {
    const th = element("th", heading); th.scope = "col"; head.append(th);
  }
  const body = table.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) row.insertCell().append(value instanceof Node ? value : fmt(value));
  }
  wrapper.append(table);
  panel.append(wrapper);
}
function picker(label, options, callback, initial) {
  const select = element("select");
  select.setAttribute("aria-label", label);
  for (const [key, title] of options) select.add(new Option(title, key));
  if (initial != null) select.value = initial;
  select.onchange = () => callback(select.value);
  return select;
}
function growth(data) {
  const rows = data.daily.slice(-reportPeriod);
  const panel = reportPanel("Activity over time", "UTC calendar days, including today. Missing daily records count as zero. Voice sessions spanning midnight count on each active day.");
  const tools = element("div", undefined, "report-tools");
  const fields = [["replies","AI replies"],["commands","Commands"],["sessions","Voice sessions"],
    ["seconds","Voice hours"],["gained","Servers gained"],["lost","Servers removed"],["users","Active users · 7 days"]];
  const plot = element("div", undefined, "chart"), selected = element("p", "", "chart-reading");
  const axis = element("div", undefined, "chart-axis");
  const days = picker("Chart period", [7,30,90].map(d => [d,d + " days"]), n => {
    reportPeriod = Number(n); renderAnalytics();
  }, reportPeriod);
  const field = picker("Chart metric", fields, draw, chartField);
  function draw() {
    chartField = field.value;
    if (chartField === "users" && reportPeriod !== 7) {
      reportPeriod = 7;
      renderAnalytics();
      return;
    }
    days.disabled = chartField === "users";
    days.value = days.disabled ? "7" : String(reportPeriod);
    const series = days.disabled ? data.daily.slice(-7) : rows;
    const values = series.map(row => row[chartField] / (chartField === "seconds" ? 3600 : 1));
    const max = Math.max(1, ...values);
    plot.replaceChildren();
    axis.replaceChildren(element("span", series[0].date),element("span", "Peak " + fmt(+Math.max(...values).toFixed(2))),element("span", series.at(-1).date));
    for (const [i, row] of series.entries()) {
      const bar = element("button");
      const text = row.date + "   ·   " + fmt(+values[i].toFixed(2)) + " " + field.selectedOptions[0].text.split(" ·")[0];
      bar.setAttribute("aria-label", text);
      const fill = element("span");
      fill.style.height = Math.max(1, 100 * values[i] / max) + "%";
      bar.append(fill);
      const show = () => {
        selected.textContent = text;
        plot.querySelector(".chosen")?.classList.remove("chosen");
        bar.classList.add("chosen");
      };
      bar.onfocus = bar.onmouseenter = bar.onclick = show;
      plot.append(bar);
      if (i === series.length - 1) show();
    }
  }
  tools.append(field, days);
  panel.append(tools);
  figures(panel, [["AI replies · " + reportPeriod + "d",sumField(rows,"replies")],["Commands",sumField(rows,"commands")],
    ["Voice sessions",sumField(rows,"sessions")],["Gained / removed",fmt(sumField(rows,"gained")) + " / " + fmt(sumField(rows,"lost"))]]);
  panel.append(selected, plot, axis); draw();
  const audience = reportPanel("Active users", "Distinct Discord users with a direct chat input or completed command. First seen means no earlier activity in the retained seven days.");
  const today = data.daily.at(-1).users;
  figures(audience, [["Today",today],["Last 7 days",data.audience.weekly],
    ["First seen today",today - data.audience.returning],["Returning today",data.audience.returning]]);
  const heat = reportPanel("Peak activity hours", "Direct inputs and commands over the last seven days, in UTC. Choose a cell for its count.");
  const matrix = element("div", undefined, "heatmap"), readout = element("p", "", "chart-reading");
  const peak = Math.max(...data.hours.flat());
  matrix.append(element("span","UTC"));
  for (let h=0; h<24; h++) matrix.append(element("span", h % 3 === 0 ? h : ""));
  data.hours.forEach((hours,i) => {
    const day = ["Mon","Tue","Wed","Thu","Fri","Sat","Sun"][i];
    matrix.append(element("span",day));
    hours.forEach((count,h) => {
      const cell = element("button");
      cell.dataset.level = String(Math.ceil(5 * count / (peak || 1)));
      const label = day + " " + String(h).padStart(2,"0") + ":00 UTC · " + count + " interactions";
      cell.setAttribute("aria-label", label);
      cell.onclick = cell.onfocus = cell.onmouseenter = () => { readout.textContent = label; };
      if (count === peak && !readout.textContent) readout.textContent = peak ? "Peak · " + label : "No recorded activity";
      matrix.append(cell);
    });
  });
  heat.append(readout,matrix);
}
let chartField = "replies";
function dailyReport(data) {
  const day = data.snapshot?.day || data.daily.at(-2), totals = data.snapshot?.totals || data.runtime.totals || {};
  const panel = reportPanel("Daily report · " + day.date, data.snapshot ? "Automatic report generated " + new Date(data.snapshot.generated).toLocaleString() : "Last completed UTC day. Reconstructed from retained data.");
  figures(panel,[["AI replies",day.replies],["Commands",day.commands],["Voice sessions",day.sessions],["Active users",day.users]]);
  const prior = data.daily.at(-3);
  const top = [...data.commands].sort((a,b) => (b.yesterday || 0) - (a.yesterday || 0))[0];
  panel.append(element("p", change(day.replies - prior.replies) + " replies and " + change(day.commands - prior.commands) +
    " commands compared with the day before. " + day.gained + " servers joined and " + day.lost + " left."));
  if (top?.yesterday) panel.append(element("p", "Most used command · /" + top.name + " (" + fmt(top.yesterday) + ")"));
  const activity = rows => sumField(rows,"replies") + sumField(rows,"commands");
  const recent = activity(data.daily.slice(-8,-1)), previous = activity(data.daily.slice(-15,-8));
  panel.append(element("p", "Replies and commands over seven completed days · " + fmt(recent) +
    (previous ? " (" + change(+((recent/previous - 1)*100).toFixed(1)) + "% week over week)" : " · No prior baseline")));
  const reliability = reportPanel("Direct chat outcomes", coverage(data.snapshot ? {runtime:data.snapshot} : data));
  if (totals.yesterday_delivered || totals.yesterday_failed) figures(reliability,[
    ["Delivered",totals.yesterday_delivered || 0],["Technical failures",totals.yesterday_failed || 0],
    ["Delivered after fallback",totals.yesterday_recovered || 0]]);
  else reliability.append(element("p","No direct chat outcomes retained for this day."));
}
function coverage(data) {
  return data.runtime.first ? "Rotating logs from " + new Date(data.runtime.first).toLocaleString() + ". Coverage may be partial." :
    "No runtime logs in this window. Live telemetry requires the hosted dashboard.";
}
function intelligence(data) {
  const {runtime:r, audience:a, voice:v} = data, t = r.totals || {};
  const panel = reportPanel("AI intelligence · 7 days", coverage(data));
  figures(panel, [["Fallback rate",percentage(t.fallback,t.direct)],["Contexts with memory",percentage(t.recall,t.contexts)],
    ["Turns per conversation",a.conversations ? (a.turns/a.conversations).toFixed(2) : null],["Conversations",a.conversations]]);
  panel.append(element("p","Fallback rate covers delivered and technically failed direct turns. Memory counts supplied facts, without judging relevance. A 30-minute gap starts a new conversation per user and channel.", "details"));
  const models = reportPanel("Model performance", "All features. Success counts completed model attempts, independent of Discord delivery.");
  reportTable(models,["Model","Attempts","Success","Median ms","P95 ms","Tokens"],
    [...(r.models || [])].sort((a,b)=>b.attempts-a.attempts).map(m=>[m.name,m.attempts,percentage(m.success,m.attempts),m.p50,m.p95,m.tokens]));
  reportTable(reportPanel("Token usage by feature"),["Feature","Recorded tokens"],Object.entries(r.tokens || {}).sort((a,b)=>b[1]-a[1]));
  const issues = reportPanel("Failed direct chats", "Open a server’s AI chat and select Technical failures to inspect retained messages.");
  reportTable(issues,["Reason","Turns"],Object.entries(r.failures || {}).map(([k,n])=>[k.replaceAll("_"," "),n]));
  const button = element("button","Open failure explorer","quiet");
  button.onclick = () => { $("chat-period").value = "7"; $("operations-guild").value = ""; switchView("operations",false); loadOperations(); window.scrollTo(0,0); };
  issues.append(button);
  figures(reportPanel("Voice stability", "Completed session records from the last seven days. Coverage markers can overlap."),
    [["Sessions",v.sessions],["With reconnects",v.reconnects],["Interrupted",v.interrupted],["Partial coverage",v.partial]]);
}
function commandReport(data) {
  const panel = reportPanel("Command usage", "Totals use UTC days including today. Change compares the current seven days with the previous seven. Users, callback errors and mean timings use up to seven days of retained records. " + coverage(data));
  const tools = element("div",undefined,"report-tools"), table = element("div");
  const input = element("input"); input.type="search"; input.placeholder="Find a command"; input.setAttribute("aria-label",input.placeholder);
  const sort = picker("Sort commands",[["popular","Most used"],["least","Least used"],["rising","Gaining"],["falling","Declining"],["unused","Unused"],["errors","Most errors"],["slow","Slowest"]],draw);
  const period = picker("Command period",[["week","7 days"],["month","30 days"],["quarter","90 days"]],draw);
  function draw() {
    const field = period.value;
    const delta = c => (c.week || 0) - (c.previous || 0);
    const score = c => ({popular:c[field] || 0,least:-(c[field] || 0),rising:delta(c),falling:-delta(c),
      errors:c.errors || 0,slow:c.attempts ? c.ms/c.attempts : 0})[sort.value] || 0;
    const rows = data.commands.filter(c=>c.name.toLowerCase().includes(input.value.trim().toLowerCase().replace(/^\//,"")) &&
      (sort.value !== "unused" || !c[field]) && (!["rising","falling"].includes(sort.value) || score(c)>0));
    rows.sort((a,b)=>score(b)-score(a) || a.name.localeCompare(b.name));
    table.replaceChildren();
    reportTable(table,["Command","Uses","7d change","Users","Errors / calls","Error rate","Mean ms"],
      rows.map(c=>["/"+c.name,c[field] || 0,change(delta(c)),c.users,c.attempts ? c.errors+" / "+c.attempts : null,
        percentage(c.errors,c.attempts),c.attempts ? Math.round(c.ms/c.attempts) : null]));
  }
  input.oninput=draw; tools.append(input,period,sort); panel.append(tools,table); draw();
}
function serverScores(data) {
  const panel = reportPanel("Server engagement", "A 7-day activity estimate. Each day with AI replies or commands earns 8 points, up to 56. Each reply, command or voice session earns 1 more, up to 44. Growing means more replies and commands than the previous week. At risk means a drop of over half from at least 5. Scores of 75 or more take priority as thriving. Zero is inactive.");
  const tools = element("div",undefined,"report-tools"), table = element("div");
  const input = element("input"); input.type="search"; input.placeholder="Search current servers"; input.setAttribute("aria-label",input.placeholder);
  const order = picker("Order servers",[["asc","Lowest first"],["desc","Highest first"]],draw);
  function draw() {
    const rows = servers.filter(s=>!isFormerServer(s) && s.name.toLowerCase().includes(input.value.toLowerCase())).map(s=>{
      const {active=0,previous=0} = data.engagement[s.id] || {};
      const total = (s.week_chats || 0) + (s.week_commands || 0), voice = s.week_voice_sessions || 0;
      const score = Math.min(total + voice,44) + 8*active;
      const status = !score ? "Inactive" : score >= 75 ? "Thriving" : previous && total > previous ? "Growing" :
        previous >= 5 && total < previous/2 ? "At risk" : "Quiet";
      const tips = [];
      if (s.available === false || s.readable_channels === 0) tips.push("Check Discord access");
      if (!s.exempt && s.today_chats >= s.limit) tips.push("Review the shared chat limit");
      if (!s.week_chats) tips.push("Review /serversetup and chat permissions");
      if (!s.autoresponder && score<40) tips.push("Consider automatic replies in an opted-in channel");
      if (status==="At risk") tips.push("Replies and commands fell by over half");
      const link = element("button",s.name,"quiet"); link.onclick=()=>navigateServer(s.id);
      return [link,score,status,active,total,voice,tips.join(" · ") || "No action suggested"];
    });
    table.replaceChildren();
    reportTable(table,["Server","Score","Status","Active days","Replies + commands","Voice sessions","Suggested checks"],
      rows.sort((a,b)=>(a[1]-b[1])*(order.value==="asc"?1:-1)));
  }
  input.oninput=draw; tools.append(input,order); panel.append(tools,table); draw();
}
function renderAnalytics() {
  $("report-body").replaceChildren();
  for (const button of document.querySelectorAll("[data-report]")) button.setAttribute("aria-pressed",String(button.dataset.report===reportTab));
  if (!reportData) return;
  ({growth, daily:dailyReport, ai:intelligence, commands:commandReport, scores:serverScores})[reportTab](reportData);
}
async function loadAnalytics() {
  const version = ++reportVersion;
  $("report-state").textContent = "Loading reports…";
  try {
    const data = await api("/api/analytics");
    if (!token || version !== reportVersion) return;
    reportData = data;
    renderAnalytics();
    $("report-state").textContent = "Updated " + new Date(data.generated).toLocaleString() + " · Cached for up to 90 seconds";
  } catch (error) {
    if (version === reportVersion) $("report-state").textContent = "Report unavailable. " + error.message;
  }
}
for (const button of document.querySelectorAll("[data-report]")) button.onclick=()=>{ reportTab = button.dataset.report; renderAnalytics(); };
$("analytics-refresh").onclick=loadAnalytics;

function inventory(title, entries, ordered = false) {
  const section = element("details", undefined, "directory");
  const summary = element("summary", title);
  const list = element("div", undefined, "inventory-list");
  section.append(summary);
  if (!entries.length) {
    section.append(element("p", "None recorded.", "details"));
    return section;
  }
  const controls = element("div", undefined, "directory-controls");
  const search = element("input");
  search.type = "search";
  search.placeholder = "Search " + title.split(" (")[0].toLowerCase();
  search.setAttribute("aria-label", search.placeholder);
  const order = element("select");
  order.setAttribute("aria-label", "Sort " + title);
  if (ordered) order.add(new Option("Discord order", "position"));
  order.add(new Option("Name (A-Z)", "asc"));
  order.add(new Option("Name (Z-A)", "desc"));
  const count = element("p", "", "details");
  count.setAttribute("role", "status");
  function render() {
    const query = search.value.trim().toLowerCase();
    const rows = entries.filter(row => row.textContent.toLowerCase().includes(query));
    if (order.value !== "position") {
      rows.sort((a,b) => a.textContent.localeCompare(b.textContent, undefined, {numeric:true, sensitivity:"base"}) *
        (order.value === "asc" ? 1 : -1));
    }
    count.textContent = query ? rows.length + " of " + entries.length + " matches" : "";
    list.replaceChildren(...rows);
  }
  order.addEventListener("change", render);
  search.addEventListener("input", render);
  controls.append(search, order);
  section.append(controls, count, list);
  render();
  return section;
}

function renderServerDetails(target, data, server) {
  const profile = element("section", undefined, "panel server-detail-panel");
  const directory = element("section", undefined, "panel server-detail-panel");
  target.replaceChildren(profile, directory);
  profile.append(element("h3", "Server information"));
  if (data.stale) profile.append(element("p", data.snapshot_at ?
    "Saved server snapshot. Live Discord details are unavailable. Permanent records are retained." :
    "Last known information. Discord details are unavailable. Saved records are retained.", "details"));
  if (data.description) profile.append(element("p", data.description, "details"));
  const date = value => {
    const parsed = new Date(value);
    return value && Number.isFinite(parsed.getTime()) ? parsed.toLocaleString() : null;
  };
  const facts = element("div", undefined, "server-facts");
  for (const [label, value] of [
    ["Owner", data.owner_name || server.owner_name], ["Owner username", data.owner_username], ["Owner ID", data.owner_id],
    [data.members_approximate ? "Members (approx.)" : "Total members", data.members ?? server.members],
    ["Online (approx.)", data.online_members], ["Locale", data.locale],
    ["Channels", data.channels?.length], ["Roles", data.roles?.length], ["Vanity invite code", data.vanity_code],
    ["Created", date(data.created_at)], ["Bot joined", date(data.bot_joined_at || server.joined_at)], ["Server ID", server.id]
  ]) facts.append(metric(label, known(value)));
  profile.append(facts);
  const assets = element("div", undefined, "card-actions");
  for (const key of ["icon", "banner", "splash"]) {
    const url = data[key + "_url"];
    if (url && new URL(url).origin === "https://cdn.discordapp.com") {
      const link = element("a", "Open server " + key);
      link.href = url; link.target = "_blank"; link.rel = "noopener noreferrer"; assets.append(link);
    }
  }
  if (assets.childElementCount) profile.append(assets);
  const status = [data.source, data.fetched_at ? "Fetched " + date(data.fetched_at * 1000) : null,
    data.snapshot_at ? "Snapshot saved " + date(data.snapshot_at) : null,
    data.partial ? "Some fields unavailable to the bot" : null,
    data.stale && !data.snapshot_at ? "Showing previous data. Discord refresh failed." : null].filter(Boolean);
  if (status.length) profile.append(element("p", status.join(" · "), "details"));
  directory.append(element("h3", "Server directory"));
  function members(details) {
    const humans = (details.member_preview || []).filter(member => !member.bot).slice(0, 50);
    const rows = humans.map(member => {
      const row = element("article", undefined, "member-row");
      row.append(element("strong", member.name), element("p", "@" + member.username + " · " + member.id, "details"));
      if (member.joined_at) row.append(element("p", "Joined " + new Date(member.joined_at).toLocaleDateString(), "details"));
      if (member.roles?.length) row.append(element("p", "Roles · " + member.roles.join(", "), "details"));
      return row;
    });
    const block = inventory("Members (" + humans.length + " shown · up to 50 · bots excluded)", rows);
    if (details.member_preview_error) block.append(element("p", details.member_preview_error, "details"));
    return block;
  }
  if (data.member_preview_lazy && !data.stale && data.id) {
    const pending = element("details", undefined, "directory");
    const message = element("p", "Loading members…", "details");
    pending.append(element("summary", "Members (up to 50 · bots excluded)"), message);
    let loading = false;
    pending.addEventListener("toggle", async () => {
      if (!pending.open || loading) return;
      loading = true;
      try {
        const details = await api("/api/servers/" + data.id + "/details?members=1");
        if (!pending.isConnected) return;
        const ready = members(details);
        ready.open = pending.open;
        pending.replaceWith(ready);
        if (ready.open) ready.querySelector("summary").focus({preventScroll:true});
      } catch (error) { message.textContent = error.message + " Reopen to retry."; }
      finally { loading = false; }
    });
    directory.append(pending);
  } else directory.append(members(data));
  const channelName = id => (data.channels?.find(c => c.id === id)?.name || "Channel") + " (" + id + ")";
  for (const [label, rows] of [["Channels", data.channels], ["Roles", data.roles]]) {
    if (!rows) {
      directory.append(element("p", label + " unavailable to the bot.", "details"));
      continue;
    }
    const entries = [...rows].sort((a,b) => a.position - b.position).map(row => {
      const item = element("article", undefined, "member-row");
      const fields = label === "Channels"
        ? [channelTypes[row.type] || "Type " + row.type, row.nsfw && "Age restricted",
          row.slowmode && "Slowmode " + row.slowmode + "s", row.category_id && "In " + channelName(row.category_id)]
        : [row.color, row.managed && "Integration-managed", row.mentionable && "Mentionable"];
      item.append(element("strong", row.name), element("p", [row.id,...fields].filter(Boolean).join(" · "), "details"));
      return item;
    });
    directory.append(inventory(label + " (" + rows.length + ")", entries, true));
  }
  for (const [label, values] of [["Bot server permissions", data.bot_permissions], ["Discord features", data.features]]) {
    if (!values) {
      directory.append(element("p", label + " unavailable.", "details"));
      continue;
    }
    directory.append(inventory(label + " (" + values.length + ")",
      values.map(value => element("span", value, "permission-tag"))));
  }
}

function lock() {
  healthVersion++;
  reportVersion++; reportData = null; $("report-body").replaceChildren(); $("report-state").textContent = "";
  for (const id of ["health-summary", "health-services", "health-counts", "health-errors"]) $(id).replaceChildren();
  $("error-id").value = ""; $("error-state").textContent = ""; $("health-state").textContent = "";
  for (const child of serverWindows.values()) if (!child.closed) child.postMessage({type: "meyaya-lock"}, location.origin);
  serverWindows.clear();
  for (const timer of serverWindowTimers.values()) clearTimeout(timer);
  serverWindowTimers.clear();
  $("safety-state").textContent = "";
  $("blacklist-items")?.replaceChildren();
  invalidateApiCache(); lastServerRender = "";
  try { sessionStorage.removeItem("meyaya:overview"); } catch (_) {}
  closeRequests(); token = ""; servers = [];
  $("server-totals").replaceChildren(); $("server-insights").replaceChildren();
  $("former-servers").replaceChildren(); $("attention-items").replaceChildren();
  $("servers").replaceChildren(); $("memory-items").replaceChildren(); $("nickname-items").replaceChildren();
  operationsVersion++; $("chat-report").replaceChildren();
  $("operations-summary").replaceChildren(); $("operations-features").replaceChildren(); $("operations-models").replaceChildren(); $("operations-recent").replaceChildren();
  $("operations-commands").replaceChildren(); $("server-detail-content").replaceChildren(); $("server-controls").replaceChildren(); $("server-usage").replaceChildren(); $("server-heading").replaceChildren();
  $("server-command-usage").replaceChildren();
  voiceSummaryVersion++; voiceSummaryCursor = null;
  $("voice-summary-items").replaceChildren(); $("voice-summary-state").textContent = "";
  $("voice-summary-more").hidden = true;
  $("workspace").hidden = true; $("navigation").hidden = true; $("login").hidden = false;
  $("connection").classList.remove("connected");
  $("connection").textContent = "Locked";
  $("dashboard-header").hidden = false;
  $("refresh").hidden = true;
  delete document.body.dataset.page;
  document.title = "Meyaya · Sign in";
  $("page-title").textContent = "Meyaya";
  $("page-subtitle").textContent = "Private server management and bot activity.";
  toggleMenu(false);
}

function switchView(name, autoLoad = true) {
  document.body.dataset.page = name;
  $("section-label").textContent = ["memories", "nicknames", "blacklist"].includes(name) ? "Members" :
    name === "server" ? "Server" : name === "overview" ? "Owner dashboard" : "Workspace";
  if (name !== "server") voiceSummaryVersion++;
  if (name !== "server") $("dashboard-header").hidden = false;
  $("server-heading").hidden = name !== "server";
  $("copy-server-id").textContent = "Copy server ID";
  $("global-navigation").hidden = name === "server";
  $("server-navigation").hidden = name !== "server";
  if (name !== "server" && pageServerId) { pageServerId = null; history.replaceState(null, "", "/"); }
  $("global-stats").hidden = name !== "overview";
  $("refresh").hidden = name !== "overview";
  toggleMenu(false);
  $("live-stats").hidden = name !== "overview";
  $("overview-scope").hidden = name !== "overview";
  $("metric-scope").hidden = name !== "overview";
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== `view-${name}`;
  for (const button of document.querySelectorAll(".nav")) {
    button.classList.toggle("active", button.dataset.view === name);
    if (button.dataset.view === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  const copy = {
    analytics: ["Analytics", "Usage, growth and reliability across all servers."],
    overview: ["Server overview", "Daily counts reset at 00:00 UTC."],
    server: ["Inside your server.", "Server details, members, and Meyaya settings."],
    operations: ["Response activity", "Track model reliability, latency, token usage, and feature traffic."],
    health: ["System health", "Connections, host resources, AI budgets, and error diagnostics."],
    memories: ["Memory vault", "Search every permanent fact Meyaya currently stores."],
    nicknames: ["Nicknames", "See who Meyaya knows well enough to name."],
    blacklist: ["Chat blacklist", "Review automatic restrictions and restore access when needed."],
  }[name];
  document.title = copy[0] + " · Meyaya";
  $("page-title").textContent = copy[0]; $("page-subtitle").textContent = copy[1];
  if (autoLoad && name === "analytics") loadAnalytics();
  if (autoLoad && name === "memories" && !$("memory-items").children.length) loadMemories(false);
  if (autoLoad && name === "nicknames" && !$("nickname-items").children.length) loadNicknames(false);
  if (autoLoad && name === "operations" && !$("operations-summary").children.length) loadOperations();
  if (autoLoad && name === "health") loadHealth();
  if (autoLoad && name === "blacklist") loadBlacklist();
}

function populateGuildFilters() {
  for (const id of ["memory-guild", "nickname-guild", "operations-guild"]) {
    const select = $(id), selected = select.value;
    select.replaceChildren(new Option("All servers", ""));
    for (const server of servers) select.append(new Option(server.name, server.id));
    if ([...select.options].some(option => option.value === selected)) select.value = selected;
  }
}

function renderHealthErrors(items) {
  const target = $("health-errors"); target.replaceChildren();
  if (!items.length) target.append(element("p", "No matching errors retained.", "details"));
  for (const item of items) {
    const row = element("details", undefined, "operation-row outcome-error");
    row.append(element("summary", `${item.error_id} · ${item.command} · ${item.exception}`));
    const facts = [["Time", new Date(item.timestamp).toLocaleString()], ["Server", item.guild_id ?? "DM / unknown"],
      ["Channel", item.channel_id ?? "Unknown"], ["Invocation", item.invocation ?? "Unknown"],
      ["Stage", item.stage], ["Latency", item.latency_ms == null ? "Not measured" : `${item.latency_ms} ms`],
      ["Provider", item.provider ?? "None recorded"], ["Model", item.model ?? "None recorded"]];
    if (item.request_id) facts.push(["AI request ID", item.request_id]);
    if (item.reason) facts.push(["Reason", item.reason]);
    if (item.diagnosis) {
      facts.push(["Cause", item.diagnosis.cause], ["Next check", item.diagnosis.next_step]);
      if (item.diagnosis.location) facts.push(["Cause location", item.diagnosis.location]);
    }
    if (item.causes?.length) facts.push(["Exception chain", item.causes.map(cause => cause.exception).join(" → ")]);
    for (const [label, value] of facts) row.append(element("p", `${label}: ${value}`, "operation-detail"));
    for (const [stage, value] of Object.entries(item.stages || {})) row.append(element("p", `${stage}: ${value} ms`, "details"));
    for (const frame of item.frames || []) row.append(element("p", `${frame.file}:${frame.line} · ${frame.function}`, "health-frame"));
    target.append(row);
  }
}

async function searchErrors(event) {
  event?.preventDefault();
  const version = ++healthVersion;
  $("error-state").textContent = "Searching…";
  try {
    const id = $("error-id").value.trim().toUpperCase();
    const data = await api(`/api/errors${id ? `?id=${encodeURIComponent(id)}` : ""}`);
    if (version !== healthVersion) return;
    renderHealthErrors(data.items);
    $("error-state").textContent = id ? `${data.items.length} match(es) for ${id}` : "Latest errors from this process";
  } catch (error) { if (version === healthVersion) $("error-state").textContent = error.message; }
}

async function loadHealth() {
  if (healthLoading || !token) return;
  healthLoading = true;
  const version = healthVersion;
  $("health-state").textContent = "Checking health…";
  try {
    const data = await api("/api/health");
    if (version !== healthVersion) return;
    const host = data.host, queue = data.queue;
    const cards = [["AI running", `${queue.active} / ${queue.active_limit}`], ["AI waiting", `${queue.waiting} / ${queue.waiting_limit}`],
      ["RAM (process RSS)", host.rss_mb == null ? "Unavailable" : `${host.rss_mb} / ${host.memory_limit_mb ?? "?"} MB`],
      ["CPU throttled time / interval", host.throttle_percent == null ? "Unavailable" : `${host.throttle_percent}%`],
      ["Scheduler lag", host.wake_lag_ms == null ? "Unavailable" : `${host.wake_lag_ms} ms`],
      ["Connected servers", data.guilds], ["Users observed since startup", `${data.users_seen}${data.users_seen_capped ? "+" : ""}`],
      ["Live voice sessions", queue.voice_active],
      ["Bot CPU (100% per core)", host.cpu_percent == null ? "No sample" : host.cpu_percent + "%"],
      ["Disk used", host.disk_percent == null ? "No sample" : host.disk_percent + "%"],
      ["Disk free", host.disk_free_gb == null ? "No sample" : host.disk_free_gb + " GiB"],
      ...Object.entries(data.jobs || {})];
    $("health-summary").replaceChildren();
    for (const [label, value] of cards) {
      const card = element("article"); card.append(element("span", label), element("strong", String(value))); $("health-summary").append(card);
    }
    $("health-services").replaceChildren();
    const symbols = {healthy: "🟢", degraded: "🟡", unavailable: "🔴", unknown: "⚪", disabled: "⚪"};
    for (const service of [...data.dependencies, ...data.models]) {
      const row = element("article", undefined, `operation-row health-${service.status}`);
      row.append(element("h4", `${symbols[service.status] || "⚪"} ${service.name} · ${service.status}`));
      if (service.model) row.append(element("p", service.model, "details"));
      if (service.latency_ms != null) row.append(element("p", `${service.latency_ms} ms`, "operation-detail"));
      if (service.reason) row.append(element("p", service.reason, "details"));
      if (service.last_observation) row.append(element("p", `Last observed ${new Date(service.last_observation.observed_at * 1000).toLocaleString()}`, "details"));
      if (service.quota) {
        const q = service.quota;
        row.append(element("p", `Daily attempts: ${q.daily_used} / ${q.daily_limit ?? "unlimited"}${q.daily_percent == null ? "" : ` (${q.daily_percent}%)`} · ${q.rpm_limit} RPM`, "operation-detail"));
        row.append(element("p", `Budget source: ${q.source} · reset in ${Math.ceil(q.reset_in_seconds / 60)} min${q.blocked_seconds ? ` · blocked ${q.blocked_seconds}s` : ""}`, "details"));
      }
      $("health-services").append(row);
    }
    $("health-counts").replaceChildren();
    const labels = {gemini_429: "Gemini 429", gemini_503: "Gemini 503", discord_429: "Discord 429", db_errors: "DB errors"};
    for (const [key, count] of Object.entries(data.errors_24h)) $("health-counts").append(element("p", `${labels[key]}: ${count}`));
    if (!$("error-id").value.trim()) renderHealthErrors(data.recent_errors);
    $("health-state").textContent = `Updated ${new Date(data.generated_at).toLocaleTimeString()} · dependency probes cached 30s · models use real outcomes, not test calls · same model routes share one budget · telemetry since ${new Date(data.started_at).toLocaleString()}`;
  } catch (error) { if (version === healthVersion) $("health-state").textContent = error.message; }
  finally { healthLoading = false; }
}

$("health-refresh").addEventListener("click", loadHealth);
$("error-search").addEventListener("submit", searchErrors);
setInterval(() => {
  if (token && !document.hidden && !$("view-health").hidden) loadHealth();
}, 30000);

function renderServerUsage(target, server) {
  target.replaceChildren();
  const totals = $("server-totals");
  totals.replaceChildren();
  const count = value => value == null ? "No data" : value.toLocaleString();
  const duration = value => {
    if (value == null) return "No data";
    const seconds = Math.round(value);
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor(seconds / 60) % 60;
    return hours ? hours + "h " + minutes + "m" : minutes ? minutes + "m " + seconds % 60 + "s" : seconds + "s";
  };
  const today = (server.today_chats ?? 0) + (server.today_bonus_chats ?? 0);
  for (const [label, daily, weekly, panel] of [
    ["AI replies", count(today), count(server.week_chats), "chat"],
    ["Commands", count(server.today_commands), count(server.week_commands), "commands"],
    ["Voice sessions", count(server.today_voice_sessions ?? 0), count(server.week_voice_sessions ?? 0), "voice"],
    ["Voice time", duration(server.today_voice_seconds), duration(server.week_voice_seconds), "voice"]
  ]) {
    const tile = element("button", undefined, "server-stat");
    tile.append(element("span", label + " today"), element("strong", daily), element("span", weekly + " in 7 days"));
    tile.addEventListener("click", () => {
      switchServerPanel(panel);
      window.scrollTo(0, 0);
    });
    totals.append(tile);
  }
  function group(title, entries) {
    const panel = element("section", undefined, "panel server-detail-panel");
    const grid = element("div", undefined, "server-facts");
    for (const [label, value] of entries) grid.append(metric(label, known(value)));
    panel.append(element("h3", title), grid);
    target.append(panel);
    return panel;
  }
  const allowance = group("Chat allowance", [
    ["Shared replies today", server.exempt ? count(server.today_chats) + " · Unlimited" :
      count(server.today_chats) + " / " + count(server.limit)],
    ["Voting bonus used", count(server.today_bonus_chats ?? 0)]
  ]);
  if (!server.exempt && server.limit > 0) {
    const bar = element("progress");
    bar.max = server.limit; bar.value = server.today_chats || 0;
    bar.setAttribute("aria-label", "Daily chat allowance used");
    allowance.append(bar);
  }
  allowance.append(element("p", "Shared allowance resets at 00:00 UTC.", "details"));
  if (server.local) {
    target.append(element("p", "Discord metadata loads on demand. Process counters are available on the hosted dashboard. Settings apply on the updated host within 60 seconds.", "details"));
  } else {
    group("Model performance", [
      ["Attempt success", server.model_requests ? server.model_success_rate + "%" : "No data"],
      ["Failed attempts", server.model_failures],
      ["Average latency", server.model_average_latency_ms == null ? "No data" : count(server.model_average_latency_ms) + " ms"],
      ["Tokens this process", count(server.model_tokens)]
    ]);
    if (!isFormerServer(server)) group("Bot access", [
      ["Readable channels", server.readable_channels], ["Monitored channels", server.monitored_channels ?? 0],
      ["Member timeouts", server.can_timeout == null ? null : server.can_timeout ? "Allowed" : "Not allowed"],
      ["Discord connection", server.available ? "Available" : "Unavailable"]
    ]);
  }
  const voice = group("Voice activity", [
    ["All-time usage", duration(server.total_voice_seconds)],
    ["Voice connection", server.local || isFormerServer(server) ? "Unavailable" : server.voice_active ? "Connected" : "Disconnected"]
  ]);
  voice.append(element("p", "Includes active sessions. Days use UTC. Totals start when tracking began.", "details"));
}

function renderServerHeading(server, details = {}) {
  $("server-heading").replaceChildren(serverIcon({...server, icon_url: details.icon_url || server.icon_url}));
  const status = isFormerServer(server) ? "Removed · Saved records" : server.readOnly ? "Read only" : null;
  $("page-subtitle").textContent = ["Owner · " + (details.owner_name || server.owner_name || "Unavailable"),
    known(details.members ?? server.members) + (details.members_approximate || server.local ? " members (approx.)" : " members"),
    status].filter(Boolean).join("   ·   ");
}

function renderServerControls(target, server) {
    if (target.dataset.guildId === server.id && target.querySelector("form")?.dataset.dirty === "true" && !server.readOnly) return;
    target.dataset.guildId = server.id;
    target.replaceChildren();
    const card = element("form", undefined, "card");
    card.append(element("h3", `Settings for ${server.name}`), element("div", server.id, "id"), element("span", server.exempt ? "✦ Main server - Unlimited" : `${server.today_chats} / ${server.limit} Meyaya replies today`, "badge"));
    const progress = element("progress"); progress.max = Math.max(1, server.limit); progress.value = server.exempt ? 0 : server.today_chats; progress.setAttribute("aria-label", "Daily allowance used"); card.append(progress);
    if (server.today_bonus_chats) card.append(element("p", `${server.today_bonus_chats} personal voting bonus replies used today, in addition to the shared allowance.`, "details"));
    const prefixLabel = element("label", "Command prefix"), prefix = element("input"); prefix.value = server.prefix; prefix.maxLength = 10; prefix.required = true; prefixLabel.append(prefix);
    const limitLabel = element("label", "Daily Meyaya reply allowance (0 disables chat)"), limit = element("input"); limit.type = "number"; limit.min = "0"; limit.max = "10000"; limit.required = true; limit.value = server.limit; limit.disabled = server.exempt; limitLabel.append(limit);
    const toggle = element("label", undefined, "toggle"), auto = element("input"); auto.type = "checkbox"; auto.checked = server.autoresponder; toggle.append(auto, element("span", "Automatic replies enabled"));
    const save = element("button", server.readOnly ? "Read-only AWS console" : "Save changes", "save"); save.disabled = !!server.readOnly; if (server.readOnly) { prefix.disabled = true; limit.disabled = true; auto.disabled = true; } card.append(prefixLabel, limitLabel, element("p", "This allowance applies only to this server and is shared by AI chat, roleplay, and automatic replies. Increasing it does not reset usage. Resets at 00:00 UTC.", "details"), toggle);
    const featureInputs = new Map();
    if (server.features && typeof server.features === "object") {
      const featureSet = element("fieldset", undefined, "server-feature-grid");
      featureSet.append(element("legend", "Enable or disable features"));
      for (const [name, enabled] of Object.entries(server.features).sort(([a],[b]) => a.localeCompare(b))) {
        const label = element("label", undefined, "toggle feature-toggle"), input = element("input");
        input.type = "checkbox"; input.checked = enabled; input.disabled = !!server.readOnly;
        label.append(input, element("span", name)); featureSet.append(label); featureInputs.set(name, input);
      }
      card.append(featureSet, element("p", "Help and server administration stay available. Switches control new commands and conversations; saved profiles, memories, and history are kept. Existing games and voice sessions can finish.", "details"));
    } else card.append(element("p", "Feature switches require the updated AWS bot. Prefix, allowance, and automatic replies remain editable.", "details"));
    if (server.exempt) card.append(element("p", "This is the quota-exempt server. Its chat allowance stays unlimited.", "details"));
    card.append(save);
    card.addEventListener("input", () => { card.dataset.dirty = "true"; });
    card.addEventListener("change", () => { card.dataset.dirty = "true"; });
    const resetSection = element("section", undefined, "usage-reset-section");
    const reset = element("button", "Reset today's chat usage", "quiet"); reset.type = "button";
    reset.disabled = !!server.readOnly || !server.features;
    resetSection.append(element("h4", "Give this server a fresh allowance"),
      element("p", "Resets today's used chat slots to zero. Command counts, chat history, and the daily limit stay unchanged. Disabled features and a zero allowance stay disabled.", "details"), reset);
    reset.addEventListener("click", async () => {
      reset.disabled = true;
      try {
        await api(`/api/servers/${server.id}/reset-usage`, {method:"POST", body:JSON.stringify({confirm:true})});
        notice(`Reset today's chat usage for ${server.name}. The saved daily allowance is available again.`);
        await refresh();
      } catch (error) { notice(error.message); }
      finally { reset.disabled = !!server.readOnly; }
    });
    card.append(resetSection);
    const review = element("button", "View AI chat log", "quiet save"); review.type = "button";
    review.addEventListener("click", () => switchServerPanel("chat")); card.append(review);
    const shortcuts = element("div", undefined, "card-actions");
    const memories = element("button", "Memories", "quiet"); memories.type = "button";
    memories.addEventListener("click", () => { $("memory-guild").value = server.id; switchView("memories", false); loadMemories(false); });
    const nicknames = element("button", "Nicknames", "quiet"); nicknames.type = "button";
    nicknames.addEventListener("click", () => { $("nickname-guild").value = server.id; switchView("nicknames", false); loadNicknames(false); });
    shortcuts.append(memories, nicknames); card.append(shortcuts);
    card.addEventListener("submit", async event => { event.preventDefault(); save.disabled = true; try { await api(`/api/servers/${server.id}`, {method: "PATCH", body: JSON.stringify({prefix: prefix.value, autoresponder: auto.checked, limit: Number(limit.value), ...(featureInputs.size ? {features: Object.fromEntries([...featureInputs].map(([name, input]) => [name, input.checked]))} : {})})}); card.dataset.dirty = "false"; notice(`Saved settings for ${server.name}.`); await refresh(); } catch (error) { notice(error.message); } finally { save.disabled = !!server.readOnly; } });
    target.append(card);
}

function serverIcon(server, className = "server-icon") {
  const frame = element("div", server.name?.slice(0, 2).toUpperCase() || "M", className);
  if (server.icon_url && new URL(server.icon_url).origin === "https://cdn.discordapp.com") {
    const img = element("img"); img.src = server.icon_url; img.alt = `${server.name} icon`;
    img.loading = "lazy"; img.referrerPolicy = "no-referrer";
    img.addEventListener("error", () => { frame.replaceChildren(document.createTextNode(server.name?.slice(0, 2).toUpperCase() || "M")); }, {once: true});
    frame.replaceChildren(img);
  }
  return frame;
}

async function openServerWindow(server) {
  const previous = serverWindows.get(server.id);
  if (previous && !previous.closed) { previous.focus(); return; }
  const child = window.open(`/?server=${server.id}`, `meyaya-server-${server.id}`, "popup,width=1240,height=900");
  if (!child) { await showWindowFallback(server); return; }
  serverWindows.set(server.id, child);
  serverWindowTimers.set(server.id, setTimeout(() => {
    serverWindowTimers.delete(server.id);
    if (token) showWindowFallback(server).catch(error => notice(error.message));
  }, 3000));
  try {
    const url = document.body.dataset.localDashboard === "true" ? `/?server=${server.id}` : (await api("/api/window", {method: "POST", body: JSON.stringify({guild_id: server.id})})).url;
    const destination = new URL(url, location.origin);
    if (destination.origin !== location.origin) throw new Error("Invalid server window destination.");
    if (!child.closed && token && document.body.dataset.localDashboard !== "true") child.location.replace(destination.href);
  } catch (error) {
    clearTimeout(serverWindowTimers.get(server.id)); serverWindowTimers.delete(server.id);
    child.close(); serverWindows.delete(server.id); notice(error.message);
  }
}

async function showWindowFallback(server) {
  const url = document.body.dataset.localDashboard === "true" ? `/?server=${server.id}` : (await api("/api/window", {method: "POST", body: JSON.stringify({guild_id: server.id})})).url;
  const destination = new URL(url, location.origin);
  if (destination.origin !== location.origin || !token) return;
  const link = element("a", "Open server details in a new tab ↗");
  link.href = destination.href; link.target = "_blank"; link.rel = "noopener noreferrer";
  $("notice").replaceChildren(document.createTextNode("If your browser didn't open the window, "), link);
}

const isFormerServer = server => server.membership === "removed" || (server.local && server.available === false);

function renderServers() {
  const query = $("search").value.trim().toLowerCase();
  const today = s => (s.today_chats ?? 0) + (s.today_bonus_chats ?? 0) + (s.today_commands ?? 0) + (s.today_voice_sessions ?? 0);
  const filter = $("server-filter").value;
  const visible = servers.filter(server => `${server.name} ${server.id} ${server.owner_name || ""}`.toLowerCase().includes(query))
    .filter(server => filter === "all" || (filter === "active" && today(server) > 0) ||
      (filter === "quiet" && server.week_chats === 0) ||
      (filter === "voice" && server.week_voice_sessions > 0) ||
      (filter === "quota" && !isFormerServer(server) && !server.exempt && server.today_chats >= server.limit) ||
      (filter === "unavailable" && (isFormerServer(server) || server.available === false)));
  const sort = $("server-sort").value || "joined";
  const joinedMs = server => {
    const parsed = Date.parse(server.joined_at || "");
    return Number.isFinite(parsed) ? parsed : null;
  };
  visible.sort((a, b) => {
    if (sort === "joined") {
      const aj = joinedMs(a), bj = joinedMs(b);
      if (aj !== bj) return (bj ?? -Infinity) - (aj ?? -Infinity);
      return a.name.localeCompare(b.name);
    }
    if (sort === "joined_oldest") {
      const aj = joinedMs(a), bj = joinedMs(b);
      if (aj !== bj) return (aj ?? Infinity) - (bj ?? Infinity);
      return a.name.localeCompare(b.name);
    }
    if (sort === "name_desc") return b.name.localeCompare(a.name);
    if (sort === "name") return a.name.localeCompare(b.name);
    const score = server => sort === "activity" ? today(server) :
      sort === "chats" ? (server.week_chats ?? -1) :
      sort === "voice" ? (server.week_voice_sessions ?? -1) :
      sort === "week_activity" ? ((server.week_chats ?? 0) + (server.week_voice_sessions ?? 0) + (server.week_commands ?? 0)) :
      sort === "members" ? (server.members ?? -1) : 0;
    return score(b) - score(a) || a.name.localeCompare(b.name);
  });
  const signature = `${sort}:${JSON.stringify(visible)}`;
  if (signature === lastServerRender && $("servers").children.length + $("former-servers").children.length) return;
  lastServerRender = signature;
  const current = visible.filter(server => !isFormerServer(server));
  const former = visible.filter(isFormerServer);
  const focusedServer = document.activeElement?.dataset.server;
  $("servers").replaceChildren(); $("former-servers").replaceChildren();
  $("empty").hidden = current.length > 0; $("former-empty").hidden = former.length > 0;
  $("current-server-count").textContent = current.length;
  $("former-server-count").textContent = former.length;
  for (const server of visible) {
    const card = element("button", undefined, "server-tile"); card.type = "button";
    card.dataset.tint = String(Number(server.id.slice(-3)) % 5);
    const icon = serverIcon(server), owner = element("p", `Owner · ${server.owner_name || (isFormerServer(server) ? "Not previously recorded" : "Loading…")}`, "server-owner");
    card.dataset.server = server.id;
    const identity = element("div", undefined, "tile-identity");
    const title = element("h3", server.name);
    title.title = server.name;
    identity.append(title, owner, element("span", server.id, "id"));
    const activity = element("div", undefined, "server-tile-activity");
    activity.append(element("span", "Activity"), element("span", "Today"), element("span", "7 days"));
    const count = value => value == null ? "N/A" : value.toLocaleString();
    for (const [label, daily, weekly] of [
      ["AI chats", (server.today_chats ?? 0) + (server.today_bonus_chats ?? 0), server.week_chats],
      ["Voice sessions", server.today_voice_sessions ?? 0, server.week_voice_sessions ?? 0],
      ["Commands", server.today_commands, server.week_commands],
    ]) {
      const cell = element("span", label);
      const glyph = document.querySelector("#global-stats article:nth-child(" +
        (label === "AI chats" ? 2 : label === "Commands" ? 3 : 4) + ") svg").cloneNode(true);
      cell.prepend(glyph);
      activity.append(cell, element("b", count(daily)), element("b", count(weekly)));
    }
    const footer = element("div", undefined, "tile-footer");
    const joined = Date.parse(server.joined_at || "");
    const date = Number.isFinite(joined) ? new Date(joined).toLocaleDateString(undefined,
      {year: "numeric", month: "short", day: "numeric"}) : "Unknown";
    footer.append(element("span", "Joined " + date));
    if (isFormerServer(server)) footer.append(element("span", "Saved records", "tile-flag"));
    else if (server.available === false) footer.append(element("span", "Unavailable", "tile-flag"));
    else if (!server.exempt && server.today_chats >= server.limit) footer.append(element("span", "Limit reached", "tile-flag"));
    else if (server.week_chats === 0) {
      const tag = element("span", "No AI in 7d", "tile-flag");
      tag.title = "Check /serversetup to enable AI chat";
      footer.append(tag);
    }
    card.append(icon, identity, activity, footer, element("span", "↗", "tile-link"));
    card.setAttribute("aria-label", "View " + server.name + ", " + server.id);
    card.addEventListener("click", () => navigateServer(server.id)); $(isFormerServer(server) ? "former-servers" : "servers").append(card);
    if (card.dataset.server === focusedServer) card.focus({preventScroll: true});
    if (!server.owner_name && !isFormerServer(server)) api(`/api/servers/${server.id}/summary`).then(data => {
      if (!card.isConnected || !token) return;
      server.owner_name = data.owner_name; server.icon_url = data.icon_url || server.icon_url;
      owner.textContent = `Owner · ${data.owner_name || "Unavailable"}`;
      icon.replaceWith(serverIcon(server));
    }).catch(() => { if (card.isConnected) owner.textContent = `Owner · ${server.owner_name || "Temporarily unavailable"}`; });
  }
}

async function showServer(guildId) {
  switchView("server", false); $("global-stats").hidden = true;
  const server = servers.find(item => item.id === guildId);
  if (!server) {
    switchView("overview");
    notice("Server not found or no longer available to Meyaya.");
    return;
  }
  $("page-title").textContent = server.name;
  $("server-detail-content").replaceChildren();
  $("server-state").textContent = "";
  renderServerHeading(server);
  renderServerUsage($("server-usage"), server);
  renderServerControls($("server-controls"), server);
  $("sidebar-server-name").textContent = server.name;
  switchServerPanel(selectedServerPanel, false);
}

async function loadServerBasics(guildId) {
  const server = servers.find(item => item.id === guildId);
  if (!server) return;
  $("server-state").textContent = "Loading server details…";
  try {
    const data = await api(`/api/servers/${guildId}/details`);
    if (!token || pageServerId !== guildId || !servers.includes(server)) return;
    renderServerDetails($("server-detail-content"), data, server);
    renderServerHeading(server, data);
    $("server-state").textContent = "";
  } catch (error) { if (pageServerId === guildId) $("server-state").textContent = error.message; }
}

async function loadServerCommands(guildId) {
  const target = $("server-command-usage"); target.dataset.guildId = guildId;
  target.replaceChildren(element("h3", "Command usage"), element("p", "Loading command counts…", "details"));
  try {
    const data = await api(`/api/servers/${guildId}/commands`);
    if (!token || target.dataset.guildId !== guildId) return;
    target.replaceChildren(element("h3", "Command usage"), element("p", data.scope, "details"));
    if (data.unclassified_total) target.append(element("p", `${data.unclassified_total.toLocaleString()} earlier completions have no recorded command name.`, "details"));
    if (!data.items.length) { target.append(element("p", "No named command usage recorded yet.", "details")); return; }
    const table = element("table", undefined, "command-usage-table"), heading = element("tr"), head = element("thead"), body = element("tbody");
    for (const label of ["Command", "Today", "Last 7 days", "Total recorded"]) { const cell = element("th", label); cell.scope = "col"; heading.append(cell); }
    head.append(heading);
    const order = element("select");
    order.setAttribute("aria-label", "Sort command usage");
    for (const [key, label] of [["today","Most used today"],["week","Most used in 7 days"],["total","Most used overall"],["command","Command name"]]) {
      order.add(new Option(label, key));
    }
    target.append(order);
    function drawRows() {
      body.replaceChildren();
      const key = order.value;
      const sorted = [...data.items].sort((a,b) => (key === "command" ? 0 : b[key] - a[key]) || a.command.localeCompare(b.command));
      for (const item of sorted) {
        const row = element("tr"); row.append(element("td", item.command));
        for (const field of ["today", "week", "total"]) row.append(element("td", Number(item[field]).toLocaleString()));
        body.append(row);
      }
    }
    order.addEventListener("change", drawRows);
    drawRows();
    table.append(head, body); const scroll = element("div", undefined, "command-usage-scroll"); scroll.append(table); target.append(scroll);
  } catch (error) { if (token && target.dataset.guildId === guildId) target.replaceChildren(element("h3", "Command usage"), element("p", error.message, "details")); }
}

async function refresh() {
  const data = await api("/api/servers");
  saveOverviewSnapshot(data);
  applyServerData(data);
}
function applyServerData(data) {
  servers = data.servers;
  $("chat-kind").querySelector('[value="mention"]').disabled = data.mode === "local";
  servers.forEach(server => { server.readOnly = isFormerServer(server) || (data.mode === "remote" && !data.can_edit); });
  $("connection").classList.toggle("connected", !!data.ready || data.mode === "remote");
  $("connection").textContent = data.mode === "remote" ? `● Live AWS bot · ${data.can_edit ? "editing enabled" : "read-only"}` : data.mode === "local" ? "● Local dashboard · cloud database" : data.ready ? "● Connected" : "Connecting to Discord";
  $("total").textContent = servers.filter(server => !isFormerServer(server)).length; $("chats").textContent = servers.reduce((n, server) => n + server.today_chats + (server.today_bonus_chats ?? 0), 0); $("commands").textContent = servers.reduce((n, server) => n + server.today_commands, 0);
  populateGuildFilters();
  if (!pageServerId) { renderServers(); loadOverviewInsights(); }
  if (pageServerId) {
    for (const id of ["memory-guild", "nickname-guild", "operations-guild"]) $(id).value = pageServerId;
    showServer(pageServerId);
  }
}

function closeRequests() {
  requestVersion++; selectedServer = null; requestCursor = null; $("request-panel").hidden = true;
  delete $("search-chats").dataset.applied;
  $("chat-query").value = ""; $("chat-kind").value = "all";
  $("request-items").replaceChildren(); $("request-state").textContent = ""; $("request-more").hidden = true;
}

async function loadRequests(older) {
  if (!selectedServer || !token) return;
  const version = ++requestVersion, guildId = selectedServer.id;
  if (!older) {
    requestCursor = null;
    $("request-more").hidden = true;
    $("request-items").replaceChildren();
  }
  $("request-state").textContent = "Loading"; $("request-more").disabled = true;
  try {
    const params = new URLSearchParams({kind: $("chat-kind").value});
    if (!older) $("search-chats").dataset.applied = $("chat-query").value.trim();
    if ($("search-chats").dataset.applied) params.set("q", $("search-chats").dataset.applied);
    if (older && requestCursor) params.set("before", requestCursor);
    const query = `?${params}`;
    const data = await api(`/api/servers/${guildId}/requests${query}`);
    if (version !== requestVersion || selectedServer?.id !== guildId) return;

    for (const item of data.items) {
      const entry = element("article", undefined, "discord-exchange");
      const sentAt = item.created_at ? new Date(item.created_at) : null;
      const validSent = sentAt && !Number.isNaN(sentAt.getTime()) ? sentAt : null;
      const replyAt = validSent
        ? new Date(validSent.getTime() + (typeof item.latency_ms === "number" ? Math.max(0, item.latency_ms) : 0))
        : null;
      const user = discordMessage(item.user_name, item.content, false, validSent);
      const userHeading = user.querySelector(".discord-message-heading");
      userHeading.replaceChildren(memberIdentity(item));
      if (item.kind === "auto_chat") userHeading.append(element("span", "Automatic reply", "conversation-type auto-reply"));
      if (validSent) userHeading.append(messageTime(validSent));
      const reply = discordMessage("Meyaya", item.response ?? "Reply not recorded.", true, replyAt);
      const avatar = element("span", (item.user_name || "?").slice(0, 2).toUpperCase(), "chat-avatar");
      if (item.avatar_url?.startsWith("https://cdn.discordapp.com/")) {
        const img = element("img");
        img.alt = ""; img.referrerPolicy = "no-referrer"; img.loading = "lazy"; img.src = item.avatar_url;
        img.onerror = () => avatar.replaceChildren((item.user_name || "?").slice(0, 2));
        avatar.replaceChildren(img);
      }
      userHeading.prepend(avatar);
      const botAvatar = element("img", undefined, "chat-avatar");
      botAvatar.alt = ""; botAvatar.src = "/meyaya-avatar.jpg";
      reply.querySelector(".discord-message-heading").prepend(botAvatar);
      const info = element("details", undefined, "chat-info");
      info.append(element("summary", (item.outcome || "Unknown outcome").replaceAll("_", " ") +
        (item.latency_ms == null ? "" : " · " + (item.latency_ms / 1000).toFixed(2) + "s")));
      info.append(element("p", ["Message " + item.id, item.turn_id && "Turn " + item.turn_id,
        item.outgoing_id && "Discord reply " + item.outgoing_id, "Channel " + item.channel_id].filter(Boolean).join(" · "), "details"));
      entry.append(user, reply, info);
      if (item.url?.startsWith("https://discord.com/channels/" + guildId + "/")) {
        const link = element("a", "Open in Discord ↗");
        link.href = item.url; link.rel = "noopener noreferrer"; link.target = "_blank"; entry.append(link);
      }
      const date = validSent ? validSent.toLocaleDateString() : "Unknown date";
      const group = date + "/" + item.channel_id;
      let block = Array.from($("request-items").children).find(node => node.dataset.group === group);
      if (!block) {
        block = element("section", undefined, "chat-group");
        block.dataset.group = group;
        block.append(element("h3", "#" + (item.channel_name || item.channel_id) + " · " + date));
        $("request-items").append(block);
      }
      block.append(entry);
    }
    requestCursor = data.next_cursor; $("request-more").hidden = !requestCursor;
    $("request-state").textContent = $("request-items").children.length ? document.querySelectorAll("#request-items .discord-exchange").length + " AI chats shown" : "No matching chats in the last seven days.";
  } catch (error) { if (version === requestVersion) $("request-state").textContent = error.message; }
  finally { if (version === requestVersion) $("request-more").disabled = false; }
}

function buildQuery(prefix, guild, query, extra = {}) {
  const params = new URLSearchParams({limit: "50", offset: String(extra.offset || 0)});
  if (guild) params.set("guild_id", guild);
  if (query.trim()) params.set("q", query.trim());
  for (const [key, value] of Object.entries(extra)) if (key !== "offset" && value) params.set(key, value);
  return `${prefix}?${params}`;
}

async function loadMemories(older) {
  const offset = older ? memoryOffset : 0; if (older && offset === null) return;
  $("memory-state").textContent = "Loading memories"; $("memory-more").disabled = true;
  try {
    const data = await api(buildQuery("/api/memories", $("memory-guild").value, $("memory-query").value, {offset, status: $("memory-status").value}));
    if (!older) $("memory-items").replaceChildren();
    for (const item of data.items) {
      const entry = element("article", undefined, "memory-entry");
      const heading = element("div", undefined, "record-heading"); heading.append(element("h3", `${item.user_name} - ${item.relation}`), element("span", item.status, `status ${item.status}`)); entry.append(heading);
      entry.append(element("p", `${item.guild_name} - User ${item.user_id} - Memory #${item.id} - ${item.category}:${item.subject}`, "details"));
      entry.append(element("p", item.value, "record-value"));
      const meta = element("div", undefined, "record-meta"); meta.append(metric("Confidence", `${item.confidence}%`), metric("Lifecycle", item.lifecycle_reason || "unknown"), metric("Updated", item.updated_at ? new Date(item.updated_at).toLocaleString() : "unknown")); entry.append(meta);
      if (item.conflict_value) entry.append(element("p", `Conflicting value: ${item.conflict_value}`, "conflict"));
      if (item.conversation_summary) entry.append(element("details", undefined, "memory-summary"));
      const details = entry.querySelector("details"); if (details) details.append(element("summary", "Conversation summary"), element("p", item.conversation_summary));
      if (item.source_url) { const link = element("a", "Open source message"); link.href = item.source_url; link.target = "_blank"; link.rel = "noopener noreferrer"; entry.append(link); }
      $("memory-items").append(entry);
    }
    memoryOffset = data.next_offset; $("memory-more").hidden = memoryOffset === null;
    $("memory-state").textContent = `${data.total} permanent ${data.total === 1 ? "memory" : "memories"} found`;
  } catch (error) { $("memory-state").textContent = error.message; }
  finally { $("memory-more").disabled = false; }
}

async function loadNicknames(older) {
  const offset = older ? nicknameOffset : 0; if (older && offset === null) return;
  $("nickname-state").textContent = "Loading nicknames"; $("nickname-more").disabled = true;
  try {
    const data = await api(buildQuery("/api/nicknames", $("nickname-guild").value, $("nickname-query").value, {offset}));
    if (!older) $("nickname-items").replaceChildren();
    for (const item of data.items) {
      const card = element("article", undefined, "nickname-card"); card.append(element("span", item.nickname, "nickname"), element("h3", item.user_name), element("p", `${item.guild_name} - ${item.user_id}`, "details"));
      const metrics = element("div", undefined, "record-meta"); metrics.append(metric("Familiarity", item.familiarity), metric("Affection", item.affection), metric("Annoyance", item.annoyance)); card.append(metrics); $("nickname-items").append(card);
    }
    nicknameOffset = data.next_offset; $("nickname-more").hidden = nicknameOffset === null;
    $("nickname-state").textContent = `${data.total} ${data.total === 1 ? "nickname" : "nicknames"} found`;
  } catch (error) { $("nickname-state").textContent = error.message; }
  finally { $("nickname-more").disabled = false; }
}

function renderOperationGroup(target, items) {
  $(target).replaceChildren();
  if (!items.length) { $(target).append(element("p", "No model requests recorded yet.", "details")); return; }
  for (const item of items) {
    const row = element("article", undefined, "operation-row");
    row.append(element("h4", item.name), element("p", `${item.requests} requests - ${item.successes} successful - ${item.failures} failed (${item.error_rate ?? 0}% error rate) - ${item.rate_limited ?? 0} rate-limit hits`, "details"));
    const values = element("div", undefined, "operation-values");
    values.append(element("span", `${item.tokens.toLocaleString()} tokens`), element("span", item.average_latency_ms === null ? "No latency" : `${item.average_latency_ms} ms average`));
    row.append(values); $(target).append(row);
  }
}

function renderCommandTimings(data) {
  $("operations-commands").replaceChildren();
  if (!data?.groups?.length) { $("operations-commands").append(element("p", "No command callbacks recorded yet.", "details")); return; }
  const labels = {database_ms: "DB session", context_ms: "Optional context", quota_ms: "Quota", ai_ms: "AI", discord_metadata_ms: "Discord metadata", asset_fetch_ms: "Asset downloads", render_ms: "Rendering", image_queue_ms: "Image queue", delivery_ms: "Discord API call (includes waits)", loading_cleanup_ms: "Loading cleanup"};
  for (const item of data.groups) {
    const row = element("article", undefined, "operation-row");
    row.append(element("h4", item.command), element("p", `${item.calls} calls · ${item.failures} errors · ${item.cancelled} cancelled · ${item.average_ms} ms average · ${item.p95_ms} ms P95`, "details"));
    const stages = element("div", undefined, "operation-values");
    for (const [key, label] of Object.entries(labels)) if (item.stages[key] !== undefined) stages.append(element("span", `${label}: ${item.stages[key]} ms`));
    row.append(stages); $("operations-commands").append(row);
  }
}

let operationsVersion = 0;
function renderChatReport(report) {
  const panel = $("chat-report");
  panel.replaceChildren();
  if (!report) return;
  const c = report.counters, direct = c.direct || {}, automatic = c.automatic || {};
  const total = counts => Object.values(counts || {}).reduce((sum, value) => sum + value, 0);
  const ratio = (value, count) => count ? (value / count).toFixed(2) : "No data";
  const time = value => value == null ? "No data" : (value / 1000).toFixed(2) + "s";
  const label = key => key.replaceAll("_", " ");
  const date = value => new Date(value).toLocaleString();
  panel.append(element("h3", "Direct chat delivery"));
  panel.append(element("p", "Delivered ÷ (delivered + technical failures). Quotas, silence and interrupted turns are listed separately.", "details"));
  if (report.partial) panel.append(element("p", report.first_turn ?
    "Partial coverage possible. Earliest retained turn " + date(report.first_turn) + "." :
    "No retained direct chat telemetry.", "details"));
  const metrics = element("section", undefined, "stats operations-summary");
  for (const [title, value] of [
    ["Delivery rate", report.reliability == null ? "No data" : report.reliability + "%"],
    ["Delivered", direct.delivered || 0], ["Technical failures", report.failed],
    ["Quota limited", direct.quota_limited || 0], ["Median delivery", time(report.latency.direct?.p50)],
    ["95th percentile", time(report.latency.direct?.p95)], ["Over 10 seconds", report.slow],
    ["Fallback deliveries", c.fallback_deliveries?.direct || 0]
  ]) {
    const card = element("article");
    card.append(element("span", title), element("strong", value));
    metrics.append(card);
  }
  panel.append(metrics);
  function section(title, open = false) {
    const block = element("details", undefined, "panel operations-panel");
    block.open = open;
    block.append(element("summary", title));
    panel.append(block);
    return block;
  }
  function show(block, values) {
    const text = Object.entries(values || {}).map(([k, v]) => label(k) + " " + v).join(" · ");
    block.append(element("p", text || "No recorded events", "details"));
  }
  const problems = section("Failure explorer · " + report.failures.length + " recent", report.failures.length > 0);
  show(problems, direct);
  for (const item of report.failures) {
    const row = element("article", undefined, "operation-row outcome-error");
    row.append(element("h4", label(item.kind + " / " + item.outcome)),
      element("p", [date(item.at), time(item.latency_ms), item.model,
        (item.attempts || 0) + " attempts", (item.fallbacks || 0) + " fallbacks",
        item.reason && "Last diagnostic " + label(item.reason)].filter(Boolean).join(" · "), "details"));
    problems.append(row);
  }
  const efficiency = section("Model efficiency and recovery");
  show(efficiency, {direct_attempts: total(c.direct_attempts), attempts_per_delivery: ratio(total(c.direct_attempts), direct.delivered),
    direct_tokens: c.tokens?.direct || 0, recovered_replies: c.recoveries?.direct || 0});
  show(efficiency, c.diagnostics);
  show(efficiency, c.chat_refund);
  const auto = section("Automatic replies");
  show(auto, c.automatic_attempts);
  if (report.automatic_since) {
    auto.append(element("p", "Automatic outcomes recorded from " + date(report.automatic_since) + ". Earlier attempts may lack outcomes.", "details"));
    show(auto, automatic);
  } else auto.append(element("p", "No automatic delivery outcomes in this window.", "details"));
  const memory = section("Memory and Redis");
  show(memory, c.memory_change);
  show(memory, c.recall);
  for (const key of ["history_read", "history_write", "model_quota", "auto_cooldown"]) {
    const sample = report.latency[key];
    if (sample) show(memory, {[label(key) + " median"]: sample.p50 + " ms", p95: sample.p95 + " ms"});
  }
  const engagement = section("Server engagement");
  show(engagement, {servers_with_deliveries: report.servers, direct_members: report.members,
    repeat_members: report.repeat_members, direct_turns_per_member: ratio(direct.delivered || 0, report.members)});
  if (report.first_delivery) engagement.append(element("p", "First direct reply in this period " +
    date(report.first_delivery) + " · Latest " + date(report.last_delivery), "details"));
  if (c.grouped) show(engagement, {grouped_messages: c.grouped.inputs, shared_replies: c.grouped.replies});
  engagement.append(element("p", "Members are counted per server. Repeat members received two or more direct replies in this period.", "details"));
}

async function loadOperations() {
  const version = ++operationsVersion;
  $("chat-report").replaceChildren();
  api("/api/safety").then(data => {
    if (!token) return;
    if (data.mode === "local") { $("safety-state").textContent = "Hosted runtime counters are unavailable in local mode."; return; }
    $("safety-state").textContent = `AI ${data.enabled ? "enabled" : "paused"} · Member cooldown ${data.member_cooldown_seconds}s · Running requests ${data.active_requests}/${data.max_concurrent} · Voice sessions ${data.active_voice_sessions}/${data.max_voice_sessions}`;
  }).catch(() => { if (token) $("safety-state").textContent = "Safety counters unavailable."; });
  $("operations-state").textContent = "Loading operational telemetry";
  try {
    const guild = $("operations-guild").value;
    const params = new URLSearchParams({days: $("chat-period").value});
    if (guild) params.set("guild_id", guild);
    const data = await api("/api/operations?" + params);
    if (version !== operationsVersion || !token) return;
    renderChatReport(data.chat_report);
    const summary = data.summary;
    $("operations-summary").replaceChildren();
    for (const [label, value] of [
      ["Model requests", summary.requests],
      ["Model attempt success", summary.requests ? `${summary.success_rate}%` : "No data"],
      ["Error rate", `${summary.error_rate ?? 0}%`],
      ["Rate-limit hits (429)", summary.rate_limited ?? 0],
      ["Failures", summary.failures],
      ["Cancelled model attempts", summary.cancelled ?? 0],
      ["Chat turns", data.chat_turns?.turns ?? 0],
      ["Chat p50", data.chat_turns?.p50_ms == null ? "No data" : `${data.chat_turns.p50_ms} ms`],
      ["Chat p95", data.chat_turns?.p95_ms == null ? "No data" : `${data.chat_turns.p95_ms} ms`],
      ["Context overflows", data.chat_turns?.outcomes?.context_overflow ?? 0],
      ["Recovered attempts", summary.recovered_attempts],
      ["Average latency", summary.average_latency_ms === null ? "No data" : `${summary.average_latency_ms} ms`],
      ["P95 latency", summary.p95_latency_ms === null ? "No data" : `${summary.p95_latency_ms} ms`],
      ["Tokens", summary.total_tokens.toLocaleString()],
      ["Requests last hour", summary.last_hour],
    ]) {
      const card = element("article"); card.append(element("span", label), element("strong", String(value))); $("operations-summary").append(card);
    }
    renderOperationGroup("operations-features", data.features);
    renderOperationGroup("operations-models", data.models);
    renderCommandTimings(data.commands);
    $("operations-recent").replaceChildren();
    if (!data.recent.length) $("operations-recent").append(element("p", "No model outcomes recorded yet.", "details"));
    for (const item of data.recent) {
      const row = element("article", undefined, `operation-row outcome-${item.status}`);
      row.append(element("h4", `${item.feature} - ${item.status}`), element("p", `${new Date(item.timestamp).toLocaleString()} - ${item.model} - ${item.operation}`, "details"));
      const detail = [item.latency_ms === null ? "No latency" : `${item.latency_ms} ms`, `${item.total_tokens.toLocaleString()} tokens`, item.guild_id ? `Server ${item.guild_id}` : "No server context"];
      if (item.fallback_reason) detail.push(`Fallback: ${item.fallback_reason}`);
      row.append(element("p", detail.join(" - "), "operation-detail")); $("operations-recent").append(row);
    }
    $("operations-state").textContent = `Process telemetry since ${new Date(data.started_at).toLocaleString()} - no prompts or responses stored`;
  } catch (error) { if (version === operationsVersion) $("operations-state").textContent = error.message; }
}

function toggleMenu(open) {
  $("menu-toggle").setAttribute("aria-expanded", String(open));
  $("navigation").classList.toggle("expanded", open);
}
$("menu-toggle").addEventListener("click", () => toggleMenu(!$("navigation").classList.contains("expanded")));

function setLayout(list) {
  $("view-overview").classList.toggle("list-mode", list);
  $("cards-mode").setAttribute("aria-pressed", String(!list));
  $("list-mode").setAttribute("aria-pressed", String(list));
}
for (const mode of ["cards", "list"]) {
  $(mode + "-mode").addEventListener("click", () => {
    setLayout(mode === "list");
    try { localStorage.setItem("meyaya:layout", mode); } catch {}
  });
}
try { setLayout(localStorage.getItem("meyaya:layout") === "list"); } catch {}
$("reset-browse").addEventListener("click", () => {
  $("search").value = "";
  $("server-filter").value = "all";
  $("server-sort").value = "joined";
  renderServers();
  $("search").focus();
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && $("navigation").classList.contains("expanded")) {
    toggleMenu(false);
    $("menu-toggle").focus();
  }
  if (!token || pageServerId || $("view-overview").hidden || event.key !== "/" ||
      event.ctrlKey || event.metaKey || event.altKey || event.target.closest("input,select,textarea,[contenteditable]")) return;
  event.preventDefault();
  $("search").focus();
  $("search").select();
});

$("login-form").addEventListener("submit", async event => {
  event.preventDefault();
  const credential = $("token").value;
  $("token").value = "";
  try {
    const response = await fetch("/api/login", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({token: credential})});
    if (!response.ok) throw new Error("Sign-in failed. Check your token or wait before trying again.");
    token = (await response.json()).token;
    await refresh();
    $("workspace").hidden = false; $("navigation").hidden = false; $("login").hidden = true;
    notice(""); if (!pageServerId) switchView("overview");
  } catch (error) { lock(); notice(error.message); }
});

async function useOwnerLink() {
  const code = new URLSearchParams(location.hash.slice(1)).get("login");
  if (!code) return;
  history.replaceState(null, "", location.pathname + location.search);
  try {
    const response = await fetch("/api/login", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({code})});
    if (!response.ok) throw new Error("Dashboard link expired or already used. Run uwu owner again.");
    token = (await response.json()).token;
    await refresh();
    $("workspace").hidden = false; $("navigation").hidden = false; $("login").hidden = true;
    if (!pageServerId) switchView("overview"); notice("");
  } catch (error) { lock(); notice(error.message); }
}
if (document.body.dataset.localDashboard === "true") {
  token = "local"; // UI state only; local server enforces loopback and origin checks.
  $("logout").hidden = true;
  $("workspace").hidden = false; $("navigation").hidden = false; $("login").hidden = true;
  $("connection").textContent = "Connecting";
  if (!pageServerId) switchView("overview");
  $("servers").replaceChildren(element("p", "Loading your servers…", "details"));
  async function loadLocalOverview() {
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        await refresh(); notice(""); return;
      } catch (error) {
        if (!attempt) { notice("The first request did not finish. Retrying…"); continue; }
        $("connection").textContent = "Could not load servers";
        if (!servers.length) $("servers").replaceChildren(element("p", "Server loading failed. Use Refresh to try again.", "details"));
        notice(error.name === "TimeoutError" ? "The dashboard took too long to respond. Check its terminal for errors, then select Refresh." : error.message);
      }
    }
  }
  queueMicrotask(() => { restoreOverviewSnapshot(); loadLocalOverview(); });
} else {
  useOwnerLink();
}

async function loadBlacklist() {
  try {
    const data = await api("/api/blacklist");
    if (!token) return;
    $("blacklist-items").replaceChildren();
    for (const item of data.items) {
      const card = element("article", undefined, "record-card");
      const server = servers.find(server => server.id === item.guild_id);
      const heading = element("div", undefined, "record-heading");
      heading.append(memberIdentity(item, "h3"), element("span", item.active ? "Blocked" : "Restored", "status"));
      card.append(heading, element("p", `Discord ID: ${known(item.user_id)}`, "details"),
        element("p", `${server?.name || item.guild_id} - ${item.source} - ${new Date(item.updated_at).toLocaleString()}`), element("p", item.reason));
      if (item.active) {
        const button = element("button", "Restore access");
        button.onclick = async () => {
          button.disabled = true;
          try { await api("/api/blacklist", {method: "PATCH", body: JSON.stringify({guild_id: item.guild_id, user_id: item.user_id, active: false})}); await loadBlacklist(); }
          catch (error) { notice(error.message); button.disabled = false; }
        };
        card.append(button);
      }
      $("blacklist-items").append(card);
    }
    $("blacklist-state").textContent = `${data.items.length} decisions shown`;
  } catch (error) { notice(error.message); }
}
$("blacklist-refresh").addEventListener("click", loadBlacklist);
$("blacklist-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    await api("/api/blacklist", {method: "PATCH", body: JSON.stringify({guild_id: $("blacklist-guild").value, user_id: $("blacklist-user").value, active: true, reason: $("blacklist-reason").value})});
    await loadBlacklist(); notice("");
  } catch (error) { notice(error.message); }
});
$("logout").addEventListener("click", () => {
  const session = token;
  lock(); notice("");
  if (session) fetch("/api/logout", {method: "POST", headers: {"Authorization": `Bearer ${session}`, "Content-Type": "application/json"}, body: "{}"})
    .catch(() => notice("Locked locally. Server sign-out could not be confirmed; the session expires within one hour."));
});
$("refresh").addEventListener("click", async () => {
  const button = $("refresh");
  button.disabled = true;
  try { await refresh(); notice(""); }
  catch (error) { notice(error.message); }
  finally { button.disabled = false; }
});
$("search").addEventListener("input", renderServers);
for (const button of document.querySelectorAll(".nav")) button.addEventListener("click", () => { switchView(button.dataset.view); window.scrollTo(0, 0); });
$("request-refresh").addEventListener("click", () => loadRequests(false)); $("request-more").addEventListener("click", () => loadRequests(true));
$("memory-refresh").addEventListener("click", () => loadMemories(false)); $("memory-more").addEventListener("click", () => loadMemories(true));
$("memory-guild").addEventListener("change", () => loadMemories(false)); $("memory-status").addEventListener("change", () => loadMemories(false)); $("memory-query").addEventListener("change", () => loadMemories(false));
$("nickname-refresh").addEventListener("click", () => loadNicknames(false)); $("nickname-more").addEventListener("click", () => loadNicknames(true));
$("nickname-guild").addEventListener("change", () => loadNicknames(false)); $("nickname-query").addEventListener("change", () => loadNicknames(false));
$("chat-period").addEventListener("change", loadOperations);
$("operations-refresh").addEventListener("click", loadOperations); $("operations-guild").addEventListener("change", loadOperations);
$("server-refresh").addEventListener("click", async () => {
  try { await refresh(); } catch (error) { notice(error.message); }
});
$("copy-server-id").addEventListener("click", async event => {
  const button = event.currentTarget;
  const id = pageServerId;
  try {
    await navigator.clipboard.writeText(id);
    button.textContent = "ID copied";
  } catch { button.textContent = id; }
  setTimeout(() => { button.textContent = "Copy server ID"; }, 3000);
});
$("server-panel-chat").append($("request-panel"));
window.addEventListener("message", event => {
  if (event.origin === location.origin && event.data?.type === "meyaya-server-ready" && serverWindows.get(event.data.guild_id) === event.source) {
    clearTimeout(serverWindowTimers.get(event.data.guild_id)); serverWindowTimers.delete(event.data.guild_id);
    return;
  }
  if (event.origin !== location.origin || event.source !== window.opener || event.data?.type !== "meyaya-lock") return;
  const session = token; lock();
  if (session && session !== "local") fetch("/api/logout", {method: "POST", headers: {"Authorization": `Bearer ${session}`, "Content-Type": "application/json"}, body: "{}"}).catch(() => {});
});
if (pageServerId && window.opener) window.opener.postMessage({type: "meyaya-server-ready", guild_id: pageServerId}, location.origin);

// Keep the overview current without interrupting an open server or an edit.
let autoRefreshRunning = false;
setInterval(async () => {
  if (!token || document.hidden || $("view-overview").hidden || autoRefreshRunning) return;
  autoRefreshRunning = true;
  try { await refresh(); } catch (error) { notice(error.message); }
  finally { autoRefreshRunning = false; }
}, 15000);

async function navigateServer(guildId) {
  overviewScrollY = window.scrollY;
  pageServerId = guildId; selectedServerPanel = "main";
  history.pushState(null, "", `/?server=${encodeURIComponent(guildId)}`);
  closeRequests(); await showServer(guildId); window.scrollTo({top:0});
}
function returnToOverview(top) {
  if (pageServerId) history.pushState(null, "", "/");
  pageServerId = null;
  closeRequests();
  switchView("overview");
  renderServers();
  loadOverviewInsights();
  window.scrollTo({top});
}
$("server-back").addEventListener("click", () => returnToOverview(overviewScrollY));
$("dashboard-home").addEventListener("click", event => {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (token) returnToOverview(0);
});
window.addEventListener("popstate", () => {
  closeRequests();
  pageServerId = new URLSearchParams(location.search).get("server");
  selectedServerPanel = new URLSearchParams(location.search).get("panel") || "main";
  if (pageServerId) showServer(pageServerId); else { switchView("overview"); window.scrollTo({top: overviewScrollY}); }
});
for (const id of ["server-sort", "server-filter"]) $(id).addEventListener("change", renderServers);

let overviewLoading = false;
async function loadOverviewInsights() {
  if (overviewLoading) return;
  overviewLoading = true;
  try {
    const data = await api("/api/overview");
    if (!token) return;
    const seconds = data.uptime_seconds;
    $("bot-uptime").textContent = `${Math.floor(seconds/86400)}d ${Math.floor(seconds/3600)%24}h ${Math.floor(seconds/60)%60}m`;
    $("bot-response-latency").textContent = data.response_latency_ms == null ? "No data yet" : `${(data.response_latency_ms/1000).toFixed(2)}s`;
    $("bot-voice").textContent = data.active_voice_sessions;
    $("bot-failures").textContent = data.failed_requests_today;
    const gateway = data.gateway_latency_ms == null ? "Unavailable" : data.gateway_latency_ms + " ms";
    $("overview-scope").textContent = "Gateway " + gateway + "   ·   Updated " + new Date(data.generated_at).toLocaleTimeString();
    $("metric-scope").textContent = data.observation_scope || "";
    $("attention-items").replaceChildren();
    $("attention-title").textContent = data.issues.length
      ? data.issues.length + (data.issues.length === 1 ? " issue needs attention" : " issues need attention")
      : "No issues detected";
    $("attention").dataset.state = data.issues.length ? "warning" : "ok";
    if (!data.issues.length) $("attention-items").append(element("p", "All quiet for now. No server issues detected in the available observations.", "status-ok"));
    for (const issue of data.issues) {
      const row = element("article", undefined, "attention-item"), copy = element("div");
      const server = servers.find(s => s.id === issue.guild_id);
      copy.append(element("strong", `${server?.name || issue.guild_id} · ${issue.title}`), element("p", issue.detail, "details"));
      const open = element("button", "View diagnostics", "quiet"); open.addEventListener("click", async () => {
        await navigateServer(issue.guild_id);
        if (issue.diagnostic === "errors") switchServerPanel("diagnostics");
        if (issue.diagnostic === "settings") switchServerPanel("edit");
        const section = issue.diagnostic === "settings" ? "server-controls" : issue.diagnostic === "permissions" ? "server-detail-content" : "server-insights";
        $(section).scrollIntoView({behavior:"smooth"});
      });
      row.append(copy, open); $("attention-items").append(row);
    }
  } catch (error) {
    for (const id of ["bot-uptime", "bot-response-latency", "bot-voice", "bot-failures"]) $(id).textContent = "Unavailable";
    $("metric-scope").textContent = "";
    $("overview-scope").textContent = error.message;
    $("attention-title").textContent = "Diagnostics unavailable";
    $("attention").dataset.state = "warning";
    $("attention-items").replaceChildren(element("p", "Diagnostics could not be refreshed. Use Refresh to try again.", "details"));
  } finally { overviewLoading = false; }
}

async function loadServerInsights(guildId) {
  const target = $("server-insights"); target.dataset.guildId = guildId;
  target.replaceChildren(element("p", "Loading server history and diagnostics…", "details"));
  try {
    const data = await api(`/api/servers/${guildId}/insights`);
    if (!token || target.dataset.guildId !== guildId) return;
    target.replaceChildren();
    const identity = data.identity || {}, facts = element("div", undefined, "metrics");
    const date = value => value ? new Date(value).toLocaleString() : "Not recorded";
    const server = servers.find(s => s.id === guildId);
    facts.append(metric("Membership", isFormerServer(server || {}) ? "Removed" : "Current"),
      metric("Joined", date(identity.joined_at || server?.joined_at)), metric("Left", date(identity.left_at)), metric("Last activity", date(identity.last_activity_at)));
    target.append(element("h3", "Server history & diagnostics"), facts);
    const historyPanel = element("details"); historyPanel.open = true; historyPanel.append(element("summary", "Membership history & settings audit"));
    const events = element("ol", undefined, "history-list");
    for (const event of data.history) {
      const labels = {joined:"Meyaya joined", left:"Meyaya left", first_observed:"First observed", settings_changed:"Settings updated", usage_reset:"Chat usage reset"};
      const item = element("li"); item.append(element("strong", `${labels[event.type] || event.type} · ${date(event.timestamp)}`));
      if (event.type === "settings_changed") {
        const changes = Object.entries(event.details.after || {}).flatMap(([key, value]) => {
          const before = event.details.before?.[key];
          if (key === "features") return Object.entries(value).filter(([name, enabled]) => before?.[name] !== enabled)
            .map(([name, enabled]) => `${name}: ${enabled ? "enabled" : "disabled"}`);
          return before === value ? [] : [`${key}: ${before} → ${value}`];
        });
        item.append(element("p", `${event.actor || "Owner"} · ${changes.join(" · ") || "Settings saved without changes"}`, "details"));
      } else if (event.type !== "usage_reset") item.append(element("p", `${event.details.name || "Server"}${event.details.owner_name ? ` · Owner: ${event.details.owner_name}` : ""}`, "details"));
      if (event.type === "usage_reset") item.append(element("p", `${event.actor || "Owner"} · ${event.details.previous_chats || 0} used chat slots reset to 0 for ${event.details.day}. Command history kept.`, "details"));
      events.append(item);
    }
    if (!data.history.length) historyPanel.append(element("p", "No history recorded yet. New membership events and settings changes will appear here.", "details"));
    historyPanel.append(events); target.append(historyPanel);
    const trends = element("details"); trends.open = true; trends.append(element("summary", "Usage over the last 14 days"));
    const table = element("table", undefined, "trend-table"), head = element("tr");
    for (const text of ["Day (UTC)", "Replies", "Commands"]) head.append(element("th", text)); table.append(head);
    for (const day of data.trend) { const row = element("tr"); for (const value of [day.day, day.chats, day.commands]) row.append(element("td", String(value))); table.append(row); }
    if (!data.trend.length) trends.append(element("p", "No usage recorded in this period.", "details")); else trends.append(table);
    target.append(trends, element("h3", "Recent server errors"));
    if (!data.errors.length) target.append(element("p", "No errors retained for this server in the current bot process.", "status-ok"));
    for (const error of data.errors) {
      const row = element("article", undefined, "attention-item"), copy = element("div");
      copy.append(element("strong", `${error.command} · ${error.exception}`), element("p", `${date(error.timestamp)} · Stage: ${error.stage}`, "details"));
      const button = element("button", error.error_id, "quiet"); button.addEventListener("click", () => { switchView("health", false); $("error-id").value = error.error_id; searchErrors({preventDefault(){}}); });
      row.append(copy,button); target.append(row);
    }
  } catch (error) { if (target.dataset.guildId === guildId) target.replaceChildren(element("p", error.message, "details")); }
}

function switchServerPanel(panel, updateUrl = true) {
  if (!["main", "edit", "chat", "voice", "commands", "diagnostics"].includes(panel)) panel = "main";
  toggleMenu(false);
  selectedServerPanel = panel;
  $("section-label").textContent = document.querySelector('.server-nav[data-panel="' + panel + '"]').textContent.trim();
  $("dashboard-header").hidden = false;
  $("server-refresh").hidden = panel !== "main";
  for (const node of document.querySelectorAll(".server-panel")) node.hidden = node.id !== `server-panel-${panel}`;
  for (const node of document.querySelectorAll(".server-nav")) {
    node.classList.toggle("active", node.dataset.panel === panel);
    if (node.dataset.panel === panel) node.setAttribute("aria-current", "page");
    else node.removeAttribute("aria-current");
  }
  const server = servers.find(s => s.id === pageServerId);
  if (!server) return;
  document.title = server.name + " · Meyaya";
  $("page-title").textContent = server.name;
  if (updateUrl) history.pushState(null, "", `/?server=${server.id}&panel=${panel}`);
  if (panel === "main") loadServerBasics(server.id);
  if (panel === "chat") {
    closeRequests(); selectedServer = server; $("request-panel").hidden = false;
    $("request-title").textContent = "AI chat"; loadRequests(false);
  } else { requestVersion++; }
  if (panel === "commands") { loadServerCommands(server.id); loadCommandHistory(false); }
  if (panel === "voice") loadVoiceSummaries(false);
  else { voiceSummaryVersion++; }
  if (panel === "diagnostics") loadServerInsights(server.id);
}
for (const button of document.querySelectorAll(".server-nav")) button.addEventListener("click", () => { switchServerPanel(button.dataset.panel); window.scrollTo(0, 0); });
$("sidebar-all-servers").addEventListener("click", () => $("server-back").click());
$("search-chats").addEventListener("submit", event => { event.preventDefault(); loadRequests(false); });
$("chat-query").addEventListener("search", () => { if (!$("chat-query").value) loadRequests(false); });
$("chat-kind").addEventListener("change", () => loadRequests(false));
$("voice-summary-refresh").addEventListener("click", () => { invalidateApiCache(); loadVoiceSummaries(false); });
$("voice-summary-more").addEventListener("click", () => loadVoiceSummaries(true));
async function loadVoiceSummaries(older) {
  const gid = pageServerId, version = ++voiceSummaryVersion;
  if (!gid || !token) return;
  $("voice-summary-state").textContent = "Loading voice summaries…";
  $("voice-summary-more").disabled = true;
  if (!older) { voiceSummaryCursor = null; $("voice-summary-items").replaceChildren(); }
  try {
    const query = older && voiceSummaryCursor ? `?before=${encodeURIComponent(voiceSummaryCursor)}` : "";
    const data = await api(`/api/servers/${gid}/voice-summaries${query}`);
    if (!token || pageServerId !== gid || selectedServerPanel !== "voice" || version !== voiceSummaryVersion) return;
    for (const item of data.items) {
      const row = element("article", undefined, "memory-entry");
      const heading = element("div", undefined, "record-heading");
      const startedTime = item.started_at ? messageTime(item.started_at, "Started ") : null;
      heading.append(element("h3", item.channel_name || "Voice channel"));
      if (startedTime) heading.append(startedTime);
      row.append(heading);
      const duration = `${Math.floor(item.duration_seconds / 60)}m ${item.duration_seconds % 60}s`;
      const names = item.participants.map(person => person.name || "Member");
      const endedText = item.ended_at && item.status !== "recording"
        ? ` · Ended ${new Date(item.ended_at).toLocaleString()}`
        : "";
      row.append(element("p", `${duration}${endedText} · Speakers: ${names.join(", ") || "None detected"}`, "details"));
      const fallbacks = {no_speech: "No intelligible member speech was available to summarize.", recording: "Voice conversation is in progress.", queued: "The recap is being prepared.", skipped: "The recap queue was full or shutting down.", interrupted: "The recap was interrupted by a shutdown or restart."};
      const fallback = fallbacks[item.status] || "A summary couldn't be generated for this session.";
      row.append(element("p", item.summary || fallback, "record-value voice-summary-text"));
      if (item.partial) row.append(element("p", "Limited coverage: some speech was unavailable. This recap covers only the captured portions.", "details"));
      const coverage = {reconnect:"Reconnection", paused:"Listening paused", music_playback:"Music playback", source_cap:"Source limit", overlapping_speech:"Overlapping speakers", interrupted_playback:"Interrupted bot speech", speech_at_disconnect:"Speech at disconnect", capture_gap:"Capture gap", participant_cap:"Participant limit", disconnect_tail:"Speech during disconnect"};
      const reasons = (item.coverage_reasons || []).map(reason => coverage[reason]).filter(Boolean);
      if (reasons.length) row.append(element("p", `Coverage: ${reasons.join(", ")}`, "details"));
      if (item.end_reason) row.append(element("p", `Session ended: ${item.end_reason.replaceAll("_", " ")}`, "details"));
      $("voice-summary-items").append(row);
    }
    voiceSummaryCursor = data.next_cursor;
    $("voice-summary-more").hidden = !voiceSummaryCursor;
    $("voice-summary-state").textContent = $("voice-summary-items").children.length ? `${$("voice-summary-items").children.length} voice sessions shown` : "No completed voice sessions recorded in the last seven days. Summaries start with this update.";
  } catch (error) {
    if (version === voiceSummaryVersion) $("voice-summary-state").textContent = error.message;
  } finally {
    if (version === voiceSummaryVersion) $("voice-summary-more").disabled = false;
  }
}
$("command-history-refresh").addEventListener("click", () => {
  if (pageServerId) loadServerCommands(pageServerId);
  loadCommandHistory(false);
});
$("command-history-more").addEventListener("click", () => loadCommandHistory(true));
async function loadCommandHistory(older) {
  const gid = pageServerId, version = ++commandHistoryVersion;
  if (!gid) return;
  $("command-history-state").textContent = "Loading command history…";
  $("command-history-more").disabled = true;
  try {
    const query = older && commandHistoryCursor ? `?before=${encodeURIComponent(commandHistoryCursor)}` : "";
    const data = await api(`/api/servers/${gid}/command-history${query}`);
    if (!token || pageServerId !== gid || version !== commandHistoryVersion) return;
    if (!older) $("command-history-items").replaceChildren();
    for (const item of data.items) {
      const row = element("article", undefined, "command-history-row");
      const [rawCommand, ...rest] = String(item.content || "").split("\n");
      const commandName = item.command || rawCommand;
      const argsText = String(item.arguments ?? rest.join("\n")).trim();
      row.append(element("code", `${item.response === "slash" ? "/" : ""}${commandName}`), element("span", item.user_name), element("span", item.response === "slash" ? "Slash command" : "Prefix command", "conversation-type"), element("time", new Date(item.created_at).toLocaleString(), "details"));
      if (argsText) row.append(element("code", argsText, "command-history-args"));
      $("command-history-items").append(row);
    }
    commandHistoryCursor = data.next_cursor;
    $("command-history-more").hidden = !commandHistoryCursor;
    $("command-history-state").textContent = $("command-history-items").children.length ? `${$("command-history-items").children.length} completed commands shown` : "No command history yet. New completed commands will appear here.";
  } catch (error) { if (version === commandHistoryVersion) $("command-history-state").textContent = error.message; }
  finally { if (version === commandHistoryVersion) $("command-history-more").disabled = false; }
}

function messageTime(value, prefix = "") {
  const date = value instanceof Date ? value : new Date(value);
  const stamp = element("time", `${prefix}${date.toLocaleString()}`, "details");
  if (!Number.isNaN(date.getTime())) stamp.dateTime = date.toISOString();
  return stamp;
}

function discordMessage(name, content, isBot = false, timestamp = null) {
  const row = element("div", undefined, `discord-message${isBot ? " discord-bot-message" : ""}`);
  const heading = element("div", undefined, "discord-message-heading");
  heading.append(element("strong", name));
  if (isBot) heading.append(element("span", "APP", "discord-app-badge"));
  if (timestamp) heading.append(messageTime(timestamp));
  row.append(heading, element("div", content, "discord-message-text"));
  return row;
}
$("diagnostics-refresh").addEventListener("click", () => { if (pageServerId) loadServerInsights(pageServerId); });

// Explicit refreshes always bypass the in-memory cache; normal navigation reuses it.
for (const button of document.querySelectorAll('button[id$="refresh"], #refresh')) {
  button.addEventListener("click", invalidateApiCache, {capture: true});
}
