import unittest
from simulator import Site


class PermissionTests(unittest.TestCase):
    def test_repair(self):
        site = Site()
        self.assertFalse(all(site.score().values()))
        site.change("Owner", "Protocol.txt", "revoke", "Alice")
        self.assertTrue(all(site.score().values()))
        self.assertEqual(len(site.reasons("Alice", "Protocol.txt")), 1)

    def test_exception(self):
        site = Site(exception=True)
        self.assertTrue(all(site.score().values()))
        site.change("Owner", "Loan agreement.txt", "revoke", "Alice")
        self.assertFalse(all(site.score().values()))

    def test_copy_and_restore(self):
        site = Site()
        site.change("Owner", "Notes.txt", "break")
        site.change("Owner", "Projects", "revoke", "Researchers")
        self.assertTrue(site.reasons("Bob", "Notes.txt"))
        site.change("Owner", "Notes.txt", "restore")
        self.assertFalse(site.reasons("Bob", "Notes.txt"))

    def test_edit(self):
        site = Site()
        with self.assertRaises(PermissionError):
            site.change("Alice", "Protocol.txt", "edit", content="Updated")
        site.change("Owner", "Protocol.txt", "grant", "Alice", "Edit")
        site.change("Alice", "Protocol.txt", "edit", content="Updated")
        self.assertEqual(site.documents["Protocol.txt"], "Updated")
        site.change("Alice", "Protocol.txt", "grant", "Eve", "Edit")
        with self.assertRaises(PermissionError):
            site.change("Alice", "Protocol.txt", "revoke", "Eve")


class ScenarioTests(unittest.TestCase):
    def test_repairs_and_repeatable_setup(self):
        repairs = {
            "Missing reviewer access": ("Manuscript.txt", "grant", "Researchers", "Read"),
            "Excess editing rights": ("Consultations", "grant", "Researchers", "Read"),
            "Stale folder permissions": ("Buoys", "restore"),
        }
        for scenario, repair in repairs.items():
            with self.subTest(scenario=scenario):
                site = Site(scenario=scenario)
                before = site.score()
                self.assertFalse(all(before.values()))
                site.change("Owner", *repair)
                self.assertTrue(all(site.score().values()))
                self.assertEqual(Site(scenario=scenario).score(), before)

    def test_removing_eve_alone_does_not_restore_inheritance(self):
        site = Site(scenario="Stale folder permissions")
        site.change("Owner", "Buoys", "revoke", "Eve")
        self.assertTrue(site.score()["Expected document access preserved"])
        self.assertFalse(all(site.score().values()))


class ScenarioNavigationTests(unittest.TestCase):
    def test_switch_from_owner_study_page(self):
        from http.client import HTTPConnection
        from http.server import HTTPServer
        from threading import Thread
        from urllib.parse import urlencode
        from simulator import Handler, CASES

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.sites = {case: Site(scenario=case) for case in CASES}
            server.token = "test"
            thread = Thread(target=server.serve_forever)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(server.shutdown)
            client = HTTPConnection(*server.server_address, timeout=3)
            self.addCleanup(client.close)
            page = "/?site=Approved+exception&user=Owner&item=Loans"
            data = urlencode(dict(user="Owner", item="Loans", token="test",
                                  op="reset", site="Approved exception"))
            client.request("POST", page, data)
            response = client.getresponse()
            response.read()
            self.assertEqual(response.status, 303)
            page = response.getheader("Location")
            self.assertIn("site=Approved+exception", page)
            client.request("GET", page)
            response = client.getresponse()
            self.assertEqual(response.status, 200)
            page_html = response.read()
            self.assertIn(b"<h1>Museum collections</h1>", page_html)
            self.assertIn(b"<summary>Manage access</summary>", page_html)
            self.assertIn(b"View as", page_html)
            for marker in (b"Why can I read this?", b"Expected document access preserved",
                           b"Change history", server.sites["Approved exception"].policy.encode()):
                self.assertNotIn(marker, page_html)
            client.request("GET", "/?user=Alice&item=Protocol.txt")
            member = client.getresponse().read()
            self.assertIn(b"Protocol.txt", member)
            self.assertNotIn(b"Why can I read this?", member)
            self.assertNotIn(b"<summary>Manage access</summary>", member)


