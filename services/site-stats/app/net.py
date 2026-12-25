"""HTTP requests and secrets, for every source."""

import json
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request

SECRETS = pathlib.Path(os.environ.get("SECRETS_DIR", "/run/secrets"))
MAX_BYTES = 50 * 1024 * 1024
WAITS = (5, 30)


class Problem(Exception):
    """Something went wrong at a source. The text ends up in the database and on
    a dashboard, so it never holds a URL: Bing wants its key in there."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def secret(name):
    """The secret's value, or None if it isn't set up."""
    value = os.environ.get(name)
    if value is None:
        try:
            value = (SECRETS / name).read_text("utf-8")
        except OSError:
            return None
    return value.strip() or None


def error_text(body):
    """The message inside an API's error answer, in the shapes the sources use."""
    try:
        data = json.loads(body)
    except ValueError:
        return " ".join(body.decode("utf-8", "replace").split())[:200]
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    if isinstance(error, dict):
        return str(error.get("message", ""))[:300]
    errors = data.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        return str(errors[0].get("message", ""))[:300]
    return str(data.get("error_description") or data.get("Message") or error or "")[:300]


def fetch(url, *, data=None, headers=None, timeout=60, what=None):
    """The answer's bytes. Tries again when the source is busy or unreachable."""
    what = what or urllib.parse.urlsplit(url).hostname
    request = urllib.request.Request(url, data=data, headers={"User-Agent": "site-stats", **(headers or {})})
    for wait in (*WAITS, None):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise Problem(f"{what}: the answer is too large")
            return body
        except urllib.error.HTTPError as error:
            problem = Problem(f"{what}: {error.code} {error_text(error.read(100_000))}".strip(), error.code)
            again = error.code == 429 or error.code >= 500
        except OSError as error:
            reason = getattr(error, "reason", error)
            problem, again = Problem(f"{what}: no answer ({reason.__class__.__name__})"), True
        if wait is None or not again:
            raise problem
        time.sleep(wait)


def fetch_json(url, *, body=None, headers=None, **options):
    headers = dict(headers or {})
    if body is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(body).encode()
    answer = fetch(url, data=body, headers=headers, **options)
    try:
        return json.loads(answer)
    except ValueError:
        host = options.get("what") or urllib.parse.urlsplit(url).hostname
        raise Problem(f"{host}: the answer is not JSON") from None
