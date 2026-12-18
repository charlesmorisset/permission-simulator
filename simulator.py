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


# Each case supplies a policy and the initial assignments at unique scopes.
# Omitting a resource means it inherits from its parent.
BASE = {"Workspace": {}, "Projects": {"Researchers": "Read"}}
PROTOCOL = {"Researchers": "Read", "Alice": "Read"}
CASES = {
    "Redundant grant": (
        "Keep a separate Researchers Read grant on Protocol.txt. No individual grants are approved.",
        {**BASE, "Protocol.txt": PROTOCOL}),
    "Approved exception": (
        "Keep the separate Researchers Read grant and Alice’s approved individual Read grant on Protocol.txt.",
        {**BASE, "Protocol.txt": PROTOCOL}),
    "Missing reviewer access": (
        "Protocol.txt needs its own permission scope for review. Grant Researchers Read there as a group.",
        {**BASE, "Protocol.txt": {}}),
    "Excess editing rights": (
        "Projects grants Researchers Read. Both documents should inherit that access through Study.",
        {**BASE, "Projects": {"Researchers": "Edit"}}),
    "Stale folder permissions": (
        "Study must inherit its permissions from Projects. Keep the independent Researchers Read grant on Protocol.txt.",
        {**BASE, "Study": {"Researchers": "Read", "Eve": "Read"},
         "Protocol.txt": {"Researchers": "Read"}}),
}


class Site:
    def __init__(self, exception=False, *, scenario=None):
        self.scenario = scenario or ("Approved exception" if exception else "Redundant grant")
        if self.scenario not in CASES:
            raise ValueError("Unknown scenario")
        self.exception = self.scenario == "Approved exception"
        self.policy, initial = CASES[self.scenario]
        self.documents = DOCUMENTS.copy()
        self.scopes = {item: grants.copy() for item, grants in initial.items()}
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
        expected_protocol = {"Researchers": "Read"}
        if self.exception:
            expected_protocol["Alice"] = "Read"
        if self.scenario == "Excess editing rights":
            checks = {"Both documents inherit the library grant":
                      all(self.scope(doc) == "Projects" for doc in DOCUMENTS)}
        else:
            checks = {"Protocol has the approved assignments":
                      self.scopes.get("Protocol.txt") == expected_protocol}
        checks["Projects grants read-only group access"] = self.scopes.get("Projects") == {"Researchers": "Read"}
        checks["Study and Notes inherit their permissions"] = "Study" not in self.scopes and "Notes.txt" not in self.scopes
        checks["Expected document access preserved"] = all(
            bool(self.reasons(user, doc, action)) == (user in GROUPS["Researchers"] and action == "read")
            for doc in DOCUMENTS for user in PEOPLE[1:] for action in ROLES["Edit"])
        return checks


def esc(value):
    return html.escape(str(value), quote=True)


def options(values, current=None):
    return "".join(f'<option {"selected" if v == current else ""}>{esc(v)}</option>' for v in values)


