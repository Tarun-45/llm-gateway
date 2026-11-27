const form = document.querySelector("#chat");
const question = document.querySelector("#question");
const code = document.querySelector("#code");
const send = document.querySelector("#send");
const reset = document.querySelector("#reset");
const status = document.querySelector("#status");
const intro = document.querySelector("#intro");
const transcript = document.querySelector("#messages");
const history = [];
const offline = window.location.protocol === "file:";

function requireCode() {
  document.querySelector("#access").hidden = false;
  code.disabled = false;
  code.required = true;
}

if (offline) {
  document.querySelector("#preview").hidden = false;
} else {
  fetch("/config")
    .then((response) => response.json())
    .then((config) => { if (config.access_code_required) requireCode(); })
    .catch(() => {});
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

document.querySelectorAll("[data-question]").forEach((button) => {
  button.addEventListener("click", () => {
    question.value = button.dataset.question;
    question.focus();
  });
});

reset.addEventListener("click", () => {
  history.length = 0;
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
    const headers = { "Content-Type": "application/json" };
    if (code.value) headers["X-Chat-Access"] = code.value.trim();
    const response = await fetch("/v1/chat", {
      method: "POST",
      headers,
      body: JSON.stringify({ messages: [...history, user] }),
    });
    const result = await response.json();
    if (response.status === 401) {
      requireCode();
      code.focus();
    }
    if (!response.ok) throw new Error(result.error || "The request failed.");
    history.push(user, result.message);
    showMessage(result.model, result.message.content, "assistant");
    question.value = "";
    status.textContent = "";
    window.scrollTo(0, document.body.scrollHeight);
  } catch (error) {
    pending.remove();
    intro.hidden = history.length > 0;
    status.textContent = error.message || "Could not reach the gateway.";
  } finally {
    send.disabled = reset.disabled = question.readOnly = false;
  }
});
