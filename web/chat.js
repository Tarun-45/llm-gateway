const form = document.querySelector("#chat");
const question = document.querySelector("#question");
const send = document.querySelector("#send");
const reset = document.querySelector("#reset");
const status = document.querySelector("#status");
const intro = document.querySelector("#intro");
const transcript = document.querySelector("#messages");
const history = [];
const responses = [];
const chatView = document.querySelector("#chat-view");
const usageView = document.querySelector("#usage-view");
const usageList = document.querySelector("#usage-list");
const drawer = document.querySelector("#call-drawer");
const offline = window.location.protocol === "file:";

if (offline) {
  document.querySelector("#preview").hidden = false;
}

function showMessage(label, content, role) {
  const card = document.createElement("article");
  card.className = role;
  const heading = document.createElement("h2");
  heading.textContent = label;
  const text = document.createElement("p");
  text.textContent = content;
  card.append(heading, text);
  transcript.append(card);
  return card;
}

const cost = (value) => value == null ? "cost unavailable" : `$${value.toFixed(8)} estimated`;
const time = (value) => `${(value / 1000).toFixed(2)} s`;

function responseSummary(result) {
  const tier = result.tier === "cheap" ? "Cheap tier" : "Great tier";
  return `${tier} · ${result.model} · ${time(result.latency_ms)} · ${cost(result.cost_usd)}`;
}

function showCallDetails(result) {
  const summary = document.createElement("p");
  summary.textContent = responseSummary(result);
  const list = document.createElement("ul");
  for (const call of result.attempts) {
    const row = document.createElement("li");
    const model = call.reported_model || call.requested_model;
    const stage = { router: "Routing", answer: "Answer", fallback: "Fallback" }[call.stage];
    const tokens = call.input_tokens == null || call.output_tokens == null
      ? "token usage unavailable"
      : `${call.input_tokens} input / ${call.output_tokens} output tokens`;
    row.textContent = `${stage} · ${model} · ${time(call.latency_ms)} · ${tokens} · ${cost(call.cost_usd)}`;
    if (call.status !== "ok") row.textContent += ` · ${call.status.replaceAll("_", " ")}`;
    list.append(row);
  }
  document.querySelector("#drawer-content").replaceChildren(summary, list);
  drawer.showModal();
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
    : "Send a question to see the usage for this chat.";
  usageList.replaceChildren(...responses.map(({ prompt, result }) => {
    const row = document.createElement("article");
    const heading = document.createElement("h2");
    heading.textContent = prompt;
    const stats = document.createElement("p");
    stats.textContent = responseSummary(result);
    const answer = document.createElement("details");
    const label = document.createElement("summary");
    label.textContent = "Read answer";
    const text = document.createElement("p");
    text.textContent = result.message.content;
    answer.append(label, text);
    row.append(heading, stats, detailsButton(result), answer);
    return row;
  }));
}

function switchView(showUsage) {
  document.querySelector("#conversation").hidden = showUsage;
  document.querySelector("#chat-footer").hidden = showUsage;
  document.querySelector("#usage").hidden = !showUsage;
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
  responses.length = 0;
  renderUsage();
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
      body: JSON.stringify({ messages: [...history, user] }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "The request failed.");
    history.push(user, result.message);
    const card = showMessage(result.model, result.message.content, "assistant");
    card.append(detailsButton(result));
    responses.push({ prompt: content, result });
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
