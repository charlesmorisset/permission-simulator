"""Run a JSON task against an isolated simulator using a fixed browser identity."""
import argparse
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import json
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler

from simulator import NAMED, SimulatorServer, load_scenarios, read_json


# Each action accepts exactly these input fields. Identity and tokens come from the session.
ACTIONS = {
    "open": {"name"}, "search": {"query"}, "list": set(), "read": set(),
    "edit": {"content"}, "review": {"content"}, "folder": {"principal"},
    "upload": {"principal", "content"}, "rename": {"principal"},
    "grant": {"principal", "role"}, "revoke": {"principal"},
    "break": set(), "restore": set(), "protect": set(), "unprotect": set(),
    "request": set(), "approve": {"principal", "target", "role"},
    "decline": {"principal", "target"},
}


def load_task(path):
    task = read_json(path)
    if set(task) != {"version", "catalog", "scenario", "user", "steps"}:
        raise ValueError("Expected version, catalog, scenario, user and steps")
    if task["user"] not in (*NAMED, "Guest"):
        raise ValueError("Unknown user")
    if not all(isinstance(task[k], str) and task[k] for k in ("catalog", "scenario")):
        raise ValueError("Expected catalog path and scenario name")
    if not isinstance(task["steps"], list) or not task["steps"]:
        raise ValueError("Provide at least one step")
    for index, step in enumerate(task["steps"], 1):
        if (not isinstance(step, dict) or not all(isinstance(v, str) for v in step.values())
                or step.get("action") not in ACTIONS or set(step) - {"action"} != ACTIONS[step["action"]]):
            raise ValueError(f"Invalid action or fields at step {index}")
    cases = load_scenarios(Path(path).parent / task["catalog"])
    if task["scenario"] not in cases:
        raise ValueError("Unknown scenario")
    return task, {task["scenario"]: cases[task["scenario"]]}


class Page(HTMLParser):
    """Collect navigation, document content and hidden form fields from the current page."""
    def __init__(self, source):
        super().__init__()
        self.links = {}
        self.rows = []
        self.forms = []
        self.preview = None
        self.search = None
        self.href = None
        self.form = None
        self.in_preview = False
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.href, self.label = attrs["href"], ""
        elif tag == "pre":
            self.preview, self.in_preview = "", True
        elif tag == "form":
            self.form = {}
            if attrs.get("class") == "search":
                self.search = attrs["action"]
        elif tag == "input":
            if attrs.get("class") == "select-row":
                self.rows.append(attrs["aria-label"].removeprefix("Select "))
            if self.form is not None and attrs.get("type") == "hidden":
                self.form[attrs["name"]] = attrs["value"]

    def handle_data(self, data):
        if self.href:
            self.label += data
        if self.in_preview:
            self.preview += data

    def handle_endtag(self, tag):
        if tag == "a":
            self.links.setdefault(self.label, set()).add(self.href)
            self.href = None
        elif tag == "pre":
            self.in_preview = False
        elif tag == "form":
            self.forms.append(self.form)
            self.form = None


class Agent:
    def __init__(self, port):
        self.origin = f"http://127.0.0.1:{port}"
        self.client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        self.visit("/")
        login = next(form for form in self.page.forms if "next" in form)
        self.visit("/session", dict(login, op="login"))

    def visit(self, path, fields=None):
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("Expected a local simulator path")
        body = urlencode(fields).encode() if fields is not None else None
        with self.client.open(self.origin + path, body, timeout=5) as response:
            self.page = Page(response.read().decode())

    def perform(self, action, **fields):
        if action == "open":
            links = self.page.links.get(fields["name"], set())
            if len(links) != 1:
                raise ValueError("Link absent or ambiguous on current page")
            self.visit(next(iter(links)))
        elif action == "search":
            if not self.page.search:
                raise ValueError("No library search on this page")
            self.visit(self.page.search + "?" + urlencode({"q": fields["query"]}))
        elif action == "list":
            return self.page.rows
        elif action == "read":
            if self.page.preview is None:
                raise ValueError("No readable document open")
            return self.page.preview
        else:
            forms = [form for form in self.page.forms if form.get("op") == action
                     and all(form.get(k, v) == v for k, v in fields.items())]
            if len(forms) != 1:
                raise ValueError("Action unavailable or ambiguous for this account and item")
            self.visit("/", {**forms[0], **fields})


def run(path):
    task, cases = load_task(path)
    results = []
    with SimulatorServer(("127.0.0.1", 0), fixed_user=task["user"], cases=cases) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            agent = Agent(server.server_port)
            for index, step in enumerate(task["steps"], 1):
                try:
                    value = agent.perform(**step)
                except (OSError, ValueError) as exc:
                    raise ValueError(f"Step {index} ({step['action']}): {exc}") from exc
                results.append({"step": index, "action": step["action"], "result": value})
        finally:
            server.shutdown()
            thread.join()
    return {"scenario": task["scenario"], "user": task["user"], "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.task), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
