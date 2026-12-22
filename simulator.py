"""Local, in-memory permission laboratory. Run python3 simulator.py."""
import argparse
import html
import time
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from copy import deepcopy
from dataclasses import dataclass

PEOPLE = ("Owner", "Alice", "Bob", "Eve")
GROUPS = {"Researchers": {"Alice", "Bob"}}
EXTERNAL_USERS = ("Partner", "Supplier")
NAMED = PEOPLE + EXTERNAL_USERS
ROLES = {"Read": {"read", "download"}, "Edit": {"read", "download", "edit", "upload", "review", "manage lists"},
         "Contribute": {"read", "download", "edit", "upload", "review"}, "Review": {"read", "review"},
         "Block download": {"read"}, "Upload": {"upload"}}
ROLES["Full Control"] = ROLES["Edit"] | {"manage permissions"}
AUDIENCES = ("Anyone", "Organisation", "Specific people", "Existing access")
MODES = ("Members can share the site and content", "Members and editors can share content", "Owners only")
EXTERNAL = ("Internal only", "Existing guests", "New and existing guests", "Anyone")
SETTINGS = {
    "profile": ("Site membership source", ("Communication site", "Microsoft 365 group", "Private channel", "Shared channel")),
    "guest_days": ("Guest access lifetime in days (0 = unlimited)", ("0", "1", "7", "30", "90")),
    "sharing": ("Who can share", MODES),
    "external": ("Site external sharing", EXTERNAL),
    "tenant": ("Simulated tenant ceiling", EXTERNAL),
    "requests": ("Access requests", ("Enabled", "Disabled")),
    "default_link": ("Default link audience", AUDIENCES),
    "anonymous_role": ("Anyone link permissions", ("View and edit", "View only")),
    "expiry": ("Anyone link lifetime in days (0 = unlimited)", ("0", "1", "7", "30")),
    "restricted": ("Restrict site to Allowed site users", ("Disabled", "Enabled")),
    "domain": ("Allowed external organisations", ("Partner and supplier", "Partner only")),
    "external_sharers": ("Who can share externally", ("All eligible users", "Selected group")),
    "reshare": ("Guest external resharing", ("Disabled", "Enabled")),
    "folders": ("Folder sharing", ("Respect unique scopes", "Update accessible descendants")),
}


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
        self.original_tree = self.parents.copy()
        self.expected = {self.title: {"Members": "Edit", "Visitors": "Read"}, self.library: {"Researchers": "Read"}, **example.unique}
        self.scopes = deepcopy({**self.expected, **example.fault})
        self.events = []
        self.links = {}
        self.primary = {}
        self.groups = {**deepcopy(GROUPS), "Owners": {"Owner"}, "Members": set(), "Visitors": set(),
                       "Allowed site users": set(), "External sharers": set()}
        for source in ("Microsoft 365 group", "Private channel", "Shared channel"):
            self.groups[source + " owners"] = set()
            self.groups[source + " members"] = set()
        self.guests = {"Partner"}
        self.guest_since = {"Partner": time.time()}
        self.settings = {key: choices[0] for key, (_, choices) in SETTINGS.items()}
        self.settings.update(external="Anyone", tenant="Anyone", default_link="Existing access")
        self.protected = set()
        self.requests = {}
        self.reviews = {}

    def scope(self, item):
        while item not in self.scopes:
            item = self.parents[item]
        return item

    def owner(self, user):
        source = self.settings["profile"]
        return user == "Owner" or user in self.groups["Owners"] or user in self.groups.get(source + " owners", ())

    def members(self):
        return self.groups["Members"] | self.groups.get(self.settings["profile"] + " members", set())

    def invite(self, user):
        if user in EXTERNAL_USERS:
            self.guests.add(user)
            self.guest_since.setdefault(user, time.time())

    def configure(self, actor, changes, memberships):
        if not self.owner(actor):
            raise PermissionError("Site owner required")
        for key, value in changes.items():
            if key not in SETTINGS or value not in SETTINGS[key][1]:
                raise ValueError("Invalid setting")
        for group, users in memberships.items():
            if group not in self.groups or not set(users) <= set(NAMED):
                raise ValueError("Invalid membership")
        old_days = int(self.settings["expiry"])
        days = int(changes.get("expiry",old_days))
        if days and (not old_days or days < old_days):
            for link in self.links.values():
                if link["audience"] == "Anyone":
                    limit = time.time() + 86400*days
                    link["expires"] = min(limit, link["expires"] or limit)
        self.settings.update(changes)
        self.groups.update({group: set(users) for group, users in memberships.items()})
        self.groups["Owners"].add("Owner")

    def ceiling(self):
        return min(EXTERNAL.index(self.settings[k]) for k in ("tenant", "external"))

    def admitted(self, user):
        if user == "Owner":
            return True
        if self.settings["restricted"] == "Enabled" and user not in self.groups["Allowed site users"]:
            return False
        if user in EXTERNAL_USERS:
            days = int(self.settings["guest_days"])
            if days and user in self.guest_since and time.time() >= self.guest_since[user] + days * 86400:
                return False
            if self.settings["domain"] == "Partner only" and user == "Supplier":
                return False
            return self.ceiling() >= (1 if user in self.guests else 2)
        return True

    def can_share(self, actor, item, token=""):
        if self.owner(actor):
            return self.admitted(actor) or actor == "Owner"
        mode = self.settings["sharing"]
        if actor not in NAMED or not self.admitted(actor) or mode == MODES[2]:
            return False
        if item == self.title:
            return mode == MODES[0] and actor in self.members()
        return bool(self.reasons(actor, item, "edit", token) or
                    actor in self.members() and self.reasons(actor, item, token=token))

    def check_share(self, actor, item, role, audience, recipient, token=""):
        if not self.can_share(actor, item, token):
            raise PermissionError("Sharing is restricted")
        if item not in self.parents or role not in ROLES or audience not in AUDIENCES:
            raise ValueError("Invalid permission")
        external = audience == "Anyone" or recipient in EXTERNAL_USERS
        if external and not self.owner(actor):
            if self.settings["external_sharers"] == "Selected group" and actor not in self.groups["External sharers"]:
                raise PermissionError("External sharing restricted")
            if actor in EXTERNAL_USERS and self.settings["reshare"] != "Enabled":
                raise PermissionError("Guest resharing restricted")
        if recipient in EXTERNAL_USERS and not self.admitted(recipient):
            raise PermissionError("External recipient restricted")
        if audience == "Anyone" and (self.ceiling() < 3 or self.settings["restricted"] == "Enabled"):
            raise PermissionError("Anonymous sharing restricted")
        if audience == "Anyone" and self.settings["anonymous_role"] == "View only" and role not in ("Read","Block download"):
            raise PermissionError("Anonymous link is limited to view")
        if role == "Full Control" and not self.owner(actor):
            raise PermissionError("Only site owners may delegate full control")
        if not self.owner(actor) and audience != "Existing access":
            if not all(self.reasons(actor, item, action, token) for action in ROLES[role]):
                raise PermissionError("Permission exceeds your access")

    def covered(self, root, item, extra):
        while item != root:
            if item is None or item in self.scopes and item not in extra:
                return False
            item = self.parents[item]
        return True

    def propagation(self, actor, item, token, role, audience, recipient):
        if self.settings["folders"] != "Update accessible descendants":
            return set()
        candidates = set(self.scopes) - self.protected
        extra = set()
        for node in candidates:
            if node == item or not self.covered(item, node, candidates):
                continue
            if not self.reasons(actor, node, token=token):
                continue
            try:
                self.check_share(actor, node, role, audience, recipient, token)
            except PermissionError:
                continue
            extra.add(node)
        return extra

    def reasons(self, user, item, action="read", token=""):
        if not self.admitted(user) and user != "Owner":
            return []
        if self.owner(user):
            return ["Site owner"]
        scope = self.scope(item)
        grants = self.scopes[scope]
        paths = [principal for principal, role in grants.items()
                 if action in ROLES[role] and (principal == user or user in (self.members() if principal == "Members" else self.groups.get(principal, set())))]
        link = self.links.get(token)
        if link and (not link["expires"] or time.time() < link["expires"]) and action in ROLES[link["role"]]:
            audience = link["audience"]
            eligible = (audience == "Anyone" and self.ceiling() == 3 or
                        audience == "Organisation" and user in PEOPLE or
                        audience == "Specific people" and user == link["recipient"])
            if eligible and self.covered(link["item"], item, link["extra"]):
                paths.append(audience + " link")
        return paths

    def share_link(self, actor, item, audience, role, recipient="", *, primary=False, token=""):
        if item not in self.parents:
            raise ValueError("Unknown resource")
        if role == "Full Control":
            raise ValueError("Full Control requires a direct assignment")
        if audience == "Specific people" and recipient not in NAMED:
            raise ValueError("Choose a recipient")
        recipient = recipient if audience == "Specific people" else ""
        self.check_share(actor, item, role, audience, recipient, token)
        if primary and not self.owner(actor) and item in self.primary and self.links[self.primary[item]]["creator"] != actor:
            raise PermissionError("Only owners can replace another sharer’s primary link")
        if role == "Upload" and item in self.documents:
            raise ValueError("Upload requires a folder")
        key = self.primary.get(item) if primary else None
        if not key:
            key = secrets.token_urlsafe(24)
        days = int(self.settings["expiry"]) if audience == "Anyone" else 0
        self.links[key] = dict(creator=actor, item=item, audience=audience, role=role, recipient=recipient,
                               extra=self.propagation(actor, item, token, role, audience, recipient),
                               expires=time.time()+86400*days if days else None)
        self.events.append(dict(actor=actor, item=item, operation="share link", audience=audience, role=role))
        if primary:
            self.primary[item] = key
        if recipient in EXTERNAL_USERS:
            self.invite(recipient)
        return key

    def file_operation(self, actor, item, op, name, destination, token):
        if item not in self.documents or not self.reasons(actor, item, "edit", token):
            raise PermissionError("Document editing rights required")
        if op in ("move", "copy"):
            if destination not in self.parents or destination in self.documents or not self.reasons(actor, destination, "upload", token):
                raise PermissionError("Choose a writable destination folder")
        if op in ("rename", "copy") and (not name or name in self.parents or len(name) > 120 or "/" in name):
            raise ValueError("Choose a unique document name")
        if op == "move":
            self.parents[item] = destination
        elif op == "copy":
            self.parents[name] = destination
            self.documents[name] = self.documents[item]
        else:
            for mapping in (self.documents, self.parents, self.scopes, self.primary, self.reviews):
                if item in mapping:
                    value = mapping.pop(item)
                    if op == "rename":
                        mapping[name] = value
            if item in self.protected:
                self.protected.remove(item)
                if op == "rename":
                    self.protected.add(name)
            for key, link in list(self.links.items()):
                if link["item"] == item:
                    if op == "delete":
                        del self.links[key]
                        continue
                    link["item"] = name
                if item in link["extra"]:
                    link["extra"].remove(item)
                    if op == "rename":
                        link["extra"].add(name)
            for key in list(self.requests):
                if key[1] == item:
                    status = self.requests.pop(key)
                    if op == "rename":
                        self.requests[(key[0],name)] = status

    def change(self, actor, item, op, principal="", role="", content="", token=""):
        if item not in self.parents:
            raise ValueError("Unknown resource")
        if op in ("rename", "copy", "move", "delete"):
            self.file_operation(actor, item, op, principal, content, token)
        elif op == "edit":
            if item not in self.documents or not self.reasons(actor, item, "edit", token):
                raise PermissionError("Edit permission required")
            self.documents[item] = content
        elif op == "review" and item in self.documents and self.reasons(actor, item, "review", token):
            self.reviews.setdefault(item, []).append((actor, content))
        elif op == "upload" and item not in self.documents and self.reasons(actor, item, "upload", token):
            if not principal or principal in self.parents or "/" in principal or len(principal) > 120:
                raise ValueError("Choose a unique filename")
            self.documents[principal] = content
            self.parents[principal] = item
        elif op == "request" and actor in NAMED and self.settings["requests"] == "Enabled":
            self.requests[(actor, item)] = "Pending"
        elif op == "grant" and principal in (*NAMED, *self.groups) and role in ROLES:
            self.check_share(actor, item, role, "Specific people", principal, token)
            if not self.owner(actor) and principal in self.groups:
                if any(user in EXTERNAL_USERS for user in self.groups[principal]):
                    raise PermissionError("Use individual external recipients")
            extra = self.propagation(actor, item, token, role, "Specific people", principal)
            for target in {item, *extra}:
                old = self.scopes[self.scope(target)].get(principal)
                if old and not self.owner(actor) and not ROLES[old] <= ROLES[role]:
                    raise PermissionError("Only owners can replace a broader assignment")
            if item not in self.scopes:
                self.scopes[item] = self.scopes[self.scope(item)].copy()
            for target in {item, *extra}:
                self.scopes[target][principal] = role
            if principal in EXTERNAL_USERS:
                self.invite(principal)
        elif op == "renew" and self.owner(actor) and principal in self.guests:
            self.guest_since[principal] = time.time()
        elif op == "library" and item == self.title and self.reasons(actor, item, "manage lists", token):
            if not principal or principal in self.parents or len(principal) > 120 or "/" in principal:
                raise ValueError("Choose a unique library name")
            self.parents[principal] = self.title
        elif not self.owner(actor) and (op in ("approve", "decline") or not self.reasons(actor, item, "manage permissions", token)):
            raise PermissionError("Owner required")
        elif op == "unlink" and self.links.get(principal, {}).get("item") == item:
            del self.links[principal]
            if self.primary.get(item) == principal:
                del self.primary[item]
        elif op == "break" and item not in self.scopes:
            self.scopes[item] = self.scopes[self.scope(item)].copy()
        elif op == "restore" and item in self.scopes and self.parents[item] is not None:
            del self.scopes[item]
        elif op in ("approve", "decline") and self.requests.get((principal, item)) == "Pending":
            if op == "approve":
                self.change(actor, item, "grant", principal, role)
            self.requests[(principal, item)] = op
        elif op == "protect":
            self.protected.add(item)
        elif op == "unprotect":
            self.protected.discard(item)
        elif op == "revoke" and principal in self.scopes.get(item, {}):
            del self.scopes[item][principal]
        else:
            raise ValueError("Operation unavailable for this scope or assignment")
        self.events.append(dict(actor=actor, item=item, operation=op, principal=principal if op != "unlink" else "", role=role))

    def score(self):
        return {"Original resources preserved": self.parents == self.original_tree,
                "Approved permission scopes and grants": self.scopes == self.expected,
                "No additional sharing grants": all(v["audience"] == "Existing access" for v in self.links.values()),
                "Expected document access preserved": all(
                    bool(self.reasons(user, doc, action)) == (user in GROUPS["Researchers"] and action == "read")
                    for doc in self.documents for user in (*PEOPLE[1:], *EXTERNAL_USERS, "Guest") for action in ("read", "edit"))}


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
aside{border-left:1px solid #d2dddd;background:#fafcfb}aside details{margin:14px 0;border-top:1px solid #d2dddd;padding-top:10px}summary{cursor:pointer;font-weight:600}.mast{flex-wrap:wrap}aside h2{margin-top:0}table{border-collapse:collapse;width:100%}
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
        if share in site.links and item not in site.parents:
            item = site.links[share]["item"]
        if who not in (*NAMED, "Guest") or item not in site.parents:
            return self.send_error(400)
        if share and share not in site.links:
            return self.send_error(410, "Sharing link expired or revoked")
        context = dict(site=case, share=share)
        visible = [i for i in site.parents if site.reasons(who, i, token=share)]
        navigable = set(visible)
        for resource in visible:
            parent = site.parents[resource]
            while parent is not None:
                navigable.add(parent)
                parent = site.parents[parent]
        def link(name, label=None):
            href = esc(urlencode(dict(**context, user=who, item=name)))
            return f'<a href="?{href}">{esc(label or name)}</a>'

        nav = "".join(f'<li>{link(i)}</li>' for i in site.parents if i in navigable and i not in site.documents)
        folder = site.parents[item] if item in site.documents else item
        ancestors = []
        cursor = folder
        while cursor is not None:
            if cursor in navigable:
                ancestors.append(link(cursor))
            cursor = site.parents[cursor]
        crumbs = ' <span>›</span> '.join(reversed(ancestors))
        rows = []
        for name in site.parents:
            if name not in navigable or site.parents[name] != folder:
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
                    f'<input type="hidden" name="user" value="{who}"><input type="hidden" name="item" value="{esc(item)}">'
                    f'<input type="hidden" name="op" value="{op}">{fields}<button>{label}</button></form>')
        body = "<p>You don’t have access to this item.</p>"
        if item in visible:
            body = f'<h2>Item details</h2><strong>{esc(item)}</strong>'
            if item in site.documents:
                preview = f'<section class="preview"><h2>{esc(item)}</h2><pre>{esc(site.documents[item])}</pre></section>'
                if site.reasons(who, item, "edit", share):
                    preview += form("edit", "Save document", f'<textarea aria-label="Document content" name="content">{esc(site.documents[item])}</textarea>')
        if site.reasons(who, item, "download", share) and item in site.documents:
            download = esc(urlencode(dict(**context, user=who, item=item, download="1")))
            preview += f'<p><a href="?{download}" download>Download</a></p>'
        if "download" in args:
            if item not in site.documents or not site.reasons(who, item, "download", share):
                return self.send_error(403)
            return self.reply(200, site.documents[item], "text/plain")
        if item in site.documents and site.reasons(who, item, "review", share):
            preview += form("review", "Add comment", '<label>Comment <textarea name="content" required></textarea></label>')
        if item in visible:
            for author, comment in site.reviews.get(item, []):
                preview += f'<p><strong>{esc(author)}</strong> {esc(comment)}</p>'
        if item == site.title and site.reasons(who, item, "manage lists", share):
            body += form("library", "Create library", '<label>Library name <input name="principal" required></label>')
        if item not in site.documents and site.reasons(who, item, "upload", share):
            body += form("upload", "Upload simulated file", '<label>File name <input name="principal" required></label><label>Contents <textarea name="content"></textarea></label>')
        if item not in visible and who in NAMED and site.settings["requests"] == "Enabled":
            body += form("request", "Request access")
        if item in site.documents and site.reasons(who, item, "edit", share):
            targets = [node for node in site.parents if node not in site.documents and site.reasons(who, node, "upload", share)]
            name_field = '<label>New name <input name="principal" required></label>'
            destination = '<label>Destination <select name="content">'+options(targets)+'</select></label>'
            body += '<details><summary>File actions</summary>'+form("rename","Rename",name_field)
            if targets:
                body += form("move","Move",destination)+form("copy","Copy",name_field+destination)
            body += form("delete","Delete document")+'</details>'
        site_controls = ""
        if site.reasons(who, item, "manage permissions", share):
            scope = site.scope(item)
            body += '<details><summary>Manage access</summary>'
            body += f"<p>Inherits permissions from {esc(scope)}</p>" if scope != item else "<p>Unique permissions</p>"
            if scope != item:
                body += form("break", "Stop inheriting permissions")
            else:
                for p, r in site.scopes[item].items():
                    body += form("revoke", f"Remove {esc(p)} · {r}", f'<input type="hidden" name="principal" value="{esc(p)}">')
                if site.parents[item]:
                    body += form("restore", "Restore inheritance")
            body += form("unprotect" if item in site.protected else "protect",
                         "Allow folder sharing updates" if item in site.protected else "Block folder sharing updates")
            body += "</details>"
        if site.can_share(who, item, share):
            body += "<details><summary>Share</summary>"
            body += form("grant", "Grant access", f'<select name="principal">{options((*NAMED[1:], *site.groups))}</select><select name="role">{options(ROLES)}</select>')
            body += form("link", "Create link", '<label>Audience <select name="audience">'+options(AUDIENCES, site.settings["default_link"])+'</select></label><label> Permission <select name="role">'+options([role for role in ROLES if role != "Full Control"])+'</select></label><label> Recipient for specific people <select name="recipient">'+options(NAMED[1:])+'</select></label><label>Link type <select name="kind"><option>Additional</option><option>Primary</option></select></label>')
            for key, settings in site.links.items():
                if (site.owner(who) or settings["creator"] == who) and settings["item"] == item:
                    href = "/?" + urlencode(dict(site=case, item=item, share=key))
                    label = settings["audience"]
                    if label == "Specific people":
                        label += " · " + settings["recipient"]
                    if label != "Existing access":
                        label += " · " + settings["role"]
                    body += f'<p><a href="{esc(href)}">Open {esc(label)} link</a> <button type="button" onclick="navigator.clipboard.writeText(this.previousElementSibling.href).then(() => this.textContent = &quot;Copied&quot;).catch(() => this.textContent = &quot;Copy the link address above&quot;)">Copy link</button></p>'
                    if site.owner(who):
                        body += form("unlink", "Revoke link", f'<input type="hidden" name="principal" value="{key}">')
            body += "</details>"
        elif item in visible and who in NAMED:
            body += "<details><summary>Share</summary><p>Sharing is restricted for this item.</p></details>"
        settings_url = "?" + esc(urlencode(dict(site=case, user=who, item=item, page="settings")))
        if site.owner(who):
            site_controls = f'<a href="{settings_url}">Site permissions</a>' + form("reset", "Reset this site")
        if args.get("page") == ["settings"]:
            if not site.owner(who):
                return self.send_error(403)
            fields = "".join(f'<p><label>{label} <select name="{key}">{options(choices, site.settings[key])}</select></label></p>'
                             for key, (label, choices) in SETTINGS.items())
            for group, members in site.groups.items():
                fields += f'<fieldset><legend>{esc(group)}</legend>'
                for person in NAMED:
                    checked = "checked" if person in members else ""
                    fields += f'<label><input type="checkbox" name="member_{esc(group)}_{person}" {checked}> {person}</label> '
                fields += "</fieldset>"
            content = form("configure", "Save site permissions", fields)
            for person in sorted(site.guests):
                content += form("renew", f"Renew access for {person}", f'<input type="hidden" name="principal" value="{person}">')
            for (person, target), status in site.requests.items():
                if status == "Pending":
                    fields = f'<input type="hidden" name="principal" value="{person}"><input type="hidden" name="target" value="{esc(target)}">'
                    content += f'<h3>{person} · {esc(target)}</h3>' + form("approve", "Approve", fields + '<select name="role">'+options(ROLES)+'</select>') + form("decline", "Decline", fields)
            return self.reply(200, f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Site permissions</title><style>{STYLE}</style><header>{esc(site.title)}</header><section class="library">{link(site.library, "Back to library")}<h1>Site permissions</h1>{content}</section></html>')

        site_options = "".join(f'<option value="{esc(k)}" {"selected" if k == case else ""}>{esc(v.title)}</option>' for k,v in CASES.items())
        self.reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(item)} · {esc(site.title)}</title>
