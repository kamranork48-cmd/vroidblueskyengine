import re
from urllib.parse import urlsplit


LOCAL_OLLAMA_HOSTS = {"localhost", "127.0.0.1", "::1"}
RAILWAY_PRIVATE_SUFFIX = ".railway.internal"
RAILWAY_OLLAMA_PORT = 11434
_DNS_LABEL = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


def validate_ollama_base_url(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("OLLAMA_BASE_URL must be an HTTP URL for an approved Ollama host")
    base_url = value.strip()
    if not base_url or any(character.isspace() for character in base_url):
        raise ValueError("OLLAMA_BASE_URL must be an HTTP URL for an approved Ollama host")

    try:
        parsed = urlsplit(base_url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("OLLAMA_BASE_URL is malformed") from exc

    if (
        parsed.scheme.lower() != "http"
        or not parsed.netloc
        or hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or parsed.netloc.endswith(":")
    ):
        raise ValueError("OLLAMA_BASE_URL must not include credentials, query parameters, fragments, or a path")

    hostname = hostname.lower()
    if hostname in LOCAL_OLLAMA_HOSTS:
        return base_url.rstrip("/")

    if hostname.endswith(RAILWAY_PRIVATE_SUFFIX):
        labels = hostname.split(".")
        if (
            len(labels) < 3
            or any(not _DNS_LABEL.fullmatch(label) for label in labels)
            or port != RAILWAY_OLLAMA_PORT
        ):
            raise ValueError("Railway private Ollama URLs must use a valid .railway.internal host on port 11434")
        return base_url.rstrip("/")

    raise ValueError("OLLAMA_BASE_URL host must be localhost or a Railway .railway.internal host")
