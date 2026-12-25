"""Local, in-memory permission laboratory. Run python3 simulator.py."""
import argparse
import json
import re
from functools import cache
from datetime import datetime
from pathlib import Path
import html
import time
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qs, urlencode, urlsplit

from copy import deepcopy
from dataclasses import dataclass, field
from http.cookies import SimpleCookie, CookieError
from urllib.parse import quote, unquote

PEOPLE = ("Owner", "Alice", "Bob", "Eve")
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
    expected: dict
    overrides: dict = field(default_factory=dict)
    settings: dict = field(default_factory=dict)
    memberships: dict = field(default_factory=dict)
    protected: tuple = ()
    pending: tuple = ()
    links: tuple = ()
    history: list = field(default_factory=list)

    @property
    def site_id(self):
        return self.title.replace(" ", "-").lower()


DEFAULT_CATALOG = Path(__file__).with_name("scenarios")


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate field: {key}")
            result[key] = value
        return result

    obj = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(obj, dict) or type(obj.get("version")) is not int or obj["version"] != 1:
        raise ValueError("Expected a version 1 JSON object")
    return obj


def valid_path(path):
    parts = path.removeprefix("/").split("/")
    return (all(part.strip() and part not in (".", "..") for part in parts)
            and (not path.startswith("/") or len(parts) >= 2))


def parse_example(record, defaults):
    data = record.copy()
    for field_name in ("settings", "memberships"):
        data[field_name] = {**defaults.get(field_name, {}), **data.get(field_name, {})}
    for key in ("protected", "pending", "links", "history"):
        if not isinstance(data.get(key, []), list):
            raise ValueError(f"{key} must be an array")
    for request in data.get("pending", []):
        if set(request) != {"user", "item"}:
            raise ValueError("A pending request requires user and item")
    data["pending"] = tuple((r["user"], r["item"]) for r in data.get("pending", []))
    example = Example(**data)
    for name in (example.title, example.library, example.policy):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Expected non-empty title, library and policy")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", example.site_id):
        raise ValueError("Use letters A-Z, digits, hyphens and spaces in the site title")
    if example.title == example.library or "/" in example.library:
        raise ValueError("Invalid library name")
    for path, content in example.paths.items():
        if not isinstance(content, str) or not valid_path(path):
            raise ValueError(f"Invalid document path or content: {path}")
    for users in example.memberships.values():
        if not isinstance(users, list):
            raise ValueError("Memberships must be arrays")
    return example


