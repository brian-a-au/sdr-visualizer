import pytest

from sdr_visualizer.core.workspace_usage import MAX_REQUEST_ATTEMPTS
from sdr_visualizer.usage.transport import MAX_TRANSFER_BYTES, BoundedTransport, TransportError


def test_routes_reject_other_hosts():
    transport = BoundedTransport("cja")
    with pytest.raises(TransportError):
        transport.validate_route("GET", "https://evil.invalid/data/projects")
    assert transport.request_attempts == 0


def test_routes_encode_identifiers():
    assert BoundedTransport("cja").route_url("project", "a/b") == (
        "https://cja.adobe.io/projects/a%2Fb"
    )


class FakeResponse:
    def __init__(self, body=b'{"ok":true}', status=200, headers=None):
        self.status_code, self.headers = status, headers or {}
        self.body, self.closed = body, False

    def iter_content(self, chunk_size):
        for offset in range(0, len(self.body), chunk_size):
            yield self.body[offset : offset + chunk_size]

    def close(self):
        self.closed = True


@pytest.mark.parametrize("status", [401, 403, 404, 302, 400])
def test_status_precedes_bad_json(monkeypatch, status):
    import requests

    monkeypatch.setattr(
        requests.Session, "request", lambda *a, **kw: FakeResponse(b"secret body", status)
    )
    with BoundedTransport("cja") as transport:
        with pytest.raises(TransportError) as error:
            transport.get_json(transport.route_url("projects"))
        assert error.value.status == status
        assert "secret" not in str(error.value)
        assert transport.request_attempts == 1


def test_retries_and_forced_request_options(monkeypatch):
    import requests

    calls = []

    def fake(session, method, url, **kw):
        calls.append(kw)
        assert session.trust_env is False
        assert session.adapters["https://"].max_retries.total == 0
        return FakeResponse(status=503 if len(calls) == 1 else 200)

    monkeypatch.setattr(requests.Session, "request", fake)
    with BoundedTransport("cja") as transport:
        result = transport.get_json(transport.route_url("projects"))
        assert result.data == {"ok": True}
        assert result.received_at.endswith("Z")
        assert transport.request_attempts == 2
    assert calls[0]["timeout"] == (5, 15)
    assert calls[0]["verify"] is True
    assert calls[0]["allow_redirects"] is False
    assert calls[0]["stream"] is True


@pytest.mark.parametrize(
    "body",
    [b'{"a":1,"a":2}', b"NaN", b'"\\ud800"', b"\xff", b"{}" * 1100000, b'{"error":"secret"}'],
)
def test_response_bounds(monkeypatch, body):
    import requests

    monkeypatch.setattr(requests.Session, "request", lambda *a, **kw: FakeResponse(body))
    with BoundedTransport("cja") as transport, pytest.raises(TransportError):
        transport.get_json(transport.route_url("projects"))


def test_request_exception_count_and_guard_restoration(monkeypatch):
    import requests

    def fake(*a, **kw):
        raise RuntimeError("secret")

    monkeypatch.setattr(requests.Session, "request", fake)
    with BoundedTransport("cja") as transport:
        with pytest.raises(TransportError, match="transport failed"):
            transport.get_json(transport.route_url("projects"))
        assert transport.request_attempts == 1
    assert requests.Session.request is fake


def _flaky(monkeypatch, *replies):
    """Answer each request with the next reply; an exception is raised."""
    import requests

    calls = []

    def fake(session, method, url, **kw):
        reply = replies[len(calls)]
        calls.append(method)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(requests.Session, "request", fake)
    return calls


class BrokenBody(FakeResponse):
    """A response whose connection drops while the body arrives."""

    def iter_content(self, chunk_size):
        import requests

        yield b'{"ok"'
        raise requests.exceptions.ChunkedEncodingError("secret")


@pytest.mark.parametrize("error", ["ConnectionError", "ConnectTimeout", "ReadTimeout", "body"])
def test_one_network_error_is_retried(monkeypatch, error):
    import requests

    first = BrokenBody() if error == "body" else getattr(requests.exceptions, error)("secret")
    _flaky(monkeypatch, first, FakeResponse())
    with BoundedTransport("cja") as transport:
        assert transport.get_json(transport.route_url("projects")).data == {"ok": True}
        assert transport.request_attempts == 2


