import unittest
import re
from http.cookiejar import CookieJar
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPCookieProcessor
from simulator import SimulatorServer, MODES


class Browser:
    def __init__(self, server):
        self.root = f"http://127.0.0.1:{server.server_port}"
        self.cookies = CookieJar()
        self.client = build_opener(HTTPCookieProcessor(self.cookies))

    def visit(self, path="/", **fields):
        data = urlencode(fields).encode() if fields else None
        with self.client.open(self.root + path, data, timeout=4) as response:
            self.url = response.url
            self.page = response.read().decode()
        return self.page

    def post(self, path="/", **fields):
        token = re.search('name="token" value="([^"]+)"', self.page)[1]
        return self.visit(path, token=token, **fields)

    def login(self, user, target="/"):
        self.visit(target)
        return self.post("/session", op="login", user=user, next=target)


class ScenarioNavigationTests(unittest.TestCase):
    def setUp(self):
        self.server = SimulatorServer(("127.0.0.1", 0))
        thread = Thread(target=self.server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.browser = Browser(self.server)

    def denied(self, fn, *args, **fields):
        with self.assertRaises(HTTPError) as error:
            fn(*args, **fields)
        self.assertEqual(error.exception.code, 403)

    def test_switch_from_owner_study_page(self):
        b = self.browser
        site = self.server.sites["Approved exception"]
        b.login("Owner", site.url("Loans"))
        page = b.post(op="reset", site=site.site_id, item="Loans")
        self.assertIn("/sites/museum-collections/Catalogue/Forms/AllItems.aspx", b.url)
        for marker in ("<h1>Museum collections</h1>", "<summary>Manage access</summary>", "View as"):
            self.assertIn(marker, page)
        for marker in ("Why can I read this?", "Expected document access preserved", "Change history", site.policy):
            self.assertNotIn(marker, page)
        member = b.post("/session", op="login", user="Alice", next="/?item=Protocol.txt")
        self.assertIn("Protocol.txt", member)
        self.assertNotIn("Why can I read this?", member)
        self.assertNotIn("<summary>Manage access</summary>", member)

    def test_settings_http_for_every_site(self):
        b = self.browser
        b.login("Owner")
        for site in self.server.sites.values():
            self.assertIn("Save site permissions", b.visit(site.url(site.library, page="settings")))
        bob = Browser(self.server)
        bob.login("Bob")
        self.denied(bob.visit, "/?page=settings")
        site = self.server.sites["Excess editing rights"]
        payload = dict(site.settings, sharing=MODES[2], op="configure", site=site.site_id, item=site.library)
        payload["member_Researchers_Alice"] = "on"
        self.assertIn("Save site permissions", b.post(**payload))
        self.assertFalse(site.can_share("Alice", "Housing brief.txt"))
        self.assertTrue(site.reasons("Alice", "Housing brief.txt", "edit"))
        self.assertNotEqual(self.server.sites["Redundant grant"].settings["sharing"], MODES[2])

    def test_cookie_isolation_rotation_and_expiry(self):
        b = self.browser
        self.assertIn("Sign in", b.visit())
        initial = next(iter(b.cookies)).value
        b.login("Alice")
        cookie = next(iter(b.cookies))
        self.assertNotEqual(initial, cookie.value)
        self.assertTrue(cookie.has_nonstandard_attr("HttpOnly"))
        self.assertNotIn(initial, self.server.sessions)
        other = Browser(self.server)
        other.login("Owner")
        self.denied(b.visit, "/?user=Owner")
        fields = dict(site="city-planning", item="Housing brief.txt", op="edit", content="Revised")
        self.denied(b.post, user="Owner", **fields)
        self.denied(b.visit, token=self.server.sessions[next(iter(other.cookies)).value].csrf, **fields)
        self.assertIn("Revised", b.post(**fields))
        self.assertIn("Revised", other.visit("/?site=city-planning&item=Housing+brief.txt"))
        self.server.sessions[cookie.value].touched -= 1801
        self.denied(b.post, **fields)
        self.assertIn("Sign in", b.visit())
        self.assertIn("Site permissions", other.visit())
        self.assertIn("Sign in", other.post("/session", op="logout"))
        self.denied(other.post, **fields)

    def test_fixed_account_deep_link_and_search(self):
        self.server.fixed_user = "Bob"
        site = self.server.sites["Clinical trials"]
        b = self.browser
        target = site.url("Findings.txt")
        b.visit(target)
        self.denied(b.post, "/session", op="login", user="Owner")
        page = b.post("/session", op="login", next=target)
        self.assertIn("Confirm collection time", page)
        self.assertIn("Week 12", page)
        self.assertNotIn("View as", page)
        self.assertNotIn("Identifiers.txt", b.visit(site.url(site.library, q="txt")))
        self.assertIn("Findings.txt", b.page)
        self.assertNotIn("T08-042", b.visit(site.url("Identifiers.txt")))
        self.denied(b.visit, site.url("Identifiers.txt", download=1))
        self.denied(b.post, op="reset", site=site.site_id, item=site.library)
        with self.assertRaises(HTTPError) as error:
            b.visit(target.replace("Week+12", "Week+11"))
        self.assertEqual(error.exception.code, 404)

    def test_shared_request_and_folder_workflow(self):
        site = self.server.sites["Procurement"]
        owner, bob = self.browser, Browser(self.server)
        owner.login("Owner")
        target = site.url("Matrix.txt")
        self.assertIn("Request access", bob.login("Bob", target))
        fields = dict(site=site.site_id, item="Matrix.txt")
        bob.post(op="request", **fields)
        self.assertIn("Bob · Matrix.txt", owner.visit(site.url(site.library, page="settings")))
        owner.post(op="approve", target="Matrix.txt", principal="Bob", role="Review", **fields)
        self.assertIn("Weight safety", bob.visit(target))
        self.assertIn("Check totals", bob.post(op="review", content="Check totals", **fields))
        self.denied(bob.post, op="edit", content="Changed", **fields)
        owner.post(site=site.site_id, item="Panel", op="folder", principal="A & B")
        self.assertIn("Notes #1.txt", owner.post(site=site.site_id, item="A & B", op="upload",
                                                 principal="Notes #1.txt", content="Notes"))
        self.assertIn("Close preview", owner.visit(site.url("Notes #1.txt")))
        self.assertIn("Notes #1.txt", owner.visit(site.url(site.library, q="notes")))

    def test_switch_and_reset_preserve_other_site_state(self):
        b = self.browser
        b.login("Owner")
        site = self.server.sites["Procurement"]
        fields = dict(site=site.site_id, item="Panel")
        b.post(op="link", audience="Organisation", role="Read", **fields)
        key = next(iter(site.links))
        b.post(op="configure", **fields, **dict(site.settings, requests="Disabled"),
               member_Researchers_Alice="on", member_Researchers_Bob="on")
        other = self.server.sites["Response"]
        b.visit(other.url("Triage.txt"))
        b.post(op="reset", site=other.site_id, item="Triage.txt")
        self.assertIn("Open Organisation · Read link", b.visit(site.url("Panel")))
        self.assertEqual(site.settings["requests"], "Disabled")
        b.post(op="reset", **fields)
        restored = self.server.sites["Procurement"]
        self.assertFalse(restored.links)
        self.assertEqual(restored.settings["requests"], "Enabled")
        self.assertEqual(restored.requests[("Bob", "Panel")], "Pending")
        with self.assertRaises(HTTPError) as error:
            b.visit(restored.url("Panel", share=key))
        self.assertEqual(error.exception.code, 410)

    def test_shared_link_identity_and_revocation(self):
        site = self.server.sites["Outreach"]
        owner, eve = self.browser, Browser(self.server)
        owner.login("Owner")
        fields = dict(site=site.site_id, item="Briefing.txt")
        owner.post(op="link", audience="Specific people", recipient="Eve", role="Read", **fields)
        key = next(k for k, link in site.links.items() if link["item"] == "Briefing.txt")
        target = site.url("Briefing.txt", share=key)
        self.assertIn("Prepare captions", eve.login("Eve", target))
        self.assertNotIn("Prepare captions", Browser(self.server).login("Bob", target))
        owner.post(op="unlink", principal=key, **fields)
        with self.assertRaises(HTTPError) as error:
            eve.visit(target)
        self.assertEqual(error.exception.code, 410)
