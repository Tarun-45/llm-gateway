import json
import os
from pathlib import Path
from uuid import uuid4
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


from llm_audit import audit_call, parse_prices


ROUTING_INSTRUCTIONS = """Choose which model should answer the latest user message.
Use the conversation to understand follow-ups.
Choose cheap for definitions, simple factual questions, and basic explanations.
Choose great for writing or debugging code and tasks requiring substantial reasoning.
Return exactly one word: cheap or great."""

ANSWER_INSTRUCTIONS = "Answer the latest user request. Use earlier messages for context."


def call_model(base_url, api_key, model, instructions, conversation, observe=None):
    messages = [{"role": "system", "content": instructions}, *conversation]
    body = json.dumps({"model": model, "messages": messages}).encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "LLM-Gateway/1.0",
        },
        method="POST",
    )
    with urlopen(request, timeout=60) as response:
        result = json.load(response)

    if observe is not None:
        observe(result.get("model"), result.get("usage") or {})

    answer = result["choices"][0]["message"]["content"]
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("The provider returned an empty response.")
    return answer.strip()


def is_transient(error):
    if isinstance(error, HTTPError):
        return error.code in (408, 429) or 500 <= error.code <= 599
    return isinstance(error, (URLError, TimeoutError))


def answer_question(question, history, ask_model, router_model, answer_models,
                    policy="auto", fallback=True, *, staged_model=None):
    def invoke(stage, route, model, instructions):
        if staged_model is not None:
            return staged_model(stage, route, model, instructions, conversation)
        return ask_model(model, instructions, conversation)

    answer_stage = "answer"
    conversation = [*history, {"role": "user", "content": question}]
    route = policy
    if policy == "auto":
        try:
            route = invoke("router", None, router_model, ROUTING_INSTRUCTIONS).strip().lower()
        except (URLError, TimeoutError) as error:
            if not fallback or not is_transient(error):
                raise
            route = "great"
            answer_stage = "fallback"
        if route not in answer_models:
            if not fallback:
                raise ValueError("The router must return cheap or great.")
            route = "great"
            answer_stage = "fallback"

    model = answer_models[route]
    try:
        answer = invoke(answer_stage, route, model, ANSWER_INSTRUCTIONS)
    except (URLError, TimeoutError) as error:
        alternate = "great" if route == "cheap" else "cheap"
        if not fallback or not is_transient(error) or answer_models[alternate] == model:
            raise
        route, model = alternate, answer_models[alternate]
        print(f"Provider fallback: using {route} ({model})")
        answer = invoke("fallback", route, model, ANSWER_INSTRUCTIONS)

    history.extend((conversation[-1], {"role": "assistant", "content": answer}))
    return route, model, answer


def main():
    variables = ("LLM_BASE_URL", "LLM_API_KEY", "ROUTER_MODEL", "CHEAP_MODEL", "GREAT_MODEL")
    missing = [name for name in variables if not os.environ.get(name, "").strip()]
    if missing:
        print("Set these environment variables first:", ", ".join(missing))
        return 1

    try:
        prices = parse_prices(os.environ.get("MODEL_PRICES_JSON", "{}"))
    except ValueError as error:
        print(error)
        return 1
    audit_path = Path(os.environ.get("LLM_AUDIT_LOG") or "llm-audit.jsonl")

    def ask_model(model, instructions, conversation, observe=None):
        return call_model(
            os.environ["LLM_BASE_URL"], os.environ["LLM_API_KEY"],
            model, instructions, conversation, observe,
        )

    models = {"cheap": os.environ["CHEAP_MODEL"], "great": os.environ["GREAT_MODEL"]}
    history = []
    while True:
        try:
            question = input("Ask anything (Enter to quit): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if not question:
            return 0

        request_id = uuid4().hex
        print(f"Request ID: {request_id}")

        def tracked(stage, route, model, instructions, conversation):
            return audit_call(
                audit_path, prices, request_id, stage, route, model, ask_model,
                instructions, conversation,
            )

        try:
            route, model, answer = answer_question(
                question, history, ask_model, os.environ["ROUTER_MODEL"], models,
                staged_model=tracked,
            )
            print(f"Selected model: {route} ({model})")
            print(answer, end="\n\n")
        except HTTPError as error:
            print(f"The provider returned HTTP {error.code}.")
        except (URLError, TimeoutError):
            print("Could not reach the provider or the request timed out.")
        except (ValueError, KeyError, IndexError, TypeError) as error:
            print(f"Could not process the provider response: {error}")


if __name__ == "__main__":
    raise SystemExit(main())
