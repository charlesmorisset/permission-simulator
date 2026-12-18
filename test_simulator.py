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
        with self.assertRaises(PermissionError):
            site.change("Alice", "Protocol.txt", "grant", "Eve", "Edit")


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
