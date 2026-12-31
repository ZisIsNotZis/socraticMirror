"""Single-server transport shared by project experiments."""
import http.client
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request

if __package__:
    from .model import MODEL
else:
    from model import MODEL

ENDPOINTS = tuple(host.strip() for host in os.environ.get("MIRROR_HOSTS", "").split(",") if host.strip())


_preferred = 0
_preferred_lock = threading.Lock()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def complete(body, key, *, cancel=None):
    global _preferred
    if json.loads(body).get('model') != MODEL:
        raise ValueError(f'Only the current deployment ({MODEL}) may be requested')
    if not ENDPOINTS or any(not all(c.isascii() and (c.isalnum() or c in '.-') for c in h) for h in ENDPOINTS):
        raise ValueError('Set MIRROR_HOSTS to a trusted host name without protocol or port')
    token = os.environ['MIRROR_API_KEY']
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _NoRedirect())
    with _preferred_lock:
        start = _preferred
    attempt = 0
    while True:
        index = (start + attempt) % len(ENDPOINTS)
        host = ENDPOINTS[index]
        request = urllib.request.Request(
            f'http://{host}:8080/v1/chat/completions', body,
            {'Content-Type': 'application/json', 'Authorization': 'Bearer '+token,
             'Idempotency-Key': key})
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Request cancelled")
        try:
            with opener.open(request, timeout=7200) as response:
                result = json.load(response)
                with _preferred_lock:
                    _preferred = index
                return result
        except urllib.error.HTTPError as error:
            if error.code not in (408, 425, 429, 500, 502, 503, 504):
                error.msg = f'HTTP {error.code}'
                error.close()
                raise
            reason = error.code
            error.close()
        except (OSError, http.client.IncompleteRead) as error:
            cause = getattr(error, "reason", error)
            reason = type(cause).__name__
        ceiling = min(300, 2 ** min(attempt, 9))
        delay = random.uniform(ceiling / 2, ceiling)
        # Keep diagnostics limited to the configured host and transport/status code.
        print(host, reason, 'retry in', round(delay, 1), file=sys.stderr, flush=True)
        if cancel is None:
            time.sleep(delay)
        elif cancel.wait(delay):
            raise InterruptedError("Request cancelled")
        attempt += 1
