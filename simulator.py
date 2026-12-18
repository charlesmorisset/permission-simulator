"""Local, in-memory permission laboratory. Run python3 simulator.py."""
import argparse
import html
import json
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from copy import deepcopy
from dataclasses import dataclass

PEOPLE = ("Owner", "Alice", "Bob", "Eve")
GROUPS = {"Researchers": {"Alice", "Bob"}}
ROLES = {"Read": {"read"}, "Edit": {"read", "edit"}}
AUDIENCES = ("Anyone", "Organisation", "Specific people", "Existing access")


@dataclass
class Example:
    title: str
    library: str
    paths: dict
    policy: str
    unique: dict
    fault: dict


CASES = {
    "Redundant grant": Example("Research workspace", "Projects", {
        "Study/Protocol.txt": "Participants review the pilot each Friday.",
        "Study/Notes.txt": "Research notes from the pilot."},
        "Keep a separate group grant on Protocol.txt. Remove individual grants.",
        {"Protocol.txt": {"Researchers": "Read"}}, {"Protocol.txt": {"Researchers": "Read", "Alice": "Read"}}),
    "Approved exception": Example("Museum collections", "Catalogue", {
        "Loans/Overseas/Loan agreement.txt": "Loan terms for the maritime collection.",
        "Inventory.txt": "Objects awaiting cataloguing."},
        "Retain Alice’s approved direct Read grant on Loan agreement.txt alongside the group.",
        {"Loan agreement.txt": {"Researchers": "Read", "Alice": "Read"}}, {}),
    "Missing reviewer access": Example("Journal editorial board", "Submissions", {
        "Issue 12/Review queue/Manuscript.txt": "An anonymised submission for peer review.",
        "Issue 12/Review guide.txt": "Editorial criteria for reviewers.",
        "Decisions/Acceptance.txt": "Draft acceptance letter."},
        "Manuscript.txt needs its own Researchers Read grant for reviewers.",
        {"Manuscript.txt": {"Researchers": "Read"}}, {"Manuscript.txt": {}}),
    "Excess editing rights": Example("City planning", "Consultations", {
        "Transport brief.txt": "Consultation on the proposed cycle route.",
        "Housing brief.txt": "Summary of proposed housing changes."},
        "Both briefs must inherit read-only access from Consultations.", {}, {"Consultations": {"Researchers": "Edit"}}),
    "Stale folder permissions": Example("Coastal observatory", "Field records", {
        "Buoys/North/Depth log.txt": "Depth measurements from the northern buoy.",
        "Buoys/Calibration.txt": "Independent instrument calibration record.",
        "Shoreline/Survey.txt": "Survey of shoreline changes."},
        "Buoys must inherit from Field records. Keep the separate group grant on Calibration.txt.",
        {"Calibration.txt": {"Researchers": "Read"}}, {"Buoys": {"Researchers": "Read", "Eve": "Read"}}),
}


