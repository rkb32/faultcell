"""Local web demo: the operator chatbot and the paper check. Listens on 127.0.0.1 only.

Usage: python web/server.py [--port 8000] [--ai]

--ai lets a language model pick the alarm (llm_match.py). What the operator types is then sent to it.
"""
import argparse
import html
import os
import re
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import llm_match
import matcher
import next_alarm
import paper_check

HOST = "127.0.0.1"
MAX_BODY = 200_000
MAX_LOG_BODY = 3_000_000  # an alarm log is longer than an alarm list
AI_TIMEOUT = 30  # seconds
AI_NOTE = "AI picked this, check the alarm on the screen."
GATE = "Nobody is hurt and nobody is inside the guard: show the steps"
FALLBACK_NOTE = "The AI did not give a usable answer, so the word matcher was used."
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
<h2>What came next last time?</h2>
<p>Alarm log as CSV with the columns <code>timestamp,alarm</code> and, for several machines,
<code>serial</code>. It only counts which alarm followed which in this log. It does not find the cause.</p>
<form method="post" action="/next">
<p><input type="file" id="logfile" accept=".csv,.txt" aria-label="Load a log into the box"></p>
<textarea name="log" id="log" rows="8" required aria-label="Alarm log">{log}</textarea>
<label for="current">Current alarm (empty means the last one in the log)</label>
<input type="text" id="current" name="current" maxlength="50" value="{current}">
<button>Show the next alarms</button></form>
{after}
<script nonce="upload">
for (const [from, to] of [["file", "list"], ["logfile", "log"]])
  document.getElementById(from).addEventListener("change", async e => {{
    if (e.target.files[0]) document.getElementById(to).value = await e.target.files[0].text();
  }});
</script></body></html>"""
LOCKOUT = ("Before reaching into the machine: stop it, isolate the energy and apply your own lock (lockout), "
           "following your site procedure. Only trained people do this.")
esc = html.escape


def run_model(cmd, prompt):
    """The model's output, or None. The prompt goes to stdin only, never onto the command line."""
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as empty:
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  encoding="utf-8", errors="replace", cwd=empty) as process:
                try:
                    out = process.communicate(prompt, timeout=AI_TIMEOUT)[0]
                except subprocess.TimeoutExpired:
                    # claude.cmd starts a child process, which would keep the pipes open: end the whole tree
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True)
                    process.kill()
                    process.communicate()
                    return None
            return out if process.returncode == 0 else None
    except OSError:
        return None


def ai_answer(text, alarms, cmd):
    """(reply, note). The model only chooses a number, 0 or E; all wording comes from matcher and alarms.json."""
    words = matcher.normalise(text)
    # emergencies, questions about getting round a protection, empty and overlong text never reach the model
    # other alphabets neither: the emergency rule cannot read them
    if (not text.strip() or len(text) > matcher.MAX_TEXT or matcher.emergency(words)
            or any(c.isalpha() and not c.isascii() for c in text)
            or re.search(rf"\b({matcher.DANGER})", words)):
        return matcher.answer(text, alarms), ""
    out = run_model(cmd, llm_match.prompt(alarms, [" ".join(text.split())]))
    choice = llm_match.parse(out or "", 1, alarms).get(1)
    if choice is None:
        return matcher.answer(text, alarms), FALLBACK_NOTE
    if choice == "E":
        return {"alarm": None, "message": matcher.EMERGENCY}, ""
    if choice == "0":
        return {"alarm": None, "message": f"I am not sure which alarm this is: {matcher.CALL}. {matcher.IF_HURT}"}, ""
    return {"alarm": choice, "name": alarms[choice]["name"], "steps": list(alarms[choice]["steps"])}, AI_NOTE


