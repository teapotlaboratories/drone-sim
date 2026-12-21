"""Serve the page, and never let a browser show a stale one.                    (SIM-52)

WHY THIS EXISTS INSTEAD OF `python3 -m http.server`
---------------------------------------------------
That server sends `Last-Modified` and no `Cache-Control`, so a browser is free to apply its
own heuristic freshness and serve a cached copy without revalidating. Measured: the joystick
overlay shipped, the server was serving it -- `curl` confirmed `joy-toggle` in the HTML -- and
the operator's browser still showed the previous page. The bug report was "I don't see it",
which is exactly as much information as a stale cache ever gives you.

For a page that flies an aircraft, a stale copy is worse than a slow one: the buttons on
screen may not match the commands the node accepts, and the mismatch is silent. So every
response says `no-store`.

`no-store` rather than `no-cache`: no-cache still permits storing and revalidating, and the
revalidation is what was not happening. This page is a few hundred KB on loopback or a local
overlay; there is nothing to save.

The vendored roslib is included in that. It changes only when its pin changes, but singling it
out would mean one asset that can go stale while the rest cannot -- a rule with an exception is
the kind nobody remembers.
"""

import argparse
import functools
import http.server
import sys


class NoStoreHandler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()

    def log_message(self, fmt, *args):
        # One line per asset per reload is noise in the launch log, and the launch log is
        # where a real failure has to be visible.
        pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Static server for the drone-sim web interface.")
    ap.add_argument("port", type=int)
    ap.add_argument("--bind", default="127.0.0.1")
    ap.add_argument("--directory", required=True)
    a = ap.parse_args(argv)

    handler = functools.partial(NoStoreHandler, directory=a.directory)
    with http.server.ThreadingHTTPServer((a.bind, a.port), handler) as httpd:
        print(f"webui page: http://{a.bind}:{a.port}/ from {a.directory} (no-store)", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
