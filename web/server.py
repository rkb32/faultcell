"""Local web demo: the operator chatbot and the paper check. Listens on 127.0.0.1 only.

Usage: python web/server.py [--port 8000]
"""
import argparse
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import matcher
import paper_check

HOST = "127.0.0.1"
MAX_BODY = 200_000
CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'nonce-upload'; form-action 'self'; "
       "frame-ancestors 'none'; base-uri 'none'")
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>faultcell demo</title>
<style>body{{font:16px system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem}}
input[type=text],textarea{{width:100%;box-sizing:border-box;font:inherit;padding:.4rem}}
code{{background:#eee;padding:0 .2rem}} .warn{{border-left:4px solid #c2500a;padding-left:.6rem}}</style></head><body>
<h1>faultcell demo</h1>
<p class="warn">A simulated cell. Not a validated safety function.</p>
<h2>Which alarm is this?</h2>
<form method="post" action="/chat">
<label for="see">What do you see?</label>
<input type="text" id="see" name="text" maxlength="500" required value="{text}">
<button>Find the alarm</button></form>
{chat}
<h2>Paper check of an alarm list</h2>
<p>CSV (<code>alarm,step</code>, one step per row) or alarms.json format. It checks step order only.
It cannot prove the machine restarts.</p>
<details><summary>Rules</summary><ul>{rules}</ul></details>
<form method="post" action="/check">
<p><input type="file" id="file" accept=".csv,.json,.txt" aria-label="Load a file into the box"></p>
<textarea name="list" id="list" rows="10" required aria-label="Alarm list">{list}</textarea>
<button>Check</button></form>
{check}
<script nonce="upload">
document.getElementById("file").addEventListener("change", async e => {{
  if (e.target.files[0]) document.getElementById("list").value = await e.target.files[0].text();
}});
</script></body></html>"""
LOCKOUT = ("Before reaching into the machine: stop it, isolate the energy and apply your own lock (lockout), "
           "following your site procedure. Only trained people do this.")
esc = html.escape


def chat_html(text, alarms, wording):
    reply = matcher.answer(text, alarms)
    note = f'<p class="warn">{esc(LOCKOUT)}</p>'
    if reply["alarm"] is None:
        return f"<p><strong>{esc(reply['message'])}</strong></p>{note}"
    steps = "".join(f"<li><code>{esc(s)}</code> {esc(wording.get(s, ''))}</li>" for s in reply["steps"])
    return (f"{note}<h3>Alarm {esc(reply['alarm'])}: {esc(reply['name'])}</h3>"
            f"<p>Check this name matches the alarm on the screen. If not, or if the machine does not restart, "
            f"{matcher.CALL}.</p><ol>{steps}</ol><p>The drill then presses Reset and Start (SPEC.md).</p>")


def check_html(text):
    try:
        results = paper_check.check(paper_check.parse(text))
    except ValueError as error:
        return f"<p><strong>Cannot check: {esc(str(error))}</strong></p>"
    out = []
    for r in results:
        items = [f"<li>Step {f['number']} <code>{esc(f['step'])}</code>: {esc(paper_check.RULES[f['rule']])}. "
                 f"Suggested fix: {esc(f['fix'])}</li>" for f in r["findings"]]
        items += [f"<li>Not checked, step not recognised: <code>{esc(s)}</code></li>" for s in r["unknown"]]
        body = f"<ul>{''.join(items)}</ul>" if items else "<p>No rule triggered.</p>"
        out.append(f"<h3>{esc(r['alarm'])} {esc(r['name'])}</h3>{body}")
    return "".join(out)


def page(text="", chat="", listing="", check=""):
    rules = "".join(f"<li>{esc(r)}</li>" for r in paper_check.RULES.values())
    # a textarea drops one leading newline, so give it one to drop
    return PAGE.format(text=esc(text), chat=chat, list="\n" + esc(listing) if listing else "",
                       check=check, rules=rules)


class Handler(BaseHTTPRequestHandler):
    timeout = 10  # a client that stops sending does not hold a thread

    def send_page(self, body, status=200):
        data = body.encode("utf-8", "replace")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        """Refuse other Host names, so a web site cannot reach this server through DNS rebinding."""
        port = self.server.server_address[1]
        if self.headers.get("Host") in (f"{HOST}:{port}", f"localhost:{port}"):
            return True
        self.send_error(403)
        return False

    def do_GET(self):
        if not self.local():
            return
        if self.path == "/":
            self.send_page(page())
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local():
            return
        if self.path not in ("/chat", "/check"):
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.send_error(411)
        if not 0 <= length <= MAX_BODY:
            return self.send_error(413)
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        if self.path == "/chat":
            text = form.get("text", [""])[0]
            self.send_page(page(text=text[:matcher.MAX_TEXT], chat=chat_html(text, matcher.load_alarms(), matcher.screen_text())))
        else:
            listing = form.get("list", [""])[0]
            self.send_page(page(listing=listing, check=check_html(listing)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with ThreadingHTTPServer((HOST, args.port), Handler) as server:
        print(f"http://{HOST}:{server.server_address[1]}  (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