STYLE = """
*{box-sizing:border-box}body{margin:0;color:#213339;font:15px/1.5 -apple-system,BlinkMacSystemFont,Arial,sans-serif}
header,.mast{display:flex;align-items:center;padding:12px 3vw}header{background:#173e48;color:white;justify-content:space-between;gap:12px}
.mast{padding-block:22px;border-bottom:1px solid #cfdcdc;gap:15px}.tile{background:#087b73;color:white;padding:11px;border-radius:8px}
h1{font-size:24px;margin:0}h2{font-size:19px}h3{font-size:15px;margin:22px 0 6px}
main{display:grid;grid-template-columns:minmax(145px,16%) minmax(0,1fr) minmax(250px,27%);min-height:75vh}
nav,aside,.library{padding:22px}nav{background:#f2f6f5}nav h2,.crumbs{font-size:13px;color:#456260}
nav ul{list-style:none;padding:0}nav li{margin:.75rem 0}a{color:#11655e;text-decoration:none}a:hover{text-decoration:underline}
.library{padding:26px 3vw}.library>h2{font-size:26px;margin:10px 0 20px}.crumbs span{padding:0 4px}
aside{border-left:1px solid #d2dddd;background:#fafcfb}aside h2{margin-top:0}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:12px 8px;border-bottom:1px solid #dce5e3}th{font-size:13px;color:#566b69}
td i{color:#168276;margin-right:10px}.selected{background:#e5f4ef}.preview{margin-top:24px;border-top:2px solid #168276}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f5f4;padding:12px}
button,select,textarea{font:inherit;border:1px solid #afc3bf;border-radius:5px;background:white;padding:5px 8px;margin:2px}
button{cursor:pointer;color:#15584e}button:hover{background:#e0f0ea}textarea{width:98%;min-height:80px}
@media(max-width:850px){main{grid-template-columns:145px 1fr}aside{grid-column:2}}
@media(max-width:580px){main{display:block}nav ul{display:flex;gap:12px;flex-wrap:wrap}nav li{margin:0}header{flex-wrap:wrap}}
"""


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
        item = args.get("item", ["Study"])[0]
        if who not in PEOPLE or item not in PARENT:
            return self.send_error(400)
        site = self.server.site
        visible = [i for i in PARENT if site.reasons(who, i)]
        def link(name, label=None):
            href = esc(urlencode(dict(user=who, item=name)))
            return f'<a href="?{href}">{esc(label or name)}</a>'

        nav = "".join(f'<li>{link(i)}</li>' for i in visible if i not in site.documents)
        folder = PARENT[item] if item in site.documents else item
        ancestors = []
        cursor = folder
        while cursor is not None:
            if cursor in visible:
                ancestors.append(link(cursor))
            cursor = PARENT[cursor]
        crumbs = ' <span>›</span> '.join(reversed(ancestors))
        rows = []
        for name in visible:
            if PARENT[name] != folder:
                continue
            kind = "Document" if name in site.documents else "Folder"
            marker = "▤" if kind == "Document" else "▰"
            selected = ' class="selected"' if name == item else ""
            rows.append(f'<tr{selected}><td><i aria-hidden="true">{marker}</i>{link(name)}</td><td>{kind}</td></tr>')
        library = ('<table><thead><tr><th>Name</th><th>Type</th></tr></thead><tbody>'
                   + "".join(rows) + '</tbody></table>') if rows else "<p>No visible items in this folder.</p>"
        preview = ""
        token = self.server.token
        def form(op, label, fields=""):
            return (f'<form method="post" action="/"><input type="hidden" name="token" value="{token}">'
                    f'<input type="hidden" name="user" value="{who}"><input type="hidden" name="item" value="{item}">'
                    f'<input type="hidden" name="op" value="{op}">{fields}<button>{label}</button></form>')
        body = "<p>Access denied for this identity.</p>"
        if item in visible:
            body = f'<h2>Item details</h2><strong>{esc(item)}</strong>'
            if item in site.documents:
                preview = f'<section class="preview"><h2>{esc(item)}</h2><pre>{esc(site.documents[item])}</pre></section>'
                if site.reasons(who, item, "edit"):
                    preview += form("edit", "Save document", f'<textarea aria-label="Document content" name="content">{esc(site.documents[item])}</textarea>')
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
            body += (f'<h3>{esc(site.scenario)}</h3><p>{esc(site.policy)} '
                     'Only Researchers may read the documents, and both must be read-only for them. '
                     'Projects grants Researchers Read. Study and Notes.txt inherit permissions.</p>')
            body += '<ul>' + ''.join(f'<li>{"Pass" if ok else "Fail"} — {k}</li>' for k, ok in site.score().items()) + '</ul>'
            body += form("reset", "Restart scenario", '<select name="scenario">'+options(CASES, site.scenario)+'</select>')
            body += '<details><summary>Change history</summary><pre>'+esc(json.dumps(site.events, indent=2))+'</pre></details>'
        self.reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Research workspace · XAC</title>
<style>{STYLE}</style><header><strong>XAC Permission Lab</strong><form><label>View as <select name="user">{options(PEOPLE,who)}</select></label><input type="hidden" name="item" value="{esc(item)}"><button>Switch</button></form></header>
<div class="mast"><b class="tile" aria-hidden="true">RW</b><h1>Research workspace</h1></div>
<main><nav aria-label="Site navigation"><h2>Site navigation</h2><ul>{nav}</ul></nav>
<section class="library"><div class="crumbs">{crumbs}</div><h2>{esc(folder) if folder in visible else "Library"}</h2>
{library}{preview}</section><aside>{body}</aside></main></html>""")

    def do_POST(self):
        if urlsplit(self.path).path != "/":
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
                self.server.site = Site(scenario=args["scenario"])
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
