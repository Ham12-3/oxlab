"""HTTP fixtures for the private Compose network."""

import argparse
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TARGET_HOST = "proxy-test-target"
PORT = 8080
PROBE_PATH = "/probe"
PROBE_URL = f"http://{TARGET_HOST}:{PORT}{PROBE_PATH}"
PROBE_BODY = b"relay-probe-ok\n"
FIXTURE_HEADER = "X-Relay-Fixture"
PROXY_NAMES = ("proxy-a", "proxy-b")


class ProbeHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != PROBE_PATH:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(PROBE_BODY)))
        self.end_headers()
        self.wfile.write(PROBE_BODY)


class ProxyHandler(BaseHTTPRequestHandler):
    fixture_name: str

    def do_GET(self) -> None:
        if self.path != PROBE_URL:
            self.send_error(403, "Only the local probe URL is supported")
            return

        connection = HTTPConnection(TARGET_HOST, PORT, timeout=2)
        try:
            connection.request("GET", PROBE_PATH)
            with connection.getresponse() as upstream:
                body = upstream.read(len(PROBE_BODY) + 1)
                status = upstream.status
        except (OSError, HTTPException):
            self.send_error(502, "Local probe target unavailable")
            return
        finally:
            connection.close()

        self.send_response(status)
        self.send_header(FIXTURE_HEADER, self.fixture_name)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("service", choices=(TARGET_HOST, *PROXY_NAMES))
    service: str = parser.parse_args().service
    handler: type[BaseHTTPRequestHandler]
    if service == TARGET_HOST:
        handler = ProbeHandler
    else:
        ProxyHandler.fixture_name = service
        handler = ProxyHandler

    with ThreadingHTTPServer(("0.0.0.0", PORT), handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