class Site:
    def __init__(self, exception=False, *, scenario=None):
        self.scenario = scenario or ("Approved exception" if exception else "Redundant grant")
        example = CASES[self.scenario]
        self.title, self.library, self.policy = example.title, example.library, example.policy
        self.parents = {self.title: None, self.library: self.title}
        self.documents = {}
        for path, content in example.paths.items():
            parent = self.library
            for name in path.split("/"):
                if name in self.parents and self.parents[name] != parent:
                    raise ValueError("Resource names must be unique within a site")
                self.parents[name] = parent
                parent = name
            self.documents[parent] = content
        self.expected = {self.title: {}, self.library: {"Researchers": "Read"}, **example.unique}
        self.scopes = deepcopy({**self.expected, **example.fault})
        self.events = []
        self.links = {}

    def scope(self, item):
        while item not in self.scopes:
            item = self.parents[item]
        return item

    def reasons(self, user, item, action="read", token=""):
        if user == "Owner":
            return ["Site owner"]
        scope = self.scope(item)
        paths = [f"{principal} ({role}) on {scope}"
                 for principal, role in self.scopes[scope].items()
                 if action in ROLES[role] and
                 (user == principal or user in GROUPS.get(principal, set()))]
        link = self.links.get(token)
        if link and action in ROLES[link["role"]]:
            cursor = item
            while cursor != link["item"] and cursor not in self.scopes:
                cursor = self.parents[cursor]
            audience = link["audience"]
            if cursor == link["item"] and (audience == "Anyone" or
                    audience == "Organisation" and user in PEOPLE or
                    audience == "Specific people" and user == link["recipient"]):
                paths.append(f'{audience} link ({link["role"]}) on {cursor}')
        return paths

    def share_link(self, actor, item, audience, role, recipient=""):
        if actor != "Owner":
            raise PermissionError("Owner required")
        if item not in self.parents or audience not in AUDIENCES or role not in ROLES:
            raise ValueError("Invalid sharing settings")
        if audience == "Specific people" and recipient not in PEOPLE:
            raise ValueError("Choose a recipient")
        token = secrets.token_urlsafe(24)
        self.links[token] = dict(item=item, audience=audience, role=role, recipient=recipient)
        self.events.append(dict(actor=actor, operation="create link", **self.links[token]))
        return token

    def change(self, actor, item, op, principal="", role="", content="", token=""):
        if item not in self.parents:
            raise ValueError("Unknown resource")
        if op == "edit":
            if item not in self.documents or not self.reasons(actor, item, "edit", token):
                raise PermissionError("Edit permission required")
            self.documents[item] = content
        elif actor != "Owner":
            raise PermissionError("Owner required")
        elif op == "unlink" and self.links.get(principal, {}).get("item") == item:
            del self.links[principal]
        elif op == "break" and item not in self.scopes:
            self.scopes[item] = self.scopes[self.scope(item)].copy()
        elif op == "restore" and item in self.scopes and self.parents[item] is not None:
            del self.scopes[item]
        elif op == "grant" and principal in (*PEOPLE, *GROUPS) and role in ROLES:
            if item not in self.scopes:
                self.scopes[item] = self.scopes[self.scope(item)].copy()
            self.scopes[item][principal] = role
        elif op == "revoke" and principal in self.scopes.get(item, {}):
            del self.scopes[item][principal]
        else:
            raise ValueError("Operation unavailable for this scope or assignment")
        self.events.append(dict(actor=actor, item=item, operation=op, principal=principal if op != "unlink" else "", role=role))

    def score(self):
        return {"Approved permission scopes and grants": self.scopes == self.expected,
                "No additional sharing grants": all(v["audience"] == "Existing access" for v in self.links.values()),
                "Expected document access preserved": all(
                    bool(self.reasons(user, doc, action)) == (user in GROUPS["Researchers"] and action == "read")
                    for doc in self.documents for user in PEOPLE[1:] for action in ROLES["Edit"])}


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
        case = args.get("site", ["Redundant grant"])[0]
        if case not in self.server.sites:
            return self.send_error(404)
        site = self.server.sites[case]
        share = args.get("share", [""])[0]
        who = args.get("user", ["Guest" if share else "Owner"])[0]
        item = args.get("item", [site.library])[0]
        if who not in (*PEOPLE, "Guest") or item not in site.parents:
            return self.send_error(400)
        if share and share not in site.links:
            return self.send_error(410, "Sharing link expired or revoked")
        context = dict(site=case, share=share)
        visible = [i for i in site.parents if site.reasons(who, i, token=share)]
        def link(name, label=None):
            href = esc(urlencode(dict(**context, user=who, item=name)))
            return f'<a href="?{href}">{esc(label or name)}</a>'

        nav = "".join(f'<li>{link(i)}</li>' for i in visible if i not in site.documents)
        folder = site.parents[item] if item in site.documents else item
        ancestors = []
        cursor = folder
        while cursor is not None:
            if cursor in visible:
                ancestors.append(link(cursor))
            cursor = site.parents[cursor]
        crumbs = ' <span>›</span> '.join(reversed(ancestors))
        rows = []
        for name in visible:
            if site.parents[name] != folder:
                continue
            kind = "Document" if name in site.documents else "Folder"
            marker = "▤" if kind == "Document" else "▰"
            selected = ' class="selected"' if name == item else ""
            rows.append(f'<tr{selected}><td><i aria-hidden="true">{marker}</i>{link(name)}</td><td>{kind}</td></tr>')
        library = ('<table><thead><tr><th>Name</th><th>Type</th></tr></thead><tbody>'
                   + "".join(rows) + '</tbody></table>') if rows else "<p>No visible items in this folder.</p>"
        preview = ""
        hidden = "".join(f'<input type="hidden" name="{k}" value="{esc(v)}">' for k,v in context.items())
        token = self.server.token
        def form(op, label, fields=""):
            return (f'<form method="post" action="/">{hidden}<input type="hidden" name="token" value="{token}">'
                    f'<input type="hidden" name="user" value="{who}"><input type="hidden" name="item" value="{item}">'
                    f'<input type="hidden" name="op" value="{op}">{fields}<button>{label}</button></form>')
        body = "<p>Access denied for this identity.</p>"
        if item in visible:
            body = f'<h2>Item details</h2><strong>{esc(item)}</strong>'
            if item in site.documents:
                preview = f'<section class="preview"><h2>{esc(item)}</h2><pre>{esc(site.documents[item])}</pre></section>'
                if site.reasons(who, item, "edit", share):
                    preview += form("edit", "Save document", f'<textarea aria-label="Document content" name="content">{esc(site.documents[item])}</textarea>')
            body += '<h3>Why can I read this?</h3>' + esc(" · ".join(site.reasons(who, item, token=share)))
        if who == "Owner":
            scope = site.scope(item)
            body += f'<h3>Manage access</h3><p>Permission scope: <b>{esc(scope)}</b></p>'
            if scope != item:
                body += form("break", "Copy grants and stop inheriting")
            else:
                for p, r in site.scopes[item].items():
                    body += form("revoke", f"Remove {esc(p)} · {r}", f'<input type="hidden" name="principal" value="{esc(p)}">')
                if site.parents[item]:
                    body += form("restore", "Restore inheritance")
            body += "<h3>Share this item</h3>"
            body += form("grant", "Grant access", f'<select name="principal">{options((*PEOPLE[1:], *GROUPS))}</select><select name="role">{options(ROLES)}</select>')
            body += form("link", "Create link", '<label>Audience <select name="audience">'+options(AUDIENCES)+'</select></label><label> Permission <select name="role">'+options(ROLES)+'</select></label><label> Recipient for specific people <select name="recipient">'+options(PEOPLE[1:])+'</select></label>')
            for key, settings in site.links.items():
                if settings["item"] == item:
                    href = "/?" + urlencode(dict(site=case, item=item, share=key))
                    label = settings["audience"]
                    if label == "Specific people":
                        label += " · " + settings["recipient"]
                    if label != "Existing access":
                        label += " · " + settings["role"]
                    body += f'<p><a href="{esc(href)}">Open {esc(label)} link</a> <button type="button" onclick="navigator.clipboard.writeText(this.previousElementSibling.href).then(() => this.textContent = &quot;Copied&quot;).catch(() => this.textContent = &quot;Copy the link address above&quot;)">Copy link</button></p>'
                    body += form("unlink", "Revoke link", f'<input type="hidden" name="principal" value="{key}">')
            body += f'<h3>{esc(site.scenario)}</h3><p>{esc(site.policy)} Researchers should have read-only document access. No additional sharing grants are approved.</p>'
            body += '<ul>' + ''.join(f'<li>{"Pass" if ok else "Fail"} — {k}</li>' for k, ok in site.score().items()) + '</ul>'
            body += form("reset", "Reset this site")

            body += '<details><summary>Change history</summary><pre>'+esc(json.dumps(site.events, indent=2))+'</pre></details>'
        site_options = "".join(f'<option value="{esc(k)}" {"selected" if k == case else ""}>{esc(v.title)}</option>' for k,v in CASES.items())
        self.reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Research workspace · XAC</title>