class SharingTests(unittest.TestCase):
    def test_folder_link_scope_and_revocation(self):
        site = Site()
        key = site.share_link("Owner", "Study", "Anyone", "Edit")
        self.assertTrue(site.reasons("Guest", "Notes.txt", "edit", key))
        self.assertFalse(site.reasons("Guest", "Protocol.txt", token=key))
        self.assertFalse(site.reasons("Guest", "Projects", token=key))
        site.change("Guest", "Notes.txt", "edit", content="Updated", token=key)
        site.change("Owner", "Study", "unlink", key)
        self.assertFalse(site.reasons("Guest", "Notes.txt", token=key))

    def test_audiences(self):
        site = Site()
        for audience, allowed in [("Anyone", True), ("Organisation", True),
                                  ("Specific people", True), ("Existing access", False)]:
            token = site.share_link("Owner", "Notes.txt", audience, "Read", "Eve")
            self.assertEqual(bool(site.reasons("Eve", "Notes.txt", token=token)), allowed)
            self.assertEqual(bool(site.reasons("Guest", "Notes.txt", token=token)), audience == "Anyone")
            self.assertFalse(site.reasons("Eve", "Notes.txt", "edit", token))

    def test_direct_share_preserves_other_grants(self):
        site = Site()
        site.change("Owner", "Study", "grant", "Eve", "Read")
        self.assertEqual(site.scope("Notes.txt"), "Study")
        self.assertTrue(site.reasons("Eve", "Notes.txt"))
        self.assertTrue(site.reasons("Bob", "Notes.txt"))
        self.assertFalse(site.reasons("Eve", "Protocol.txt"))


