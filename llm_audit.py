import json
import math
import sys
from datetime import datetime, timezone
from time import perf_counter
from urllib.error import HTTPError


def parse_prices(raw_prices):
    try:
        prices = json.loads(raw_prices)
        if isinstance(prices, dict) and all(
            isinstance(rates, list) and len(rates) == 2 and all(
                type(rate) in (int, float) and math.isfinite(rate) and rate >= 0
                for rate in rates
            )
            for rates in prices.values()
        ):
            return prices
    except (ValueError, OverflowError):
        pass
    raise ValueError("MODEL_PRICES_JSON must map model IDs to [input, output] prices.")


def usage_fields(prices, requested_model, reported_model, usage):
    input_tokens = usage.get("prompt_tokens")
    output_tokens = usage.get("completion_tokens")
    rates = prices.get(reported_model or requested_model)
    cost = None
    if rates and type(input_tokens) is int and type(output_tokens) is int:
        cost = (input_tokens * rates[0] + output_tokens * rates[1]) / 1_000_000
    return {
        "reported_model": reported_model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cost_usd": cost,
    }


def audit_call(path, prices, request_id, stage, route, model, provider,
               instructions, conversation, *, record=None):
    entry = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "request_id": request_id,
        "stage": stage,
        "route": route,
        "requested_model": model,
        **usage_fields(prices, model, None, {}),
    }

    def observe(reported_model, usage):
        entry.update(usage_fields(prices, model, reported_model, usage))

    start = perf_counter()
    try:
        answer = provider(model, instructions, conversation, observe)
    except Exception as error:
        entry["status"] = "error"
        entry["error_type"] = type(error).__name__
        if isinstance(error, HTTPError):
            entry["http_status"] = error.code
        raise
    else:
        entry["status"] = "ok"
        if stage == "router":
            decision = answer.strip().lower()
            if decision in ("cheap", "great"):
                entry["route"] = decision
            else:
                entry["status"] = "invalid_route"
        return answer
    finally:
        entry["latency_ms"] = round((perf_counter() - start) * 1000, 3)
        if record is not None:
            record(entry)
        if path is not None:
            try:
                with path.open("a", encoding="utf-8") as log:
                    log.write(json.dumps(entry) + "\n")
            except OSError:
                print(f"Could not write LLM audit log for {request_id}.", file=sys.stderr)
