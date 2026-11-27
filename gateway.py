import argparse
import hmac
import json
import os
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from uuid import uuid4

from llm_audit import audit_call, parse_prices
from router import answer_question, call_model, main as interactive_main


WEB_ROOT = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/chat.js": ("chat.js", "text/javascript; charset=utf-8"),
}


def serve(ask_model, router_model, answer_models, port, host="127.0.0.1", access_code="", *, prices=None):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                return self.reply(200, {"status": "ok"})
            if self.path == "/config":
                return self.reply(200, {"access_code_required": bool(access_code)})
            asset = ASSETS.get(self.path)
            if asset is None:
                return self.reply(404, {"error": "Unknown endpoint"})
            filename, content_type = asset
            self.write_response(200, (WEB_ROOT / filename).read_bytes(), content_type)

        def do_POST(self):
            if self.path != "/v1/chat":
                return self.reply(404, {"error": "Unknown endpoint"})
            supplied_code = self.headers.get("X-Chat-Access", "")
            if access_code and not hmac.compare_digest(
                supplied_code.encode("utf-8"), access_code.encode("utf-8")
            ):
                return self.reply(401, {"error": "Enter the correct access code and try again."})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    raise ValueError("Body must contain 1 to 65536 bytes")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Body must be a JSON object")
                messages = data.get("messages")
                if not isinstance(messages, list) or not messages:
                    raise ValueError("messages must be a non-empty array")
                for message in messages:
                    if (not isinstance(message, dict)
                            or message.get("role") not in ("user", "assistant")
                            or not isinstance(message.get("content"), str)):
                        raise ValueError("Each message needs a user or assistant role and text content")
                latest = messages[-1]
                if latest["role"] != "user" or not latest["content"].strip():
                    raise ValueError("The last message must contain a user question")
                policy = data.get("policy", "auto")
                policy = {"routed": "auto", "always-cheap": "cheap",
                          "always-strong": "great"}.get(policy, policy)
                if policy not in ("auto", "cheap", "great"):
                    raise ValueError("Unknown routing policy")
            except (ValueError, TypeError) as error:
                return self.reply(400, {"error": str(error)})

            request_id = uuid4().hex
            attempts = []

            def tracked(stage, route, model, instructions, conversation):
                return audit_call(
                    None, prices or {}, request_id, stage, route, model, ask_model,
                    instructions, conversation, record=attempts.append,
                )

            start = perf_counter()
            try:
                route, model, answer = answer_question(
                    latest["content"], messages[:-1], ask_model,
                    router_model, answer_models, policy=policy,
                    staged_model=tracked,
                )
            except HTTPError as error:
                self.log_error("Model provider returned HTTP %s", error.code)
                if error.code in (401, 403):
                    message = "The model provider denied access. Check LLM_API_KEY in Render."
                elif error.code == 429:
                    message = "The model provider reached its request limit. Try again later."
                elif error.code < 500:
                    message = f"The model provider rejected the request (HTTP {error.code})."
                else:
                    message = f"The model provider is temporarily unavailable (HTTP {error.code})."
                return self.reply(502, {"error": message})
            except (URLError, TimeoutError) as error:
                self.log_error("Model provider connection failed (%s)", type(error).__name__)
                return self.reply(502, {"error": "Could not reach the model provider. Try again."})
            except (ValueError, KeyError, IndexError, TypeError) as error:
                self.log_error("Invalid model provider response (%s)", type(error).__name__)
                return self.reply(502, {"error": "The model provider returned an invalid response."})

            costs = [attempt["cost_usd"] for attempt in attempts]
            return self.reply(200, {
                "message": {"role": "assistant", "content": answer},
                "tier": route,
                "model": model,
                "request_id": request_id,
                "latency_ms": round((perf_counter() - start) * 1000, 3),
                "cost_usd": None if None in costs else sum(costs),
                "attempts": attempts,
            })

        def reply(self, status, payload):
            self.write_response(status, json.dumps(payload).encode("utf-8"), "application/json")

        def write_response(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer((host, port), Handler) as server:
        print(f"Gateway listening on {host}:{server.server_port}", flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", choices=("ask", "serve"), default="ask")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=os.environ.get("PORT", "8000"))
    args = parser.parse_args()
    if args.command == "ask":
        return interactive_main()

    names = ("LLM_BASE_URL", "LLM_API_KEY", "ROUTER_MODEL", "CHEAP_MODEL", "GREAT_MODEL")
    missing = [name for name in names if not os.environ.get(name, "").strip()]
    if missing:
        parser.error("Set these environment variables first: " + ", ".join(missing))
    ask_model = partial(call_model, os.environ["LLM_BASE_URL"], os.environ["LLM_API_KEY"])
    answer_models = {"cheap": os.environ["CHEAP_MODEL"], "great": os.environ["GREAT_MODEL"]}
    access_code = os.environ.get("CHAT_ACCESS_CODE", "").strip()
    if args.host != "127.0.0.1" and not access_code:
        parser.error("Set CHAT_ACCESS_CODE before listening on a non-loopback address.")
    try:
        prices = parse_prices(os.environ.get("MODEL_PRICES_JSON", "{}"))
    except ValueError as error:
        parser.error(str(error))
    serve(ask_model, os.environ["ROUTER_MODEL"], answer_models, args.port, args.host, access_code, prices=prices)


if __name__ == "__main__":
    raise SystemExit(main())