class ConfiguredSites(unittest.TestCase):
    def test_editor_delegation_pair(self):
        from simulator import MODES
        for mode in MODES:
            site = Site(scenario="Missing reviewer access")
            site.configure("Owner", {"sharing": mode}, {})
            site.change("Owner", "Manuscript.txt", "grant", "Alice", "Edit")
            self.assertFalse(site.can_share("Alice", site.title))
            if mode == MODES[2]:
                with self.assertRaises(PermissionError):
                    site.change("Alice", "Manuscript.txt", "grant", "Eve", "Read")
            else:
                site.change("Alice", "Manuscript.txt", "grant", "Eve", "Read")
                self.assertTrue(site.reasons("Eve", "Manuscript.txt"))
                self.assertFalse(site.reasons("Eve", "Review guide.txt"))
                self.assertFalse(site.reasons("Eve", "Manuscript.txt", "edit"))

    def test_external_entitlement_suspension(self):
        site = Site()
        site.change("Owner", "Protocol.txt", "grant", "Partner", "Read")
        site.configure("Owner", {"tenant": "Internal only"}, {})
        self.assertFalse(site.reasons("Partner", "Protocol.txt"))
        site.configure("Owner", {"tenant": "Anyone"}, {})
        self.assertTrue(site.reasons("Partner", "Protocol.txt"))
        with self.assertRaises(PermissionError):
            site.configure("Alice", {}, {"Owners": {"Alice"}})

    def test_primary_and_expiry(self):
        from unittest.mock import patch
        site = Site()
        site.configure("Owner", {"expiry": "1"}, {})
        with patch("simulator.time.time", return_value=10):
            key = site.share_link("Owner","Protocol.txt","Anyone","Read",primary=True)
        with patch("simulator.time.time", return_value=90000):
            self.assertFalse(site.reasons("Guest","Protocol.txt",token=key))
        key2 = site.share_link("Owner","Protocol.txt","Specific people","Block download","Eve",primary=True)
        self.assertEqual(key, key2)
        self.assertTrue(site.reasons("Eve","Protocol.txt",token=key))
        self.assertFalse(site.reasons("Eve","Protocol.txt","download",key))
        self.assertFalse(site.reasons("Guest","Protocol.txt",token=key))

    def test_revoking_folder_link_preserves_separate_file_grant(self):
        site = Site()
        site.change("Owner", "Protocol.txt", "grant", "Eve", "Read")
        site.configure("Owner", {"folders": "Update accessible descendants"}, {})
        token = site.share_link("Owner", "Study", "Specific people", "Edit", "Eve")
        self.assertTrue(site.reasons("Eve", "Protocol.txt", "edit", token))
        site.change("Owner", "Study", "unlink", token)
        self.assertFalse(site.reasons("Eve", "Protocol.txt", "edit", token))
        self.assertTrue(site.reasons("Eve", "Protocol.txt"))
        site.change("Owner", "Protocol.txt", "revoke", "Eve")
        self.assertFalse(site.reasons("Eve", "Protocol.txt", token=token))

    def test_folder_sharing_respects_child_delegation(self):
        for method in ("link", "grant"):
            with self.subTest(method=method):
                site = Site()
                site.change("Owner", "Study", "grant", "Alice", "Edit")
                site.configure("Owner", {"folders": "Update accessible descendants"}, {})
                self.assertTrue(site.reasons("Alice", "Protocol.txt"))
                with self.assertRaises(PermissionError):
                    site.change("Alice", "Protocol.txt", "grant", "Eve", "Edit")

                def share():
                    if method == "link":
                        return site.share_link("Alice", "Study", "Specific people", "Edit", "Eve")
                    site.change("Alice", "Study", "grant", "Eve", "Edit")
                    return ""

                token = share()
                site.change("Eve", "Notes.txt", "edit", content="Allowed", token=token)
                with self.assertRaises(PermissionError):
                    site.change("Eve", "Protocol.txt", "edit", content="Denied", token=token)
                site.change("Owner", "Protocol.txt", "grant", "Alice", "Edit")
                self.assertFalse(site.reasons("Eve", "Protocol.txt", "edit", token))
                site.change("Eve", "Protocol.txt", "edit", content="Allowed", token=share())

    def test_folder_protection_and_requests(self):
        site = Site()
        site.configure("Owner", {"folders":"Update accessible descendants"}, {})
        site.change("Owner","Protocol.txt","protect")
        site.change("Owner","Study","grant","Eve","Read")
        self.assertFalse(site.reasons("Eve","Protocol.txt"))
        site.change("Eve","Protocol.txt","request")
        site.change("Owner","Protocol.txt","approve","Eve","Review")
        self.assertTrue(site.reasons("Eve","Protocol.txt","review"))
        self.assertFalse(site.reasons("Eve","Protocol.txt","edit"))

    def test_settings_http_for_every_site(self):
        from http.server import HTTPServer
        from threading import Thread
        from urllib.error import HTTPError
        from urllib.parse import urlencode
        from urllib.request import urlopen
        from simulator import Handler, CASES, MODES

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            server.sites = {case: Site(scenario=case) for case in CASES}
            server.token = "test"
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                root = f"http://127.0.0.1:{server.server_port}/"
                for case, site in server.sites.items():
                    query = urlencode(dict(site=case, page="settings", user="Owner"))
                    with urlopen(root+"?"+query) as response:
                        self.assertIn(b"Save site permissions", response.read())
                with self.assertRaises(HTTPError) as denied:
                    urlopen(root+"?page=settings&user=Bob")
                self.assertEqual(denied.exception.code, 403)
                site = server.sites["Excess editing rights"]
                payload = dict(site.settings, sharing=MODES[2], token="test", user="Owner",
                               op="configure", site=site.scenario, item=site.library)
                payload["member_Researchers_Alice"] = "on"
                with urlopen(root, data=urlencode(payload).encode()) as response:
                    self.assertIn(b"Save site permissions", response.read())
                self.assertFalse(site.can_share("Alice","Housing brief.txt"))
                self.assertTrue(site.reasons("Alice","Housing brief.txt","edit"))
                self.assertNotEqual(server.sites["Redundant grant"].settings["sharing"], MODES[2])
            finally:
                server.shutdown()
                thread.join()