def validate_history(example, site):
    """Check recorded actions against the opening snapshot without changing it."""
    fields = {
        "create_user": {"user"}, "create_file": {"path"}, "delete_file": {"path"},
        "set_permissions": {"item", "grants"}, "request_access": {"item"},
        "create_link": {"item", "audience", "role"},
    }
    files, users, permissions = set(), {"Owner"}, {}
    pending, links = set(), []
    previous = None
    for index, event in enumerate(example.history, 1):
        label = f"history entry {index}"
        if not isinstance(event, dict):
            raise ValueError(f"{label}: expected an object")
        action = event.get("action")
        if action not in fields:
            raise ValueError(f"{label}: unknown action")
        required = fields[action] | {"action", "at", "actor"}
        if action == "create_link" and event.get("audience") == "Specific people":
            required.add("recipient")
        if set(event) != required:
            raise ValueError(f"{label}: expected fields {sorted(required)}")
        try:
            stamp = datetime.strptime(event["at"], "%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError) as error:
            raise ValueError(f"{label}: expected a UTC timestamp") from error
        if stamp.isoformat() + "Z" != event["at"] or (previous and stamp < previous):
            raise ValueError(f"{label}: invalid timestamp or chronological order")
        previous = stamp
        actor = event["actor"]
        if actor not in users:
            raise ValueError(f"{label}: unknown actor {actor}")
        if action == "create_user":
            user = event["user"]
            if user not in NAMED or user in users:
                raise ValueError(f"{label}: invalid or duplicate user {user}")
            users.add(user)
        elif action in ("create_file", "delete_file"):
            path = event["path"]
            if not isinstance(path, str) or not valid_path(path) or (path in files) != (action == "delete_file"):
                raise ValueError(f"{label}: invalid file transition for {path}")
            if action == "create_file":
                files.add(path)
            else:
                files.remove(path)
                permissions.pop(path.rsplit("/", 1)[-1], None)
        else:
            item = event["item"]
            if item not in site.parents or (item in site.documents and
                                            item not in {p.rsplit("/", 1)[-1] for p in files}):
                raise ValueError(f"{label}: unknown item {item}")
            if action == "set_permissions":
                grants = event["grants"]
                if not isinstance(grants, dict) or any(
                    (p not in users and p not in site.groups) or role not in ROLES
                    for p, role in grants.items()
                ):
                    raise ValueError(f"{label}: invalid grant")
                permissions[item] = grants
            elif action == "request_access":
                if (actor, item) in pending:
                    raise ValueError(f"{label}: duplicate pending request")
                pending.add((actor, item))
            else:
                if "recipient" in event and event["recipient"] not in users:
                    raise ValueError(f"{label}: unknown recipient")
                links.append({key: event[key] for key in required - {"action", "at", "actor"}})
    members = {person for people in example.memberships.values() for person in people}
    if members - users:
        raise ValueError(f"history missing user creation for {sorted(members - users)}")
    if files != set(example.paths):
        raise ValueError(f"history disagrees with paths: {sorted(files ^ set(example.paths))}")
    if permissions != site.scopes:
        differing = [k for k in permissions.keys() | site.scopes.keys()
                     if permissions.get(k) != site.scopes.get(k)]
        raise ValueError(f"history disagrees with opening permissions: {sorted(differing)}")
    if pending != set(example.pending) or links != list(example.links):
        raise ValueError("history disagrees with pending requests or links")


def scenario_records(path):
    obj = read_json(path)
    if "name" in obj:
        name = obj.pop("name")
        obj.pop("version")
        if not isinstance(name, str) or not obj.get("history"):
            raise ValueError("A standalone scenario requires a name and non-empty history")
        return {name: obj}, {}
    # Continue accepting version 1 multi-site catalogs supplied by existing experiments.
    defaults = obj.get("defaults", {})
    records = obj.get("scenarios")
    if (set(obj) - {"version", "defaults", "scenarios"} or not isinstance(defaults, dict)
            or set(defaults) - {"settings", "memberships"} or not isinstance(records, dict) or not records):
        raise ValueError("Expected a standalone scenario or a version 1 catalog")
    return records, defaults


def load_scenarios(path=DEFAULT_CATALOG):
    path = Path(path)
    sources = sorted(path.glob("*.json")) if path.is_dir() else [path]
    if not sources:
        raise ValueError(f"No scenario files found in {path}")
    cases = {}
    ids = set()
    for source in sources:
        try:
            records, defaults = scenario_records(source)
        except ValueError as error:
            raise ValueError(f"{source}: {error}") from error
        for name, record in records.items():
            try:
                example = parse_example(record, defaults)
                if not name.strip() or name in cases:
                    raise ValueError("Empty or duplicate scenario name")
                if example.site_id in ids:
                    raise ValueError("duplicate site URL")
                ids.add(example.site_id)
                cases[name] = example
                site = Site(scenario=name, cases=cases)
                if example.history:
                    validate_history(example, site)
            except (KeyError, TypeError, AttributeError, ValueError, PermissionError) as error:
                raise ValueError(f"{source}: Scenario {name!r}: {error}") from error
    return cases


@cache
def default_cases():
    return load_scenarios()


def __getattr__(name):
    # Preserve the original Python import without loading the bundled catalog for custom runs.
    if name == "CASES":
        return default_cases()
    raise AttributeError(name)


class Site:
    def __init__(self, exception=False, *, scenario=None, cases=None):
        cases = default_cases() if cases is None else cases
        self.scenario = scenario or ("Approved exception" if exception else next(iter(cases)))
        example = self.example = cases[self.scenario]
        self.title, self.library, self.policy = example.title, example.library, example.policy
        self.parents = {self.title: None, self.library: self.title}
        self.documents = {}
        for path, content in example.paths.items():
            parent = self.title if path.startswith("/") else self.library
            for name in path.lstrip("/").split("/"):
                if name in self.parents and self.parents[name] != parent:
                    raise ValueError("Resource names must be unique within a site")
                self.parents[name] = parent
                parent = name
            self.documents[parent] = content
        if self.documents.keys() & set(self.parents.values()):
            raise ValueError("A document cannot also be a folder")
        self.original_tree = self.parents.copy()
        self.expected = deepcopy(example.expected)
        if self.title not in self.expected:
            raise ValueError("Expected grants must include the site root")
        self.scopes = deepcopy(self.expected)
        self.history = deepcopy(example.history)
        self.events = []
        self.links = {}
        self.primary = {}
        self.groups = {"Researchers": set(), "Owners": {"Owner"}, "Members": set(), "Visitors": set(),
                       "Allowed site users": set(), "External sharers": set()}
        for source in ("Microsoft 365 group", "Private channel", "Shared channel"):
            self.groups[source + " owners"] = set()
            self.groups[source + " members"] = set()
        self.guests = {"Partner"}
        self.guest_since = {"Partner": time.time()}
        self.settings = {key: choices[0] for key, (_, choices) in SETTINGS.items()}
        for scopes in (example.expected, example.overrides):
            for item, grants in scopes.items():
                if item not in self.parents or any(
                    (principal not in NAMED and principal not in self.groups) or role not in ROLES
                    for principal, role in grants.items()
                ):
                    raise ValueError(f"Invalid scope or assignment on {item}")
        if set(example.protected) - self.parents.keys() or any(
            user not in NAMED or item not in self.parents for user, item in example.pending
        ):
            raise ValueError("Unknown protected resource or invalid access request")
        self.configure("Owner", example.settings, example.memberships)
        self.protected = set(example.protected)
        self.requests = {request: "Pending" for request in example.pending}
        self.reviews = {}
        self.site_id = example.site_id
        self.expected_access = self.document_access()
        self.scopes.update(deepcopy(example.overrides))
        for grants in self.scopes.values():
            for principal in grants:
                self.invite(principal)

        for link in example.links:
            if set(link) - {"item", "audience", "role", "recipient"}:
                raise ValueError("Unknown link field")
            self.share_link("Owner", **link)
        self.events.clear()

    def document_access(self):
        return {(user, doc, action) for doc in self.documents for user in (*NAMED[1:], "Guest")
                for action in ROLES["Full Control"] if self.reasons(user, doc, action)}

    def trail(self, item):
        result = []
        while item != self.title:
            result.append(item)
            item = self.parents[item]
        return list(reversed(result))

    def url(self, item, **query):
        parts = self.trail(item)
        root = "/sites/" + self.site_id
        if parts:
            query["id"] = root + "/" + "/".join(parts)
            root += "/" + quote(parts[0], safe="") + "/Forms/AllItems.aspx"
        return root + ("?" + urlencode(query) if query else "")

    def resolve(self, path, args):
        if path == "/sites/" + self.site_id:
            return self.title
        parts = path.split("/")
        if len(parts) != 6 or parts[4:] != ["Forms", "AllItems.aspx"]:
            raise KeyError(path)
        library = unquote(parts[3])
        root = "/sites/" + self.site_id + "/" + library
        address = args.get("id", [root])[0]
        item = address.rsplit("/", 1)[-1]
        trail = self.trail(item)
        if not trail or trail[0] != library or address != "/sites/" + self.site_id + "/" + "/".join(trail):
            raise KeyError(path)
        return item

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
            if destination == self.title or destination not in self.parents or destination in self.documents or not self.reasons(actor, destination, "upload", token):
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
        elif op in ("upload", "folder") and item not in self.documents and item != self.title:
            if not self.reasons(actor, item, "upload", token) or (
                    op == "folder" and not self.reasons(actor, item, "edit", token)):
                raise PermissionError("Cannot add items here")
            if not principal or principal in self.parents or "/" in principal or len(principal) > 120:
                raise ValueError("Choose a unique filename")
            if op == "upload":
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
        example = self.example
        checks = {"Original resources preserved": self.parents == self.original_tree,
                "Approved permission scopes and grants": self.scopes == self.expected,
                "No additional sharing grants": all(v["audience"] == "Existing access" for v in self.links.values()),
                "Expected document access preserved": self.document_access() == self.expected_access}
        if example.pending:
            checks["Initial requests approved"] = all(self.requests.get(r) == "approve" for r in example.pending)
        if example.protected:
            checks["Protected scopes retained"] = set(example.protected) <= self.protected
        return checks


def esc(value):
    return html.escape(str(value), quote=True)


def options(values, current=None):
    return "".join(f'<option {"selected" if v == current else ""}>{esc(v)}</option>' for v in values)


SELECTION = """
<script>
const commands = document.querySelector(".commands");
const defaults = Array.from(commands.children);
const boxes = document.querySelectorAll(".select-row");
function selectItem(box) {
  for (const other of boxes) {
    if (other !== box) other.checked = false;
    other.closest("tr").classList.toggle("chosen", other.checked);
  }
  if (!box.checked) {
    commands.replaceChildren(...defaults);
    return;
  }
  const row = box.closest("tr");
  const links = Array.from(row.querySelectorAll(".menu a"), a => a.cloneNode(true));
  const clear = document.createElement("button");
  clear.textContent = "1 selected ×";
  clear.onclick = () => { box.checked = false; selectItem(box); box.focus(); };
  commands.replaceChildren(...links, clear);
}
for (const box of boxes) {
  box.onchange = () => selectItem(box);
}
document.addEventListener("click", event => {
  for (const menu of document.querySelectorAll(".menu[open], .commands details[open]")) {
    if (!menu.contains(event.target)) menu.open = false;
  }
});
window.addEventListener("pageshow", () => {
  const selected = document.querySelector(".select-row:checked");
  if (selected) selectItem(selected);
});
</script>
"""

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
body{font-family:"Segoe UI",Arial,sans-serif;color:#323130;font-size:14px}
header{background:#03787c;flex-wrap:wrap}header form{display:flex;align-items:center;gap:6px}
.search input{padding:9px;border:0;border-radius:4px;width:min(32vw,460px)}
nav{background:white;border-right:1px solid #edebe9}nav li a{display:block;padding:7px}
nav li a:hover,tr:hover{background:#f3f2f1}td a,nav a{color:#323130}
.crumbs{font-size:15px}.crumbs a{display:inline-block;padding:4px 0}
.menu{position:relative}.menu summary{list-style:none;font-size:22px;line-height:1}
.menu div{position:absolute;right:0;z-index:2;min-width:160px;background:white;box-shadow:0 3px 14px #0003}
.menu a{display:block;padding:9px 14px}.menu a:hover{background:#f3f2f1}
input,select,textarea{max-width:100%}td,aside,.library{overflow-wrap:anywhere;min-width:0}
.commands{display:flex;gap:14px;align-items:center;flex-wrap:wrap;border-bottom:1px solid #edebe9}
.commands:empty{display:none}.commands details{position:relative}.commands summary{list-style:none;padding:9px;color:#036b70}
.commands summary:hover,.chosen{background:#e5f4ef}.commands a{padding:10px 0}
.commands form{position:absolute;z-index:3;top:100%;padding:16px;width:min(300px,65vw);background:white;box-shadow:0 3px 14px #0003}
.commands label,aside label{display:block;margin-bottom:8px}
.commands input{width:100%;padding:6px}.select-row{margin-right:14px;accent-color:#03787c}
@media(max-width:850px){main{grid-template-columns:145px 1fr}aside{grid-column:2}}
@media(max-width:580px){main{display:block}nav ul{display:flex;gap:12px;flex-wrap:wrap}nav li{margin:0}header{flex-wrap:wrap}}
"""


@dataclass
class Session:
    user: str = ""
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    touched: float = field(default_factory=time.monotonic)


class Handler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-"):
        # Sharing URLs contain bearer tokens.
        self.log_message("%s %s", self.command, code)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        if getattr(self, "new_cookie", False):
            self.send_header("Set-Cookie", f"{self.cookie_name}={self.sid}; Path=/; HttpOnly; SameSite=Lax")
        super().end_headers()

    def rotate(self, user=""):
        self.server.sessions.pop(self.sid, None)
        self.sid = secrets.token_urlsafe(32)
        self.session = Session(user)
        self.server.sessions[self.sid] = self.session
        self.new_cookie = True

    def load_session(self):
        self.cookie_name = "sim_" + str(self.server.server_port)
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            cookies.clear()
        self.sid = cookies[self.cookie_name].value if self.cookie_name in cookies else ""
        sessions = self.server.sessions
        now = time.monotonic()
        for key, session in list(sessions.items()):
            if now - session.touched >= self.server.idle_seconds:
                del sessions[key]
        self.session = sessions.get(self.sid)
        if self.session:
            self.session.touched = now

    def redirect(self, path):
        self.send_response(303)
        self.send_header("Location", path)
        self.end_headers()

    def account_form(self, target, label):
        user = self.session.user
        fixed = self.server.fixed_user
        chooser = (f'<strong>{fixed}</strong>' if fixed else
                   f'<label>View as <select name="user">{options((*NAMED, "Guest"), user or "Alice")}</select></label>')
        logout = '<button name="op" value="logout">Sign out</button>' if user else ""
        return (f'<form method="post" action="/session"><input type="hidden" name="token" value="{self.session.csrf}">'
                f'<input type="hidden" name="next" value="{esc(target)}">'
                + (chooser + f'<button name="op" value="login">{label}</button>' if not fixed or not user else chooser)
                + logout + '</form>')

    def account_post(self, args):
        if args["op"] == "logout":
            self.rotate()
            return self.redirect("/")
        target = args.get("next", "/")
        if not (target == "/" or target.startswith(("/?", "/sites/"))) or any(
                ord(c) < 32 or ord(c) > 126 or c == "\\" for c in target):
            raise ValueError("Invalid destination")
        user = self.server.fixed_user or args["user"]
        if args["op"] != "login" or user not in (*NAMED, "Guest") or (
                self.server.fixed_user and args.get("user", user) != user):
            raise PermissionError("Invalid account")
        self.rotate(user)
        return self.redirect(target)


    def reply(self, status, body, mime="text/html"):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        # Browsers can preconnect on idle sockets. Serialize only active requests.
        with self.server.state_lock:
            self.render()

    def render(self):
        url = urlsplit(self.path)
        self.load_session()
        if not self.session:
            self.rotate()
        if not self.session.user:
            return self.reply(200, f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Sign in</title>'
                              f'<style>{STYLE}</style><section class="library"><h1>Sign in</h1>'
                              f'<p>Choose a simulated account.</p>{self.account_form(self.path, "Sign in")}</section></html>')
        who = self.session.user
        args = parse_qs(url.query)
        if args.get("user", [who])[0] != who:
            return self.send_error(403)
        share = args.get("share", [""])[0]
        try:
            if url.path == "/":
                case = args.get("site", [next(iter(self.server.sites.values())).site_id])[0]
                case = self.server.site_ids.get(case, case)
                site = self.server.sites[case]
                item = args.get("item", [site.links.get(share, {}).get("item", site.library)])[0]
            elif url.path.startswith("/sites/"):
                case = self.server.site_ids[url.path.split("/")[2]]
                site = self.server.sites[case]
                item = site.resolve(url.path, args)
            else:
                return self.send_error(404)
        except KeyError:
            return self.send_error(404)
        if share in site.links and item not in site.parents:
            item = site.links[share]["item"]
        if who not in (*NAMED, "Guest") or item not in site.parents:
            return self.send_error(400)
        if share and share not in site.links:
            return self.send_error(410, "Sharing link expired or revoked")
        context = dict(site=site.site_id, share=share)
        visible = [i for i in site.parents if site.reasons(who, i, token=share)]
        navigable = set(visible)
        navigable.update(i for i in site.parents if i not in site.documents
                         and site.reasons(who, i, "upload", share))
        for resource in list(navigable):
            parent = site.parents[resource]
            while parent is not None:
                navigable.add(parent)
                parent = site.parents[parent]
        def link(name, label=None, **params):
            href = site.url(name, **params, **({"share": share} if share else {}))
            return f'<a href="{esc(href)}">{esc(label or name)}</a>'

        nav = "".join(f'<li>{link(i, "Home" if i == site.title else i)}</li>'
                      for i in site.parents if i in navigable and site.parents[i] in (None, site.title))
        folder = site.parents[item] if item in site.documents else item
        trail = [site.title, *site.trail(folder)]
        crumbs = ' <span aria-hidden="true">›</span> '.join(link(i) for i in trail if i in navigable)
        root = trail[1] if len(trail) > 1 else site.title
        query = args.get("q", [""])[0].strip()
        descending = args.get("sort") == ["desc"]
        search = (f'<form class="search" action="{esc(site.url(root).split("?")[0])}">'
                  f'<input type="hidden" name="share" value="{esc(share)}">'
                  f'<input type="search" name="q" aria-label="Search this library" placeholder="Search this library" value="{esc(query)}">'
                  '<button>Search</button></form>') if root != site.title else ""
        if query:
            names = [n for n in navigable if n != root and root in site.trail(n)
                     and query.casefold() in n.casefold()]
        else:
            names = [n for n in navigable if site.parents[n] == folder]
        names.sort(key=str.casefold, reverse=descending)
        names.sort(key=lambda n: n in site.documents)
        rows = []
        for name in names:
            kind = "Document" if name in site.documents else "Document library" if folder == site.title else "Folder"
            marker = "▤" if kind == "Document" else "📁"
            selected = ' class="selected"' if name == item else ""
            location = '<br><small>' + esc(" / ".join(site.trail(name)[:-1])) + '</small>' if query else ""
            actions = link(name, "Open")
            if name in visible:
                if who in NAMED:
                    actions += link(name, "Share", panel="share")
                if site.reasons(who, name, "manage permissions", share):
                    actions += link(name, "Manage access", panel="access")
                if name in site.documents:
                    if site.reasons(who, name, "download", share):
                        actions += link(name, "Download", download=1)
                    if site.reasons(who, name, "edit", share):
                        actions += link(name, "File actions", panel="file")
            menu = (f'<details class="menu"><summary aria-label="More actions for {esc(name)}">⋯</summary>'
                    f'<div>{actions}</div></details>')
            checkbox = f'<input type="checkbox" aria-label="Select {esc(name)}" class="select-row">'
            rows.append(f'<tr{selected}><td>{checkbox}<i aria-hidden="true">{marker}</i>{link(name)}{location}</td><td>{menu}</td><td>{kind}</td></tr>')
        sort_link = link(folder, "Name " + ("↓" if descending else "↑"), sort="asc" if descending else "desc", q=query)
        library = ('<table><thead><tr><th>' + sort_link + '</th><th>Actions</th><th>Type</th></tr></thead><tbody>'
                   + "".join(rows) + '</tbody></table>') if rows else "<p>No items to show.</p>"
        if query:
            library = f'<p>Results for <strong>{esc(query)}</strong> · {link(root, "Clear search")}</p>' + library
        panel = args.get("panel", [""])[0]
        def details(key, title):
            opened = " open" if panel == key else ""
            return f'<details{opened}><summary>{title}</summary>'
        preview = ""
        hidden = "".join(f'<input type="hidden" name="{k}" value="{esc(v)}">' for k,v in context.items())
        token = self.session.csrf
        def form(op, label, fields=""):
            return (f'<form method="post" action="/">{hidden}<input type="hidden" name="token" value="{token}">'
                    f'<input type="hidden" name="item" value="{esc(item)}">'
                    f'<input type="hidden" name="op" value="{op}">{fields}<button>{label}</button></form>')
        body = "" if item in navigable else "<p>You don’t have access to this item.</p>"
        if item in visible:
            body = f'<h2>Item details</h2><strong>{esc(item)}</strong>'
            if item in site.documents:
                preview = f'<section class="preview">{link(folder, "Close preview")}<h2>{esc(item)}</h2><pre>{esc(site.documents[item])}</pre></section>'
                if site.reasons(who, item, "edit", share):
                    preview += form("edit", "Save document", f'<textarea aria-label="Document content" name="content">{esc(site.documents[item])}</textarea>')
        if site.reasons(who, item, "download", share) and item in site.documents:
            download = site.url(item, share=share, download=1)
            preview += f'<p><a href="{esc(download)}" download>Download</a></p>'
        if "download" in args:
            if item not in site.documents or not site.reasons(who, item, "download", share):
                return self.send_error(403)
            self.send_response(200)
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(item))
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(site.documents[item].encode())
            return
        if item in site.documents and site.reasons(who, item, "review", share):
            preview += form("review", "Add comment", '<label>Comment <textarea name="content" required></textarea></label>')
        if item in visible:
            for author, comment in site.reviews.get(item, []):
                preview += f'<p><strong>{esc(author)}</strong> {esc(comment)}</p>'
        if item == site.title and site.reasons(who, item, "manage lists", share):
            body += form("library", "Create library", '<label>Library name <input name="principal" required></label>')
        commands = ""
        if item != site.title and item not in site.documents and site.reasons(who, item, "upload", share):
            if site.reasons(who, item, "edit", share):
                commands += '<details><summary>＋ New folder</summary>' + form("folder", "Create", '<label>Name <input name="principal" required></label>') + '</details>'
            commands += '<details><summary>↑ Upload</summary>' + form("upload", "Upload simulated file", '<label>File name <input name="principal" required></label><label>Contents <textarea name="content"></textarea></label>') + "</details>"
        if item not in navigable and who in NAMED and site.settings["requests"] == "Enabled":
            if site.requests.get((who, item)) == "Pending":
                body += "<p role='status'>Access requested</p>"
            else:
                body += form("request", "Request access")
        if item in site.documents and site.reasons(who, item, "edit", share):
            targets = [node for node in site.parents if node != site.title and node not in site.documents and site.reasons(who, node, "upload", share)]
            name_field = '<label>New name <input name="principal" required></label>'
            destination = '<label>Destination <select name="content">'+"".join(f'<option value="{esc(n)}">{esc(" / ".join(site.trail(n)))}</option>' for n in targets)+'</select></label>'
            body += details("file", "File actions")+form("rename","Rename",name_field)
            if targets:
                body += form("move","Move",destination)+form("copy","Copy",name_field+destination)
            body += form("delete","Delete document")+'</details>'
        site_controls = ""
        if site.reasons(who, item, "manage permissions", share):
            scope = site.scope(item)
            body += details("access", "Manage access")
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
            body += details("share", "Share")
            body += form("grant", "Grant access", f'<select name="principal">{options((*NAMED[1:], *site.groups))}</select><select name="role">{options(ROLES)}</select>')
            body += form("link", "Create link", '<label>Audience <select name="audience">'+options(AUDIENCES, site.settings["default_link"])+'</select></label><label> Permission <select name="role">'+options([role for role in ROLES if role != "Full Control"])+'</select></label><label> Recipient for specific people <select name="recipient">'+options(NAMED[1:])+'</select></label><label>Link type <select name="kind"><option>Additional</option><option>Primary</option></select></label>')
            for key, settings in site.links.items():
                if (site.owner(who) or settings["creator"] == who) and settings["item"] == item:
                    href = site.url(item, share=key)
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
            body += details("share", "Share") + "<p>Sharing is restricted for this item.</p></details>"
        settings_url = esc(site.url(item, page="settings"))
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

        site_options = "".join(f'<option value="{esc(self.server.sites[k].site_id)}" {"selected" if k == case else ""}>{esc(v.title)}</option>' for k,v in self.server.cases.items())
        self.reply(200, f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(item)} · {esc(site.title)}</title>
<style>{STYLE}</style><header><strong>Sites</strong>{search}{self.account_form(self.path, "Switch")}</header>
<div class="mast"><b class="tile" aria-hidden="true">{esc("".join(word[0].upper() for word in site.title.split()[:2]))}</b><h1>{esc(site.title)}</h1><form action="/" style="margin-left:auto"><label>Site <select name="site">{site_options}</select></label><button>Open</button></form>{site_controls}</div>
<main><nav aria-label="Site navigation"><h2>Site navigation</h2><ul>{nav}</ul></nav>
<section class="library"><div class="crumbs" role="navigation" aria-label="Breadcrumb">{crumbs}</div><h2>{esc(folder) if folder in navigable else "Library"}</h2>
<div class="commands" aria-label="Library commands" role="toolbar">{commands}</div>
{preview}{library}</section><aside>{body}</aside></main>{SELECTION}</html>""")

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 65536:
                return self.send_error(413)
            args = {k: v[0] for k, v in parse_qs(self.rfile.read(size).decode()).items()}
        except ValueError:
            return self.send_error(400)
        with self.server.state_lock:
            self.submit(args)

    def submit(self, args):
        path = urlsplit(self.path).path
        self.load_session()
        if path not in ("/", "/session"):
            return self.send_error(404)
        try:
            if not self.session or args.get("token") != self.session.csrf:
                return self.send_error(403)
            if path == "/session":
                return self.account_post(args)
            who = self.session.user
            if not who or args.get("user", who) != who:
                return self.send_error(403)
            item, op = args["item"], args["op"]
            case = self.server.site_ids[args["site"]]
            site = self.server.sites[case]
            share = args.get("share", "")
            if who not in (*NAMED, "Guest") or item not in site.parents:
                return self.send_error(400)
            if share and share not in site.links:
                return self.send_error(410, "Sharing link revoked")
            if op == "configure":
                settings = {k: args[k] for k in SETTINGS}
                memberships = {group: {person for person in NAMED if f"member_{group}_{person}" in args}
                               for group in site.groups}
                site.configure(who, settings, memberships)
            elif op in ("approve","decline"):
                site.change(who, args["target"], op, args["principal"], args.get("role"))
            elif op == "reset" and site.owner(who):
                self.server.sites[case] = Site(scenario=case, cases=self.server.cases)
                site = self.server.sites[case]
                item, share = site.library, ""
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
        location = {"share": share} if share else {}
        if op in ("configure", "approve", "decline", "renew") and site.owner(who):
            location["page"] = "settings"
        if op in ("link", "grant", "unlink"):
            location["panel"] = "share"
        if op in ("protect", "unprotect", "break", "restore", "revoke"):
            location["panel"] = "access"
        self.redirect(site.url(item, **location))


class SimulatorServer(ThreadingHTTPServer):
    def __init__(self, address, fixed_user=None, idle_seconds=1800, *, cases=None):
        self.cases = default_cases() if cases is None else cases
        self.site_ids = {ex.site_id: name for name, ex in self.cases.items()}
        self.sites = {case: Site(scenario=case, cases=self.cases) for case in self.cases}
        self.sessions = {}
        self.state_lock = Lock()
        self.fixed_user = fixed_user
        self.idle_seconds = idle_seconds
        super().__init__(address, Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--validate", action="store_true", help="Check scenario files and exit")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--as-user", choices=(*NAMED, "Guest"), help="Limit all sign-ins to one simulated account")
    parser.add_argument("--idle-seconds", type=int, default=1800)
    args = parser.parse_args()
    if args.idle_seconds < 1:
        parser.error("--idle-seconds must be positive")
    try:
        catalog = load_scenarios(args.scenarios)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.validate:
        print(f"Validated {len(catalog)} scenario(s)")
        raise SystemExit(0)
    with SimulatorServer(("127.0.0.1", args.port), args.as_user, args.idle_seconds, cases=catalog) as server:
        address = f"http://127.0.0.1:{server.server_port}/"
        print(address, flush=True)
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