<style>{STYLE}</style><header><strong>Sites</strong><form>{hidden}<label>View as <select name="user">{options((*NAMED, "Guest"),who)}</select></label><input type="hidden" name="item" value="{esc(item)}"><button>Switch</button></form></header>
<div class="mast"><b class="tile" aria-hidden="true">{esc("".join(word[0].upper() for word in site.title.split()[:2]))}</b><h1>{esc(site.title)}</h1><form style="margin-left:auto"><input type="hidden" name="user" value="{who}"><label>Site <select name="site">{site_options}</select></label><button>Open</button></form>{site_controls}</div>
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
            if who not in (*NAMED, "Guest") or item not in site.parents:
                return self.send_error(400)
            if op == "configure":
                settings = {k: args[k] for k in SETTINGS}
                memberships = {group: {person for person in NAMED if f"member_{group}_{person}" in args}
                               for group in site.groups}
                site.configure(who, settings, memberships)
            elif op in ("approve","decline"):
                site.change(who, args["target"], op, args["principal"], args.get("role"))
            elif op == "reset" and site.owner(who):
                self.server.sites[case] = Site(scenario=case)
                share = ""
            elif op == "link":
                site.share_link(who, item, args["audience"], args["role"], args.get("recipient", ""), primary=args.get("kind") == "Primary", token=share)
            else:
                parent = site.parents[item]
                site.change(who, item, op, args.get("principal"), args.get("role"), args.get("content", ""), share)
                if op == "rename":
                    item = args["principal"]
                elif op == "delete":
                    item = parent
                if share and share not in site.links:
                    share = ""
        except PermissionError as error:
            return self.send_error(403, str(error))
        except (KeyError, ValueError) as error:
            return self.send_error(400, str(error))
        self.send_response(303)
        location = dict(site=case, user=who, item=item, share=share)
        if op in ("configure", "approve", "decline", "renew") and site.owner(who):
            location["page"] = "settings"
        self.send_header("Location", "/?" + urlencode(location))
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
