"""Bounded retries for the daily monitor. The pre-install probe needs stdlib only."""
import http.client
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

DELAYS = (5, 15, 45)
TRANSIENT = {408, 429, 500, 502, 503, 504}
CLI_HTTP = re.compile(r"(?:HTTP(?:/\S+)?|requested URL returned error)[ :]+(\d{3})\b", re.I)
CLI_NETWORK = re.compile(
    r"could not resolve host|connection (?:reset|timed out|refused)|"
    r"i/o timeout|unexpected EOF|TLS handshake timeout|"
    r"temporary failure in name resolution|failed to connect to github.com|"
    r"remote end hung up unexpectedly|HTTP/2 stream .* was not closed cleanly",
    re.I,
)


def retry(operation, label):
    for attempt in range(len(DELAYS) + 1):
        try:
            return operation()
        except (OSError, http.client.IncompleteRead, subprocess.CalledProcessError) as exc:
            delay = DELAYS[attempt] if attempt < len(DELAYS) else None
            if isinstance(exc, urllib.error.HTTPError):
                headers = exc.headers or {}
                hint = headers.get("Retry-After")
                limited = exc.code == 403 and (hint or headers.get("X-RateLimit-Remaining") == "0")
                if exc.code not in TRANSIENT and not limited:
                    raise
                exc.close()
                if delay and hint and hint.isdigit():
                    delay = max(delay, int(hint))
                reason = f"HTTP {exc.code}"
            elif isinstance(exc, subprocess.CalledProcessError):
                message = exc.stderr or ""
                status = CLI_HTTP.search(message)
                if status:
                    if int(status[1]) not in TRANSIENT:
                        raise
                elif not CLI_NETWORK.search(message):
                    raise
                reason = "temporary GitHub transport error"
            else:
                cause = exc.reason if isinstance(exc, urllib.error.URLError) else exc
                if not isinstance(cause, (TimeoutError, ConnectionError, socket.gaierror,
                                          http.client.IncompleteRead)):
                    raise
                reason = type(cause).__name__
            if delay is None or delay > 120:
                print(f"{label}: {reason}, retry budget exhausted", file=sys.stderr)
                raise
            print(f"{label}: {reason}, retry {attempt+1}/{len(DELAYS)} in {delay}s",
                  file=sys.stderr, flush=True)
            time.sleep(delay)


def read_bytes(request):
    def fetch():
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read()
    return retry(fetch, "GitHub download")
