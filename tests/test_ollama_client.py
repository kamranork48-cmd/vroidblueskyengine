import json
import unittest
from unittest.mock import Mock, patch

from ollama_client import OllamaError, generate_chat_reply


class OllamaClientTests(unittest.TestCase):
    def test_rejects_non_loopback_model_servers(self) -> None:
        with self.assertRaises(OllamaError):
            generate_chat_reply(
                [{"role": "user", "content": "hello"}],
                base_url="https://example.com",
                model="llama3.2:3b",
                timeout_seconds=10,
            )

    def test_rejects_credentials_on_local_url(self) -> None:
        with self.assertRaises(OllamaError):
            generate_chat_reply(
                [{"role": "user", "content": "hello"}],
                base_url="http://user:password@127.0.0.1:11434",
                model="llama3.2:3b",
                timeout_seconds=10,
            )

    def test_requests_and_parses_structured_reply(self) -> None:
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = json.dumps(
            {"message": {"content": json.dumps({"reply": "Hello!"})}}
        ).encode()
        opener = Mock()
        opener.open.return_value = response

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


if __name__ == "__main__":
    unittest.main()
