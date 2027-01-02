import json
import threading
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ollama_url import validate_ollama_base_url


class OllamaError(RuntimeError):
    pass


_INFERENCE_LIMIT = threading.BoundedSemaphore(1)


REPLY_FORMAT = {
    "type": "object",
    "properties": {
        "reply": {"type": "string"},
    },
    "required": ["reply"],
    "additionalProperties": False,
}


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, file_pointer, code, message, headers, new_url):
        raise OllamaError("Ollama returned a redirect; redirects are not allowed")


def generate_chat_reply(
    messages: list[dict[str, str]],
    *,
    base_url: str,
    model: str,
    timeout_seconds: int,
) -> dict[str, str | bool]:
    try:
        base_url = validate_ollama_base_url(base_url)
    except ValueError as exc:
        raise OllamaError(str(exc)) from exc

    request = Request(
        f"{base_url}/api/chat",
        data=json.dumps(
            {
                "model": model,
                "messages": messages,
                "stream": False,
                "format": REPLY_FORMAT,
                "options": {"temperature": 0.6, "num_predict": 300},
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = build_opener(ProxyHandler({}), _NoRedirectHandler())
    try:
        with _INFERENCE_LIMIT:
            with opener.open(request, timeout=timeout_seconds) as response:
                result = json.loads(response.read().decode("utf-8"))
    except OllamaError:
        raise
    except HTTPError as exc:
        raise OllamaError(f"Ollama returned HTTP {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise OllamaError("Could not reach the Ollama service") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise OllamaError("Ollama returned an invalid response") from exc

    if not isinstance(result, dict) or not isinstance(result.get("message"), dict):
        raise OllamaError("Ollama returned an invalid response")
    content = result["message"].get("content")
    if not isinstance(content, str):
        raise OllamaError("Ollama response did not contain message text")
    try:
        parsed_content = json.loads(content)
    except json.JSONDecodeError as exc:
        raise OllamaError("Ollama model response was not valid JSON") from exc

    if not isinstance(parsed_content, dict):
        raise OllamaError("Ollama model response must be a JSON object")
    reply = parsed_content.get("reply")
    if not isinstance(reply, str):
        raise OllamaError("Ollama model response is missing the reply field")
    reply = reply.strip()
    if len(reply) > 500:
        raise OllamaError("Ollama model response exceeded the reply length limit")
    return {"reply": reply}
