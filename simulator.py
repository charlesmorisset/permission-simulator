"""Local, in-memory permission laboratory. Run python3 simulator.py."""
import argparse
import html
import json
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

PEOPLE = ("Owner", "Alice", "Bob", "Eve")
GROUPS = {"Researchers": {"Alice", "Bob"}}
ROLES = {"Read": {"read"}, "Edit": {"read", "edit"}}
PARENT = {"Workspace": None, "Projects": "Workspace", "Study": "Projects",
          "Protocol.txt": "Study", "Notes.txt": "Study"}
DOCUMENTS = {"Protocol.txt": "Study protocol\nParticipants review the synthetic dataset each Friday.",
             "Notes.txt": "Research notes\nThe team reviewed the pilot on Monday."}


class Site:
    def __init__(self, exception=False):
        self.exception = exception
        self.documents = DOCUMENTS.copy()
        self.scopes = {"Workspace": {}, "Projects": {"Researchers": "Read"},
                       "Protocol.txt": {"Researchers": "Read", "Alice": "Read"}}
        self.events = []

    def scope(self, item):
        while item not in self.scopes:
            item = PARENT[item]
        return item

    def reasons(self, user, item, action="read"):
        if user == "Owner":
            return ["Site owner"]
        scope = self.scope(item)
        return [f"{principal} ({role}) on {scope}"
                for principal, role in self.scopes[scope].items()
                if action in ROLES[role] and
                (user == principal or user in GROUPS.get(principal, set()))]

    def change(self, actor, item, op, principal="", role="", content=""):
        if op == "edit":
            if item not in self.documents or not self.reasons(actor, item, "edit"):
                raise PermissionError("Edit permission required")
            self.documents[item] = content
        elif actor != "Owner":
            raise PermissionError("Owner required")
        elif op == "break" and item not in self.scopes:
            self.scopes[item] = self.scopes[self.scope(item)].copy()
        elif op == "restore" and item in self.scopes and PARENT[item] is not None:
            del self.scopes[item]
        elif op == "grant" and item in self.scopes and principal in (*PEOPLE, *GROUPS) and role in ROLES:
            self.scopes[item][principal] = role
        elif op == "revoke" and principal in self.scopes.get(item, {}):
            del self.scopes[item][principal]
        else:
            raise ValueError("Operation unavailable for this scope or assignment")
        self.events.append(dict(actor=actor, item=item, operation=op, principal=principal, role=role))

    def score(self):
        return {
            "Group grant retained on protocol": self.scopes.get("Protocol.txt", {}).get("Researchers") == "Read",
            "Individual grant follows exception policy": self.scopes.get("Protocol.txt", {}).get("Alice") ==
            ("Read" if self.exception else None),
            "Expected document access preserved": all(
                bool(self.reasons(user, doc, action)) == (user in GROUPS["Researchers"] and action == "read")
                for doc in DOCUMENTS for user in PEOPLE[1:] for action in ROLES["Edit"]),
        }


def esc(value):
    return html.escape(str(value), quote=True)