def test_a_second_network_error_stops_the_request(monkeypatch):
    import requests

    _flaky(monkeypatch, *[requests.exceptions.ConnectionError("secret")] * 2)
    with BoundedTransport("cja") as transport:
        with pytest.raises(TransportError, match="transport failed") as error:
            transport.get_json(transport.route_url("projects"))
        assert "secret" not in str(error.value)
        assert transport.request_attempts == 2


def test_a_certificate_error_is_not_retried(monkeypatch):
    import requests

    _flaky(monkeypatch, requests.exceptions.SSLError("secret"))
    with BoundedTransport("cja") as transport:
        with pytest.raises(TransportError):
            transport.get_json(transport.route_url("projects"))
        assert transport.request_attempts == 1


def test_a_network_error_close_to_the_deadline_is_not_retried(monkeypatch):
    import requests

    _flaky(monkeypatch, requests.exceptions.ReadTimeout("secret"))
    with BoundedTransport("cja", deadline_seconds=15) as transport:
        with pytest.raises(TransportError):
            transport.get_json(transport.route_url("projects"))
        assert transport.request_attempts == 1


def test_attempt_limit(monkeypatch):
    import requests

    monkeypatch.setattr(requests.Session, "request", lambda *a, **kw: pytest.fail("sent"))
    with BoundedTransport("cja") as transport:
        transport.request_attempts = MAX_REQUEST_ATTEMPTS
        with pytest.raises(TransportError, match="budget"):
            transport.get_json(transport.route_url("projects"))


@pytest.mark.parametrize(
    "url",
    [
        "https://cja.adobe.io/projects/%2E%2E",
        "https://cja.adobe.io/projects/..",
        "https://cja.adobe.io/projects?a=1",
        "https://cja.adobe.io:443/projects",
        "http://cja.adobe.io/projects",
        "https://evil@cja.adobe.io/projects",
        "https://cja.adobe.io/projects#x",
    ],
)
def test_forbidden_routes(url):
    with pytest.raises(TransportError):
        BoundedTransport("cja").validate_route("GET", url)


@pytest.mark.parametrize("status,delay", [(429, "6"), (500, "-1"), (503, "NaN"), (502, "bad")])
def test_retry_limits(monkeypatch, status, delay):
    import requests

    monkeypatch.setattr(
        requests.Session,
        "request",
        lambda *a, **kw: FakeResponse(status=status, headers={"Retry-After": delay}),
    )
    with BoundedTransport("cja") as transport:
        with pytest.raises(TransportError):
            transport.get_json(transport.route_url("projects"))
        assert transport.request_attempts == 1


@pytest.mark.parametrize("kind", ["none", "date"])
def test_rate_limit_waits_before_the_one_retry(monkeypatch, kind):
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    import requests

    from sdr_visualizer.usage import transport as module

    when = format_datetime(datetime.now(UTC) + timedelta(seconds=4), usegmt=True)
    headers = {} if kind == "none" else {"Retry-After": when}
    replies = [FakeResponse(status=429, headers=headers), FakeResponse()]
    waits = []
    monkeypatch.setattr(requests.Session, "request", lambda *a, **kw: replies.pop(0))
    monkeypatch.setattr(module.time, "sleep", waits.append)
    with BoundedTransport("cja") as transport:
        assert transport.get_json(transport.route_url("projects")).status == 200
        assert transport.request_attempts == 2
    assert len(waits) == 1
    assert 1 < waits[0] <= 5


def test_json_structure_bounds():
    from sdr_visualizer.usage.transport import decode_json

    for body, kwargs in [
        (b"[[[]]]", {"max_depth": 1}),
        (b"[1,2,3]", {"max_nodes": 2}),
        (b"1e999", {}),
    ]:
        with pytest.raises(TransportError):
            decode_json(body, **kwargs)