<style>{STYLE}</style><header><strong>XAC Permission Lab</strong><form>{hidden}<label>View as <select name="user">{options((*PEOPLE, "Guest"),who)}</select></label><input type="hidden" name="item" value="{esc(item)}"><button>Switch</button></form></header>
<div class="mast"><b class="tile" aria-hidden="true">RW</b><h1>{esc(site.title)}</h1><form style="margin-left:auto"><input type="hidden" name="user" value="{who}"><label>Site <select name="site">{site_options}</select></label><button>Open</button></form></div>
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
            case = args.get("site", "Redundant grant")
            site = self.server.sites[case]
            share = args.get("share", "")
            if who not in (*PEOPLE, "Guest") or item not in site.parents:
                return self.send_error(400)
            if op == "reset" and who == "Owner":
                self.server.sites[case] = Site(scenario=case)
                share = ""
            elif op == "link":
                site.share_link(who, item, args["audience"], args["role"], args.get("recipient", ""))
            else:
                site.change(who, item, op, args.get("principal"), args.get("role"), args.get("content", ""), share)
                if share and share not in site.links:
                    share = ""
        except PermissionError:
            return self.send_error(403)
        except (KeyError, ValueError):
            return self.send_error(400)
        self.send_response(303)
        self.send_header("Location", "/?" + urlencode(dict(site=case, user=who, item=item, share=share)))
        self.end_headers()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with HTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.sites = {case: Site(scenario=case) for case in CASES}
        server.token = secrets.token_urlsafe(32)
        address = f"http://127.0.0.1:{server.server_port}/"
        print(address, flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
