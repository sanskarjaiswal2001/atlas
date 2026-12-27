"""Private dashboard for use from a trusted workstation or restricted tailnet."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address, ip_network
from pathlib import Path

from .snapshot import STATE


def run(host='127.0.0.1', port=8097, state=STATE):
    allowed = ip_network('127.0.0.0/8') if ip_address(host).is_loopback else ip_network('100.64.0.0/10')
    if ip_address(host) not in allowed:
        raise ValueError('requires loopback or tailnet address')
    routes = {'/': (Path(__file__).resolve().parents[1] / 'dashboard/index.html', 'text/html'),
              '/graph.json': (state / 'graph.json', 'application/json')}

    class Handler(BaseHTTPRequestHandler):
        timeout = 8

        def do_GET(self):
            if ip_address(self.client_address[0]) not in allowed or self.headers.get('Host') != f'{host}:{port}':
                return self.send_error(403)
            route = routes.get(self.path.split('?', 1)[0])
            if not route:
                return self.send_error(404)
            try:
                body = route[0].read_bytes()
            except OSError:
                return self.send_error(503)
            self.send_response(200)
            self.send_header('Content-Type', route[1] + '; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Content-Security-Policy', "default-src 'none'; connect-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'; base-uri 'none'")
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    ThreadingHTTPServer((host, port), Handler).serve_forever()
