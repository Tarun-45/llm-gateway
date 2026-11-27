import json
import logging
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import altair as alt
import streamlit as st


GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://127.0.0.1:8000").rstrip("/")
POLICIES = {"Automatic": "auto", "Cheap model": "cheap", "Strong model": "great"}
BENCHMARK_POLICIES = {"cheap": "Always Cheap", "great": "Always Strong", "auto": "Automatic"}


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


def show_response_details(result):
    st.text(f"Answer model  {result['model']}")
    tier, latency, cost = st.columns(3)
    tier.metric("Routing tier", result["tier"].title())
    latency.metric("Total latency", f"{result['latency_ms']:,.0f} ms")
    cost.metric("Estimated cost", format_cost(result["cost_usd"]))
    st.caption(f"Request ID {result['request_id']}")
    st.dataframe(result["attempts"], hide_index=True)


def show_answer(result):
    st.markdown(result["message"]["content"])
    with st.expander("Response details"):
        show_response_details(result)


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
            show_response_details(result)


def show_benchmark():
    st.header("Routing benchmark")
    report_path = Path(__file__).with_name("benchmark-results.json")
    if not report_path.is_file():
        st.info("No published benchmark run is available.")
        return
    report = json.loads(report_path.read_text(encoding="utf-8"))
    st.caption(
        f"Live gateway run · {report['completed_at'][:10]} UTC · "
        "Same prompts and fresh context for every policy"
    )
    rows = []
    for policy, label in BENCHMARK_POLICIES.items():
        scored = [task for task in report["details"][policy] if task["passed"] is not None]
        passed = sum(task["passed"] for task in scored)
        missing_costs = sum(task["cost_usd"] is None for task in scored)
        rows.append({
            "Policy": label,
            "Pass rate": passed / len(scored),
            "Passed": f"{passed}/{len(scored)}",
            "Recorded cost (USD)": round(sum(task["cost_usd"] or 0 for task in scored), 8),
            "Missing costs": missing_costs,
            "Request errors": sum(task["error"] is not None for task in scored),
        })

    st.caption(
        "The chart compares the 10 automatically scored tasks. Two code tasks require human "
        "review and are excluded from both axes. Recorded cost includes router calls when returned "
        "by the gateway. A missing cost makes that policy's total a lower bound."
    )
    chart = (
        alt.Chart(alt.Data(values=rows))
        .mark_circle(size=180, opacity=0.9)
        .encode(
            x=alt.X("Recorded cost (USD):Q", axis=alt.Axis(format="$.6f")),
            y=alt.Y("Pass rate:Q", axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1.05])),
            color=alt.Color("Policy:N", sort=list(BENCHMARK_POLICIES.values())),
            tooltip=[
                "Policy:N", "Passed:N", alt.Tooltip("Pass rate:Q", format=".0%"),
                alt.Tooltip("Recorded cost (USD):Q", format="$.8f"), "Missing costs:Q", "Request errors:Q",
            ],
        )
    )
    st.altair_chart(chart)
    st.table([
        {**row, "Pass rate": f"{row['Pass rate']:.0%}",
         "Recorded cost (USD)": f"${row['Recorded cost (USD)']:.8f}"}
        for row in rows
    ])

    strong, automatic = rows[1:]
    strong_cost = strong["Recorded cost (USD)"]
    gap = (automatic["Pass rate"] - strong["Pass rate"]) * 100
    if strong_cost and not (strong["Missing costs"] or automatic["Missing costs"]):
        change = (automatic["Recorded cost (USD)"] / strong_cost - 1) * 100
        st.write(f"Automatic vs. Always Strong · {change:+.1f}% cost · {gap:+.0f} percentage points in pass rate")
    elif strong_cost and not strong["Missing costs"] and automatic["Recorded cost (USD)"] > strong_cost:
        change = (automatic["Recorded cost (USD)"] / strong_cost - 1) * 100
        st.write(
            f"Automatic vs. Always Strong · at least {change:.1f}% higher cost · "
            f"{gap:+.0f} percentage points in pass rate"
        )
    else:
        st.info("A complete cost comparison against Always Strong needs a run with all costs recorded.")


def main():
    st.set_page_config(page_title="LLM Gateway")
    st.title("LLM Gateway")
    state = st.session_state
    state.setdefault("requests", [])
    state.setdefault("chat_start", len(state.requests) - len(state.get("messages", [])) // 2)

    view = st.sidebar.radio("View", ["Chat", "Usage", "Benchmark"])
    policy = POLICIES[st.sidebar.selectbox("Routing policy", list(POLICIES))]
    if view == "Benchmark":
        show_benchmark()
        return
    if view == "Usage":
        show_usage(state.requests)
        return

    if st.sidebar.button("New chat"):
        state.chat_start = len(state.requests)

    history = []
    for question, result in state.requests[state.chat_start:]:
        history.extend([{"role": "user", "content": question}, result["message"]])
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            show_answer(result)

    prompt = st.chat_input("Ask a question")
    if not prompt or not prompt.strip():
        return

    user_message = {"role": "user", "content": prompt}
    with st.chat_message("user"):
        st.markdown(prompt)
    with st.chat_message("assistant"):
        try:
            with st.spinner("Waiting for the gateway…"):
                result = ask_gateway([*history, user_message], policy)
        except RuntimeError as error:
            st.error(str(error))
            return
        state.requests.append((prompt, result))
        show_answer(result)


if __name__ == "__main__":
    main()
