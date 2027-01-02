import json
import threading
import time
import unittest
from urllib.error import URLError
from unittest.mock import Mock, patch

from pydantic import ValidationError

from config import Settings
from ollama_client import OllamaError, _NoRedirectHandler, generate_chat_reply


def _response(content: bytes) -> Mock:
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = content
    return response


class OllamaClientTests(unittest.TestCase):
    def test_accepts_local_and_railway_private_urls(self) -> None:
        valid_urls = (
            "http://localhost:11434",
            "http://localhost:11435",
            "http://127.0.0.1:11434",
            "http://[::1]:11434",
            "http://ollama.railway.internal:11434",
            "http://ollama-prod.railway.internal:11434",
        )
        for url in valid_urls:
            with self.subTest(url=url):
                self.assertEqual(Settings(OLLAMA_BASE_URL=url).ollama_base_url, url)

    def test_accepts_railway_timeout_limit(self) -> None:
        settings = Settings(
            OLLAMA_BASE_URL="http://ollama.railway.internal:11434",
            OLLAMA_TIMEOUT_SECONDS=180,
        )
        self.assertEqual(settings.ollama_timeout_seconds, 180)

    def test_rejects_unsupported_ollama_urls(self) -> None:
        invalid_urls = (
            "https://localhost:11434",
            "http://api.example.com:11434",
            "http://203.0.113.4:11434",
            "http://localhost.evil.example:11434",
            "http://railway.internal:11434",
            "http://foo..railway.internal:11434",
            "http://ollama.railway.internal",
            "http://ollama.railway.internal:11435",
            "http://user:password@localhost:11434",
            "http://localhost:11434?token=secret",
            "http://localhost:11434#fragment",
            "http://localhost:11434/api",
            "http://localhost:",
            "http://[::1",
            "http://_ollama.railway.internal:11434",
        )
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaises(ValidationError):
                    Settings(OLLAMA_BASE_URL=url)

    def test_configuration_errors_do_not_echo_credentials(self) -> None:
        with self.assertRaises(ValidationError) as error:
            Settings(OLLAMA_BASE_URL="http://user:sensitive-value@localhost:11434")
        self.assertNotIn("sensitive-value", str(error.exception))

    def test_rejects_invalid_endpoint_before_sending_request(self) -> None:
        with patch("ollama_client.build_opener") as build_opener:
            with self.assertRaises(OllamaError):
                generate_chat_reply(
                    [{"role": "user", "content": "hello"}],
                    base_url="https://example.com",
                    model="llama3.2:3b",
                    timeout_seconds=10,
                )
        build_opener.assert_not_called()

    def test_private_endpoint_uses_api_chat_without_environment_proxies(self) -> None:
        opener = Mock()
        opener.open.return_value = _response(
            json.dumps({"message": {"content": json.dumps({"reply": "Hello!"})}}).encode()
        )

        with patch("ollama_client.build_opener", return_value=opener) as build_opener:
            result = generate_chat_reply(
                [{"role": "user", "content": "hello"}],
                base_url="http://ollama.railway.internal:11434",
                model="llama3.2:3b",
                timeout_seconds=180,
            )

        self.assertEqual(result, {"reply": "Hello!"})
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://ollama.railway.internal:11434/api/chat")
        self.assertEqual(opener.open.call_args.kwargs["timeout"], 180)
        proxy_handler = build_opener.call_args.args[0]
        self.assertEqual(proxy_handler.proxies, {})

    def test_requests_and_parses_structured_reply(self) -> None:
        opener = Mock()
        opener.open.return_value = _response(
            json.dumps({"message": {"content": json.dumps({"reply": "Hello!"})}}).encode()
        )

        with patch("ollama_client.build_opener", return_value=opener):
            result = generate_chat_reply(
                [{"role": "user", "content": "hello"}],
                base_url="http://127.0.0.1:11434",
                model="llama3.2:3b",
                timeout_seconds=10,
            )

        self.assertEqual(result, {"reply": "Hello!"})
        request = opener.open.call_args.args[0]
        self.assertEqual(
            json.loads(request.data)["format"]["required"],
            ["reply"],
        )

    def test_rejects_invalid_outer_json_response(self) -> None:
        opener = Mock()
        opener.open.return_value = _response(b"not json")
        with patch("ollama_client.build_opener", return_value=opener):
            with self.assertRaisesRegex(OllamaError, "invalid response"):
                generate_chat_reply(
                    [{"role": "user", "content": "hello"}],
                    base_url="http://localhost:11434",
                    model="llama3.2:3b",
                    timeout_seconds=10,
                )

    def test_rejects_invalid_model_json_response(self) -> None:
        opener = Mock()
        opener.open.return_value = _response(
            json.dumps({"message": {"content": "not json"}}).encode()
        )
        with patch("ollama_client.build_opener", return_value=opener):
            with self.assertRaisesRegex(OllamaError, "not valid JSON"):
                generate_chat_reply(
                    [{"role": "user", "content": "hello"}],
                    base_url="http://localhost:11434",
                    model="llama3.2:3b",
                    timeout_seconds=10,
                )

    def test_timeout_and_unavailable_service_are_reported(self) -> None:
        for failure in (TimeoutError(), URLError("offline")):
            with self.subTest(failure=type(failure).__name__):
                opener = Mock()
                opener.open.side_effect = failure
                with patch("ollama_client.build_opener", return_value=opener):
                    with self.assertRaisesRegex(OllamaError, "Could not reach"):
                        generate_chat_reply(
                            [{"role": "user", "content": "hello"}],
                            base_url="http://localhost:11434",
                            model="llama3.2:3b",
                            timeout_seconds=10,
                        )

    def test_redirects_are_rejected(self) -> None:
        handler = _NoRedirectHandler()
        with self.assertRaisesRegex(OllamaError, "redirect"):
            handler.redirect_request(None, None, 302, "Found", {}, "http://localhost/redirect")

    def test_only_one_inference_runs_at_a_time(self) -> None:
        state_lock = threading.Lock()
        active = 0
        maximum_active = 0

        class SlowResponse:
            def __enter__(self):
                nonlocal active, maximum_active
                with state_lock:
                    active += 1
                    maximum_active = max(maximum_active, active)
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                nonlocal active
                with state_lock:
                    active -= 1

            def read(self):
                time.sleep(0.03)
                return json.dumps(
                    {"message": {"content": json.dumps({"reply": "Hello!"})}}
                ).encode()

        opener = Mock()
        opener.open.side_effect = lambda *args, **kwargs: SlowResponse()
        barrier = threading.Barrier(2)
        errors = []

        def run_request() -> None:
            try:
                barrier.wait()
                generate_chat_reply(
                    [{"role": "user", "content": "hello"}],
                    base_url="http://localhost:11434",
                    model="llama3.2:3b",
                    timeout_seconds=10,
                )
            except Exception as exc:
                errors.append(exc)

        with patch("ollama_client.build_opener", return_value=opener):
            threads = [threading.Thread(target=run_request) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=2)

        self.assertTrue(all(not thread.is_alive() for thread in threads))
        self.assertEqual(errors, [])
        self.assertEqual(maximum_active, 1)


if __name__ == "__main__":
    unittest.main()
