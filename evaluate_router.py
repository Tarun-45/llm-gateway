import argparse
import json
import os
import re
import time
from pathlib import Path
from statistics import mean
from urllib.error import HTTPError, URLError

from llm_audit import usage_fields, parse_prices
from router import ROUTING_INSTRUCTIONS, answer_question, call_model

POLICIES = ("cheap", "great", "auto")
# Each task has either an exact reference or a rubric for independent human review.
TASKS = (
    ("definition", "What does AI stand for? Reply with the full term only.",
     "artificial intelligence", None),
    ("http", "What does HTTP stand for? Reply with the full term only.",
     "hypertext transfer protocol", None),
    ("python", "What Python keyword defines a function? Reply with one word.",
     "def", None),
    ("json", "What does JSON stand for? Reply with the full term only.",
     "javascript object notation", None),
    ("math", "What is 8 times 9? Reply with the number only.", "72", None),
    ("binary", "Convert binary 101101 to decimal. Reply with the number only.", "45", None),
    ("probability", "A bag has 3 red and 2 blue balls. Draw two without replacement. "
     "What is the probability both are red? Give only a reduced fraction.", "3/10", None),
    ("logic", "A is older than B. C is younger than B. D is older than A. "
     "Name the youngest person. Reply with the letter only.", "c", None),
    ("python_trace", "What is printed? Reply with the integer only.\n"
     "x = [1, 2, 3]\ny = x\nx = x + [4]\ny.append(5)\nprint(len(x) + len(y))",
     "8", None),
    ("sql_reasoning", "A LEFT JOIN starts with 3 rows. Two rows each match 2 right rows "
     "and the third matches none. How many output rows? Reply with the number only.",
     "5", None),
    ("dedupe_code", "Write a Python function that removes duplicates from a list of strings "
     "while preserving order.",
     None, "Returns first occurrence order, handles empty input, and uses runnable Python."),
    ("debug_code", "Fix this Python function so calls no longer share the default list. "
     "Preserve explicit lists.\ndef add(x, values=[]):\n    values.append(x)\n    return values",
     None, "Uses a fresh list by default, preserves explicit lists, and appends the value."),
)


def normalized(text):
    return re.sub(r"\s+", " ", text.strip().strip("`").strip().rstrip(".")).lower()


def simulate(model, instructions, conversation, observe):
    question = conversation[-1]["content"]
    task = next(task for task in TASKS if task[1] == question)
    position = TASKS.index(task)
    if instructions == ROUTING_INSTRUCTIONS:
        answer = "great" if position >= 6 else "cheap"
        observe(model, {"prompt_tokens": 90, "completion_tokens": 2})
        return answer
    answer = task[2] or "Simulated answer. Use a live run for human review."
    if model == "demo-cheap" and position in (6, 8):
        answer = "0"
    observe(model, {"prompt_tokens": 50, "completion_tokens": 15})
    return answer


def run_task(task, policy, provider, router_model, models, prices):
    task_id, question, expected, rubric = task
    attempts = []

    def tracked(model, instructions, conversation):
        start = time.perf_counter()
        entry = {"stage": "router" if instructions == ROUTING_INSTRUCTIONS else "answer",
                 "requested_model": model, "reported_model": None,
                 "input_tokens": None, "output_tokens": None, "cost_usd": None}
        attempts.append(entry)

        def observe(reported_model, usage):
            entry.update(usage_fields(prices, model, reported_model, usage))

        try:
            answer = provider(model, instructions, conversation, observe)
        except HTTPError as error:
            entry["status"] = f"HTTP {error.code}"
            raise
        except (URLError, TimeoutError, ValueError, KeyError, TypeError, IndexError) as error:
            entry["status"] = type(error).__name__
            raise
        else:
            entry["status"] = "ok"
            return answer
        finally:
            entry["latency_ms"] = round((time.perf_counter() - start) * 1000, 3)

    start = time.perf_counter()
    route = answer = error = None
    try:
        route, _, answer = answer_question(question, [], tracked, router_model, models,
                                           policy=policy, fallback=False)
    except HTTPError as failure:
        error = f"HTTP {failure.code}"
    except (URLError, TimeoutError, ValueError, KeyError, TypeError, IndexError) as failure:
        error = type(failure).__name__

    return {"task": task_id, "question": question, "route": route, "answer": answer,
            "expected": expected, "review_rubric": rubric, "error": error,
            "passed": None if expected is None else bool(answer and normalized(answer) == expected),
            "latency_ms": round((time.perf_counter() - start) * 1000, 3),
            "attempts": attempts}


def evaluate(provider, router_model, models, prices):
    report = {policy: [] for policy in POLICIES}
    # Rotate order so the same policy does not always run first.
    for index, task in enumerate(TASKS):
        order = index % len(POLICIES)
        for policy in POLICIES[order:] + POLICIES[:order]:
            report[policy].append(run_task(task, policy, provider, router_model, models, prices))

    summary = {}
    for policy, rows in report.items():
        exact = [row for row in rows if row["passed"] is not None]
        attempts = [attempt for row in rows for attempt in row["attempts"]]
        unknown = sum(attempt["cost_usd"] is None for attempt in attempts)
        known_cost = sum(attempt["cost_usd"] or 0 for attempt in attempts)
        summary[policy] = {
            "exact_passed": sum(row["passed"] for row in exact),
            "exact_tasks": len(exact),
            "manual_review_tasks": len(rows) - len(exact),
            "request_errors": sum(row["error"] is not None for row in rows),
            "mean_latency_ms": round(mean(row["latency_ms"] for row in rows), 3),
            "known_total_cost_usd": round(known_cost, 8),
            "mean_total_cost_usd": None if unknown else round(known_cost / len(rows), 8),
            "attempts_missing_cost": unknown,
        }
    return summary, report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--output", default="routing-results.json")
    args = parser.parse_args()
    if args.live:
        required = ("LLM_BASE_URL", "LLM_API_KEY", "ROUTER_MODEL", "CHEAP_MODEL", "GREAT_MODEL")
        missing = [name for name in required if not os.environ.get(name, "").strip()]
        if missing:
            parser.error("Set " + ", ".join(missing))
        router_model = os.environ["ROUTER_MODEL"]
        models = {"cheap": os.environ["CHEAP_MODEL"], "great": os.environ["GREAT_MODEL"]}
        if models["cheap"] == models["great"]:
            parser.error("Choose distinct cheap and great model IDs.")
        try:
            prices = parse_prices(os.environ.get("MODEL_PRICES_JSON", "{}"))
        except ValueError as error:
            parser.error(str(error))

        def provider(model, instructions, conversation, observe):
            return call_model(os.environ["LLM_BASE_URL"], os.environ["LLM_API_KEY"],
                              model, instructions, conversation, observe)
    else:
        router_model = "demo-cheap"
        models = {"cheap": "demo-cheap", "great": "demo-great"}
        prices = {"demo-cheap": [0.1, 0.4], "demo-great": [2, 8]}
        provider = simulate

    summary, details = evaluate(provider, router_model, models, prices)
    mode = "live" if args.live else "simulated"
    result = {"mode": mode, "models": {"router": router_model, **models},
              "rates_usd_per_million": prices, "summary": summary, "details": details}
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mode": mode, "summary": summary}, indent=2))


if __name__ == "__main__":
    main()
