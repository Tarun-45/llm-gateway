import io
import json
import unittest
from unittest.mock import MagicMock, patch

from gateway import main, serve
from router import ANSWER_INSTRUCTIONS, ROUTING_INSTRUCTIONS


class GatewayTests(unittest.TestCase):
    def test_default_command_opens_question_prompt(self):
        with patch("sys.argv", ["gateway.py"]), patch("gateway.interactive_main", return_value=0) as ask:
            self.assertEqual(main(), 0)
        ask.assert_called_once_with()

    def test_http_routes_and_answers_an_ordinary_question(self):
        calls = []

        def ask_model(model, instructions, conversation):
            calls.append((model, instructions, conversation[-1]["content"]))
            return "cheap" if model == "router-model" else "An API lets software communicate."

        models = {"cheap": "cheap-model", "great": "great-model"}
        with patch("gateway.ThreadingHTTPServer") as server:
            serve(ask_model, "router-model", models, 8000)
        handler = server.call_args.args[1]

        body = json.dumps({"messages": [{"role": "user", "content": "What is an API?"}]}).encode()
        request = MagicMock()
        request.makefile.return_value = io.BytesIO(
            f"POST /v1/chat HTTP/1.0\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
        )
        handler(request, ("127.0.0.1", 12345), server)
        response = b"".join(call.args[0] for call in request.sendall.call_args_list)
        headers, payload = response.split(b"\r\n\r\n", 1)
        self.assertTrue(headers.startswith(b"HTTP/1.0 200"))
        result = json.loads(payload)
        self.assertEqual(result["tier"], "cheap")
        self.assertEqual(result["message"]["content"], "An API lets software communicate.")
        self.assertEqual(calls, [
            ("router-model", ROUTING_INSTRUCTIONS, "What is an API?"),
            ("cheap-model", ANSWER_INSTRUCTIONS, "What is an API?"),
        ])


if __name__ == "__main__":
    unittest.main()