def test_aa_routes_and_company_header(monkeypatch):
    import requests

    monkeypatch.setattr(requests.Session, "request", lambda *a, **kw: FakeResponse())
    with BoundedTransport("aa", "company") as transport:
        assert transport.route_url("discovery") == "https://analytics.adobe.io/discovery/me"
        url = transport.route_url("suite", "virtual")
        with pytest.raises(TransportError, match="Company"):
            transport.get_json(url)
        assert transport.get_json(url, {"x-proxy-global-company-id": "company"}).status == 200


def test_total_transfer_limit(monkeypatch):
    import requests

    monkeypatch.setattr(requests.Session, "request", lambda *a, **kw: FakeResponse())
    with BoundedTransport("cja") as transport:
        transport.transferred_bytes = MAX_TRANSFER_BYTES
        with pytest.raises(TransportError, match="transfer budget"):
            transport.get_json(transport.route_url("projects"))


def test_invalid_context_and_inactive_guard():
    with pytest.raises(ValueError):
        BoundedTransport("bad")
    with pytest.raises(ValueError):
        BoundedTransport("aa")
    transport = BoundedTransport("cja")
    with pytest.raises(TransportError):
        transport.route_url("bad")
    with pytest.raises(TransportError):
        transport.route_url("project")
    with pytest.raises(RuntimeError):
        transport.get_json(transport.route_url("projects"))
    with transport, pytest.raises(RuntimeError):
        transport.__enter__()


@pytest.mark.parametrize("failure", ["status", "network"])
def test_oauth_never_retries(monkeypatch, failure):
    import requests

    from sdr_visualizer.usage.transport import TOKEN_URL

    network_error = requests.exceptions.ConnectionError("secret")
    _flaky(monkeypatch, FakeResponse(status=503) if failure == "status" else network_error)
    with BoundedTransport("cja") as transport:
        with pytest.raises(TransportError):
            requests.post(TOKEN_URL)
        assert transport.request_attempts == 1


def test_expired_budget_stops_before_send(monkeypatch):
    import requests

    monkeypatch.setattr(requests.Session, "request", lambda *a, **kw: pytest.fail("sent"))
    with BoundedTransport("cja", deadline_seconds=-1) as transport:
        with pytest.raises(TransportError):
            transport.get_json(transport.route_url("projects"))
        assert transport.request_attempts == 0


@pytest.mark.parametrize("identifier", ["../projects", "a/../../projects", "a\\..\\projects"])
def test_encoded_traversal_is_rejected(identifier):
    with pytest.raises(TransportError):
        BoundedTransport("cja").route_url("project", identifier)


def test_attempt_observer_precedes_send_even_when_transport_stalls(monkeypatch):
    import requests

    observed, sent = [], []

    def failure(*args, **kwargs):
        # Each attempt is reported before it is sent, the retry included.
        sent.append(len(observed))
        raise requests.Timeout("private transport detail")

    monkeypatch.setattr(requests.Session, "request", failure)
    with BoundedTransport("cja", on_attempt=observed.append) as transport:
        with pytest.raises(TransportError):
            transport.get_json(transport.route_url("projects"))
        assert observed == sent == [1, 2]
        transport.request_attempts = MAX_REQUEST_ATTEMPTS
        with pytest.raises(TransportError):
            transport.get_json(transport.route_url("projects"))
    assert observed == sent == [1, 2]


def test_requests_share_one_connection_and_keep_no_cookies(monkeypatch):
    """A new connection for each of up to 1,280 requests takes most of the time of a run."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    import requests

    connections, cookies = [], []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            connections.append(self.client_address)
            super().setup()

        def do_GET(self):
            cookies.append(self.headers.get("Cookie"))
            body = b'{"ok":true}'
            self.send_response(200)
            self.send_header("Set-Cookie", "tracking=1; Path=/")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    send = requests.adapters.HTTPAdapter.send

    def send_to_the_local_server(self, request, **kw):
        request.url = f"http://127.0.0.1:{server.server_port}/"
        return send(self, request, **kw)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send_to_the_local_server)
    try:
        with BoundedTransport("cja") as transport:
            for _ in range(3):
                assert transport.get_json(transport.route_url("projects")).data == {"ok": True}
    finally:
        server.shutdown()
        server.server_close()
    assert len(connections) == 1
    assert cookies == [None, None, None]
