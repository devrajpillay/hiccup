"""Serve the UI with an isolated app bridge: python tests/preview_ui.py.

No real providers, microphone, user files, or native actions are used.
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / 'web'), **kwargs)

    def do_GET(self):
        if self.path == '/':
            page = (ROOT / 'web/index.html').read_text()
            script = (ROOT / 'tests/fixtures/bridge.js').read_text()
            page = page.replace('<script src="app.js?v=2" defer></script>', '<script>' + script + '</script><script src="app.js?v=2" defer></script>')
            content = page.encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        else:
            super().do_GET()


if __name__ == '__main__':
    print('Isolated UI test at http://127.0.0.1:8767', flush=True)
    ThreadingHTTPServer(('127.0.0.1', 8767), Handler).serve_forever()