def options(values, current=None):
    return "".join(f'<option {"selected" if v == current else ""}>{esc(v)}</option>' for v in values)


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body, mime="text/html"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path != "/":
            return self.send_error(404)
        args = parse_qs(url.query)
        who = args.get("user", ["Owner"])[0]
        item = args.get("item", ["Protocol.txt"])[0]
        if who not in PEOPLE or item not in PARENT:
            return self.send_error(400)
        site = self.server.site
        visible = [i for i in PARENT if site.reasons(who, i)]
        nav = "".join(f'<li><a href="?{esc(urlencode(dict(user=who,item=i)))}">{esc(i)}</a></li>' for i in visible)
        token = self.server.token
        def form(op, label, fields=""):
            return (f'<form method="post"><input type="hidden" name="token" value="{token}">'
                    f'<input type="hidden" name="user" value="{who}"><input type="hidden" name="item" value="{item}">'
                    f'<input type="hidden" name="op" value="{op}">{fields}<button>{label}</button></form>')
        body = "<p>Access denied for this identity.</p>"
        if item in visible:
            body = f'<h2>{esc(item)}</h2>'
            if item in site.documents:
                body += f'<pre>{esc(site.documents[item])}</pre>'
                if site.reasons(who, item, "edit"):
                    body += form("edit", "Save document", f'<textarea aria-label="Document content" name="content">{esc(site.documents[item])}</textarea>')
            body += '<h3>Why can I read this?</h3>' + esc(" · ".join(site.reasons(who, item)))
        if who == "Owner":
            scope = site.scope(item)
            body += f'<h3>Manage access</h3><p>Permission scope: <b>{esc(scope)}</b></p>'
            if scope != item:
                body += form("break", "Copy grants and stop inheriting")
            else:
                for p, r in site.scopes[item].items():
                    body += form("revoke", f"Remove {esc(p)} · {r}", f'<input type="hidden" name="principal" value="{esc(p)}">')
                body += form("grant", "Set grant", f'<select name="principal">{options((*PEOPLE[1:], *GROUPS))}</select><select name="role">{options(ROLES)}</select>')
                if PARENT[item]:
                    body += form("restore", "Restore inheritance")
            exception = "Alice has an approved individual Read exception." if site.exception else "There are no individual exceptions."
            body += '<h3>Scenario policy</h3><p>Researchers must retain read-only access to both files. Keep a separate Researchers grant on Protocol.txt. Individual grants require an exception. ' + exception + '</p>'
            body += '<ul>' + ''.join(f'<li>{"Pass" if ok else "Fail"} — {k}</li>' for k, ok in site.score().items()) + '</ul>'
            body += form("reset", "Restart scenario", '<select name="scenario">'+options(["Redundant grant","Approved exception"], "Approved exception" if site.exception else "Redundant grant")+'</select>')
            body += '<details><summary>Change history</summary><pre>'+esc(json.dumps(site.events, indent=2))+'</pre></details>'
        self.reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>XAC Permission Lab</title>
<style>*{{box-sizing:border-box}}body{{margin:0;background:#f4f4eb;color:#183832;font:16px/1.5 system-ui}}header{{background:#153d37;color:white;padding:1rem 5vw;display:flex;align-items:center;justify-content:space-between}}main{{max-width:1000px;margin:2rem auto;display:grid;grid-template-columns:1fr 3fr;gap:2rem;padding:0 1rem}}article,aside{{background:white;padding:1.4rem;border-radius:8px;align-self:start}}h2,h3{{margin-bottom:.4em}}pre{{white-space:pre-wrap;background:#edf3ef;padding:1rem}}a{{color:#165b54}}button,select,textarea{{padding:.45rem;margin:.2rem;font:inherit}}button{{cursor:pointer}}textarea{{display:block;width:95%}}@media(max-width:650px){{main{{grid-template-columns:1fr}}}}</style>
<header><strong>XAC Permission Lab</strong><form><label>View as <select name="user">{options(PEOPLE,who)}</select></label><input type="hidden" name="item" value="{esc(item)}"><button>Switch</button></form></header>
<main><aside><strong>Research workspace</strong><ul>{nav}</ul></aside><article>{body}</article></main></html>""")

    def do_POST(self):
        if self.path != "/":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                return self.send_error(413)
            args = {k: v[0] for k, v in parse_qs(self.rfile.read(size).decode()).items()}
            if args.get("token") != self.server.token:
                return self.send_error(403)
            who, item, op = args["user"], args["item"], args["op"]
            if who not in PEOPLE or item not in PARENT:
                return self.send_error(400)
            if op == "reset" and who == "Owner":
                self.server.site = Site(args.get("scenario") == "Approved exception")
            else:
                self.server.site.change(who, item, op, args.get("principal"), args.get("role"), args.get("content", ""))
        except PermissionError:
            return self.send_error(403)
        except (KeyError, ValueError):
            return self.send_error(400)
        self.send_response(303)
        self.send_header("Location", "/?" + urlencode(dict(user=who, item=item)))
        self.end_headers()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with HTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.site = Site()
        server.token = secrets.token_urlsafe(32)
        address = f"http://127.0.0.1:{server.server_port}/"
        print(address, flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
