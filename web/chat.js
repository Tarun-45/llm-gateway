const form = document.querySelector("#chat");
const question = document.querySelector("#question");
const send = document.querySelector("#send");
const reset = document.querySelector("#reset");
const status = document.querySelector("#status");
const intro = document.querySelector("#intro");
const transcript = document.querySelector("#messages");
const history = [];
const usageStorageKey = "llm-gateway-usage-v1";
const responses = loadUsage();
let usageSaveFailed = false;
const chatView = document.querySelector("#chat-view");
const usageView = document.querySelector("#usage-view");
const usageList = document.querySelector("#usage-list");
const drawer = document.querySelector("#call-drawer");
const offline = window.location.protocol === "file:";

function loadUsage() {
  try {
    const saved = JSON.parse(localStorage.getItem(usageStorageKey));
    return Array.isArray(saved) ? saved : [];
  } catch {
    return [];
  }
}

function saveResponse(prompt, result) {
  const saved = loadUsage();
  for (const entry of saved) {
    if (!responses.some(({ result }) => result.request_id === entry.result.request_id)) {
      responses.push(entry);
    }
  }
  responses.push({ prompt, result });
  try {
    localStorage.setItem(usageStorageKey, JSON.stringify(responses));
    usageSaveFailed = false;
  } catch {
    usageSaveFailed = true;
  }
}

if (offline) {
  document.querySelector("#preview").hidden = false;
}

function inline(element, source) {
  const parts = source.split(/(\x60[^\x60]+\x60|\*\*[^*]+\*\*)/g);
  parts.forEach((part, index) => {
    if (index % 2 === 0) {
      element.append(part);
    } else {
      const code = part.startsWith("\x60");
      const formatted = document.createElement(code ? "code" : "strong");
      formatted.textContent = part.slice(code ? 1 : 2, code ? -1 : -2);
      element.append(formatted);
    }
  });
}

