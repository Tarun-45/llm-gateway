import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import streamlit as st


GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8000").rstrip("/")
POLICIES = {"Automatic": "auto", "Cheap model": "cheap", "Strong model": "great"}


def ask_gateway(messages, policy):
    body = json.dumps({"messages": messages, "policy": policy}).encode()
    request = Request(
        f"{GATEWAY_URL}/v1/chat",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=120) as response:
            return json.load(response)
    except HTTPError as error:
        with error:
            try:
                detail = json.load(error).get("error")
            except (ValueError, AttributeError):
                detail = None
        raise RuntimeError(detail or f"Gateway returned HTTP {error.code}.") from error
    except (URLError, TimeoutError) as error:
        logging.warning("Gateway request to %s failed: %s", GATEWAY_URL, error)
        raise RuntimeError("Could not reach the gateway or the request timed out.") from error
    except ValueError as error:
        raise RuntimeError("The gateway returned an invalid response.") from error


def format_cost(cost):
    return "Unknown" if cost is None else f"${cost:.6f}"


def show_usage(requests):
    if not requests:
        st.info("Send a message to see model usage here.")
        return

    costs = [result["cost_usd"] for _, result in requests]
    total = None if None in costs else sum(costs)
    count, calls, cost = st.columns(3)
    count.metric("Requests", len(requests))
    calls.metric("Model calls", sum(len(result["attempts"]) for _, result in requests))
    cost.metric("Estimated total", format_cost(total))

    for prompt, result in reversed(requests):
        label = " ".join(prompt.split())[:80]
        with st.expander(f"{result['model']} · {label}"):
            st.caption(
                f"{result['tier'].title()} tier · {result['latency_ms']:,.0f} ms · "
                f"{format_cost(result['cost_usd'])}"
            )
            st.caption(f"Request ID {result['request_id']}")
            st.dataframe(result["attempts"], hide_index=True)


def main():
    st.set_page_config(page_title="LLM Gateway")
    st.title("LLM Gateway")
    state = st.session_state
    state.setdefault("messages", [])
    state.setdefault("requests", [])

    view = st.sidebar.radio("View", ["Chat", "Usage"])
    policy = POLICIES[st.sidebar.selectbox("Routing policy", list(POLICIES))]
    if view == "Usage":
        show_usage(state.requests)
        return

    if st.sidebar.button("New chat"):
        state.messages = []

    for message in state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    prompt = st.chat_input("Ask a question")
    if not prompt or not prompt.strip():
        return

    user_message = {"role": "user", "content": prompt}
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        try:
            with st.spinner("Waiting for the gateway…"):
                result = ask_gateway([*state.messages, user_message], policy)
        except RuntimeError as error:
            st.error(str(error))
            return
        answer = result["message"]
        state.messages.extend([user_message, answer])
        state.requests.append((prompt, result))
        st.markdown(answer["content"])
        st.caption(f"{result['tier'].title()} tier · {result['model']}")


if __name__ == "__main__":
    main()