def chat_html(text, alarms, wording, ai_cmd=None):
    reply, note = ai_answer(text, alarms, ai_cmd) if ai_cmd else (matcher.answer(text, alarms), "")
    from_model = note == AI_NOTE
    note = f'<p class="warn">{esc(note)}</p>' if note else ""
    if reply["alarm"] is None:
        return f"{note}<p><strong>{esc(reply['message'])}</strong></p>"
    steps = "".join(f"<li><code>{esc(s)}</code> {esc(wording.get(s, ''))}</li>" for s in reply["steps"])
    body = f"<ol>{steps}</ol><p>The drill then presses Reset and Start (SPEC.md).</p>"
    if from_model:  # the model has no unknown-word guard, so a person says it is safe before steps show
        body = f"<p><strong>{esc(matcher.IF_HURT)}</strong></p><details><summary>{esc(GATE)}</summary>{body}</details>"
    return (f'{note}<p class="warn">{esc(LOCKOUT)}</p><h3>'
            f"Alarm {esc(reply['alarm'])}: {esc(reply['name'])}</h3>"
            f"<p>Check this name matches the alarm on the screen. If not, or if the machine does not restart, "
            f"{matcher.CALL}.</p>{body}")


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


def next_html(text, current):
    try:
        logs, last = next_alarm.parse(text)
    except ValueError as error:
        return f"<p><strong>Cannot count: {esc(str(error))}</strong></p>"
    current = current.strip() or last
    total, ranked = next_alarm.following(logs, current)
    if not total:
        return f"<p>Nothing in this log came after alarm <code>{esc(current)}</code>.</p>"
    items = "".join(f"<li>Alarm <code>{esc(code)}</code>: {n} of {total} times ({n / total:.0%})</li>"
                    for code, n in ranked)
    few = f'<p class="warn">Only {total} past cases, so treat this as weak.</p>' if total < next_alarm.FEW else ""
    return f"<h3>After alarm <code>{esc(current)}</code></h3>{few}<ol>{items}</ol>"


def page(text="", chat="", listing="", check="", log="", current="", after=""):
    rules = "".join(f"<li>{esc(r)}</li>" for r in paper_check.RULES.values())
    # a textarea drops one leading newline, so give it one to drop
    return PAGE.format(text=esc(text), chat=chat, list="\n" + esc(listing) if listing else "",
                       check=check, rules=rules, log="\n" + esc(log) if log else "",
                       current=esc(current), after=after)


class Handler(BaseHTTPRequestHandler):
    timeout = 10  # a client that stops sending does not hold a thread
    ai_cmd = None  # set by --ai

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

    def same_origin(self):
        """A browser names the page that sent a POST; another site's form must not trigger anything."""
        port = self.server.server_address[1]
        if self.headers.get("Origin") in (None, f"http://{HOST}:{port}", f"http://localhost:{port}"):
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
        if not self.local() or not self.same_origin():
            return
        if self.path not in ("/chat", "/check", "/next"):
            return self.send_error(404)
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.send_error(411)
        if not 0 <= length <= (MAX_LOG_BODY if self.path == "/next" else MAX_BODY):
            return self.send_error(413)
        form = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        if self.path == "/chat":
            text = form.get("text", [""])[0]
            self.send_page(page(text=text[:matcher.MAX_TEXT], chat=chat_html(text, matcher.load_alarms(), matcher.screen_text(),
                                                                          self.ai_cmd)))
        elif self.path == "/next":
            log, current = form.get("log", [""])[0], form.get("current", [""])[0][:50]
            self.send_page(page(log=log, current=current, after=next_html(log, current)))
        else:
            listing = form.get("list", [""])[0]
            self.send_page(page(listing=listing, check=check_html(listing)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--ai", action="store_true", help="let a language model pick the alarm")
    args = parser.parse_args()
    if args.ai:
        Handler.ai_cmd = llm_match.default_cmd()
    with ThreadingHTTPServer((HOST, args.port), Handler) as server:
        print(f"http://{HOST}:{server.server_address[1]}  (Ctrl+C to stop)")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