function formatAnswer(source) {
  const result = document.createElement("div");
  result.className = "answer-body";
  const lines = source.split(/\r?\n/);
  const listItem = /^\s*(?:([-+*])|(\d+)\.)\s+(.*)$/;
  const rule = /^\s*(?:-{3,}|\*{3,})\s*$/;
  const tableRule = /^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$/;
  const cells = (line) => line.trim().replace(/^\||\|$/g, "").split("|");
  let index = 0;
  const isTable = () => lines[index].includes("|") && tableRule.test(lines[index + 1] || "");
  while (index < lines.length) {
    const line = lines[index];
    const heading = /^(#{1,6})\s+(.+)$/.exec(line);
    const item = listItem.exec(line);
    if (!line.trim()) {
      index++;
    } else if (line.startsWith("\x60\x60\x60")) {
      const pre = document.createElement("pre");
      const code = document.createElement("code");
      const body = [];
      index++;
      while (index < lines.length && !lines[index].startsWith("\x60\x60\x60")) body.push(lines[index++]);
      code.textContent = body.join("\n");
      pre.append(code);
      result.append(pre);
      index++;
    } else if (heading) {
      const title = document.createElement(heading[1].length <= 2 ? "h3" : "h4");
      inline(title, heading[2]);
      result.append(title);
      index++;
    } else if (rule.test(line)) {
      result.append(document.createElement("hr"));
      index++;
    } else if (isTable()) {
      const wrap = document.createElement("div");
      wrap.className = "answer-table";
      const table = document.createElement("table");
      const headers = cells(line);
      const header = table.createTHead().insertRow();
      headers.forEach((value) => {
        const cell = document.createElement("th");
        cell.scope = "col";
        inline(cell, value.trim());
        header.append(cell);
      });
      const body = table.createTBody();
      index += 2;
      while (index < lines.length && lines[index].includes("|")) {
        const row = body.insertRow();
        const values = cells(lines[index++]);
        headers.forEach((_, position) => inline(row.insertCell(), (values[position] || "").trim()));
      }
      wrap.append(table);
      result.append(wrap);
    } else if (item) {
      const list = document.createElement(item[2] ? "ol" : "ul");
      if (item[2]) list.start = Number(item[2]);
      let next = item;
      while (next && Boolean(next[2]) === Boolean(item[2])) {
        const li = document.createElement("li");
        inline(li, next[3]);
        list.append(li);
        next = listItem.exec(lines[++index] || "");
      }
      result.append(list);
    } else {
      const paragraph = document.createElement("p");
      const body = [line];
      index++;
      while (index < lines.length && lines[index].trim() && !/^(?:#|\x60\x60\x60)/.test(lines[index])
        && !rule.test(lines[index]) && !listItem.test(lines[index]) && !isTable()) {
        body.push(lines[index++]);
      }
      inline(paragraph, body.join("\n"));
      result.append(paragraph);
    }
  }
  return result;
}

function showMessage(label, content, role) {
  const card = document.createElement("article");
  card.className = role;
  const heading = document.createElement("h2");
  heading.textContent = label;
  const text = document.createElement("p");
  text.textContent = content;
  card.append(heading, role === "assistant" ? formatAnswer(content) : text);
  transcript.append(card);
  return card;
}

const cost = (value, includeLabel = true) => value == null
  ? "Unavailable"
  : `$${value.toFixed(8)}${includeLabel ? " estimated" : ""}`;
const time = (value) => `${(value / 1000).toFixed(2)} s`;

function responseSummary(result) {
  const tier = result.tier === "cheap" ? "Cheap tier" : "Great tier";
  return `${tier} · ${result.model} · ${time(result.latency_ms)} · ${cost(result.cost_usd)}`;
}

function showCallDetails(result) {
  const summary = metricGrid([
    ["Request ID", result.request_id],
    ["Answer model", result.model],
    ["Tier", result.tier === "cheap" ? "Cheap" : "Great"],
    ["Total time", time(result.latency_ms)],
    ["Estimated total", cost(result.cost_usd, false)],
  ]);
  const list = document.createElement("ul");
  for (const call of result.attempts) {
    const row = document.createElement("li");
    const model = call.reported_model || call.requested_model;
    const stage = { router: "Routing", answer: "Answer", fallback: "Fallback" }[call.stage];
    const title = document.createElement("h3");
    title.textContent = stage;
    const modelName = document.createElement("p");
    modelName.textContent = model;
    const metrics = [
      ["Time", time(call.latency_ms)],
      ["Estimated cost", cost(call.cost_usd, false)],
      ["Input tokens", call.input_tokens?.toLocaleString() ?? "Unavailable"],
      ["Output tokens", call.output_tokens?.toLocaleString() ?? "Unavailable"],
    ];
    if (call.status !== "ok") metrics.push(["Status", call.status.replaceAll("_", " ")]);
    row.append(title, modelName, metricGrid(metrics));
    list.append(row);
  }
  document.querySelector("#drawer-content").replaceChildren(summary, list);
  drawer.showModal();
}

function metricGrid(metrics) {
  const grid = document.createElement("dl");
  grid.className = "metric-grid";
  for (const [label, value] of metrics) {
    const field = document.createElement("div");
    const term = document.createElement("dt");
    const data = document.createElement("dd");
    term.textContent = label;
    data.textContent = value;
    field.append(term, data);
    grid.append(field);
  }
  return grid;
}

function detailsButton(result) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "response-details";
  button.textContent = "Response details";
  button.setAttribute("aria-haspopup", "dialog");
  button.addEventListener("click", () => showCallDetails(result));
  return button;
}

function renderUsage() {
  const calls = responses.flatMap(({ result }) => result.attempts);
  const known = calls.filter((call) => call.cost_usd != null);
  const total = known.length ? known.reduce((sum, call) => sum + call.cost_usd, 0) : null;
  const missing = calls.length - known.length;
  const totalLabel = missing ? "Known cost" : "Total cost";
  document.querySelector("#usage-total").textContent = responses.length
    ? `${responses.length} ${responses.length === 1 ? "reply" : "replies"} · ${totalLabel} ${cost(total)}${missing ? ` · ${missing} calls without pricing` : ""}`
    : "Send a question to start tracking usage on this browser.";
  document.querySelector("#usage-save-status").hidden = !usageSaveFailed;
  usageList.replaceChildren(...responses.map(({ prompt, result }) => {
    const row = document.createElement("article");
    const heading = document.createElement("h2");
    heading.textContent = prompt;
    const stats = document.createElement("p");
    stats.textContent = responseSummary(result);
    const answer = document.createElement("details");
    const label = document.createElement("summary");
    label.textContent = "Read answer";
    answer.append(label, formatAnswer(result.message.content));
    row.append(heading, stats, detailsButton(result), answer);
    return row;
  }));
}

document.querySelector("#benchmark").addEventListener("toggle", async (event) => {
  const results = document.querySelector("#results");
  if (!event.target.open || results.childElementCount) return;
  results.textContent = "Loading benchmark...";
  try {
    const response = await fetch("/benchmark-results.json");
    if (!response.ok) throw new Error();
    const report = await response.json();
    results.textContent = "Scored tasks from " + report.completed_at.slice(0, 10) + " UTC";
    for (const option of document.querySelector("#policy").options) {
      const tasks = report.details[option.value].filter(task => task.passed != null);
      const total = tasks.reduce((sum, task) => sum + (task.cost_usd ?? 0), 0);
      results.append(metricGrid([
        [option.text, tasks.filter(task => task.passed).length + "/" + tasks.length + " passed"],
        ["Recorded cost", cost(total, false)],
        ["Missing costs", tasks.filter(task => task.cost_usd == null).length],
        ["Request errors", tasks.filter(task => task.error != null).length],
      ]));
    }
  } catch {
    results.textContent = "Benchmark unavailable.";
  }
});

function switchView(showUsage) {
  document.querySelector("#conversation").hidden = showUsage;
  document.querySelector("#chat-footer").hidden = showUsage;
  document.querySelector("#usage").hidden = !showUsage;
  if (showUsage && !usageSaveFailed) {
    responses.splice(0, responses.length, ...loadUsage());
    renderUsage();
  }
  chatView.setAttribute("aria-pressed", String(!showUsage));
  usageView.setAttribute("aria-pressed", String(showUsage));
}

chatView.addEventListener("click", () => switchView(false));
usageView.addEventListener("click", () => switchView(true));
renderUsage();

document.querySelectorAll("[data-question]").forEach((button) => {
  button.addEventListener("click", () => {
    question.value = button.dataset.question;
    question.focus();
  });
});

reset.addEventListener("click", () => {
  history.length = 0;
  switchView(false);
  transcript.replaceChildren();
  intro.hidden = false;
  question.value = "";
  status.textContent = "";
  question.focus();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const content = question.value.trim();
  if (!content || send.disabled) return;
  if (offline) {
    intro.hidden = true;
    showMessage("You", content, "user");
    const example = content.toLowerCase() === "what is an api?"
      ? "An API lets one program ask another program for information or to do something."
      : "This is a sample reply. Connect the gateway to a model for a live answer.";
    showMessage("Sample reply", example, "assistant");
    question.value = "";
    window.scrollTo(0, document.body.scrollHeight);
    return;
  }
  const user = { role: "user", content };
  send.disabled = reset.disabled = question.readOnly = true;
  intro.hidden = true;
  const pending = showMessage("You", content, "user");
  status.textContent = "Getting an answer…";
  window.scrollTo(0, document.body.scrollHeight);

  try {
    const response = await fetch("/v1/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ policy: document.querySelector("#policy").value, messages: [...history, user] }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "The request failed.");
    history.push(user, result.message);
    const card = showMessage(result.model, result.message.content, "assistant");
    card.append(detailsButton(result));
    saveResponse(content, result);
    renderUsage();
    question.value = "";
    status.textContent = "";
    if (chatView.getAttribute("aria-pressed") === "true") {
      window.scrollTo(0, document.body.scrollHeight);
    }
  } catch (error) {
    pending.remove();
    intro.hidden = history.length > 0;
    status.textContent = error.message || "Could not reach the gateway.";
  } finally {
    send.disabled = reset.disabled = question.readOnly = false;
  }
});
