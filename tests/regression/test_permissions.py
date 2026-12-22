import unittest
from urllib.parse import parse_qs, urlsplit

from simulator import CASES, Site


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

    def test_extended_scenarios(self):
        repairs = {
            "Procurement": [("Panel", "approve", "Bob", "Review"), ("Commercial", "revoke", "Eve")],
            "Clinical trials": [("Monitoring", "approve", "Partner", "Review")],
            "Integration": [("Systems", "restore"), ("People", "revoke", "Members"),
                            ("People", "grant", "Bob", "Read")],
            "Infrastructure": [("Revision C", "restore"), ("Handover", "grant", "Partner", "Read")],
            "Finance": [("Payroll", "revoke", "Researchers"), ("Payroll", "grant", "Alice", "Edit"),
                        ("Adjustments", "grant", "Bob", "Review")],
            "Partnerships": [("Terms.txt", "grant", "Partner", "Review")],
            "Broadcast": [("Scripts", "restore")],
            "Logistics": [("Customs", "revoke", "Members"), ("Customs", "grant", "Bob", "Edit")],
            "Scholarships": [("Identity", "revoke", "Eve"), ("Essay.txt", "grant", "Eve", "Review")],
            "Records": [("Box 17", "restore")],
            "Outreach": [("Release.txt", "grant", "Eve", "Block download")],
            "Audit": [("Testing", "grant", "Partner", "Read")],
            "Intake": [("Drop box", "grant", "Supplier", "Upload")],
            "Response": [("Dispatch", "grant", "Researchers", "Contribute"),
                         ("Medical", "revoke", "Researchers"), ("Medical", "grant", "Bob", "Edit"),
                         ("Update.txt", "restore")],
            "Conservation": [("Nesting", "revoke", "Visitors"), ("Nesting", "grant", "Alice", "Read"),
                             ("Counts.txt", "restore"), ("Exchange", "grant", "Partner", "Contribute"),
                             ("Exchange", "grant", "Bob", "Edit")],
        }
        self.assertEqual(len(repairs), 15)
        self.assertEqual(len(CASES), 20)
        for case, actions in repairs.items():
            with self.subTest(case=case):
                site = Site(scenario=case)
                for item in site.parents:
                    url = urlsplit(site.url(item))
                    self.assertEqual(site.resolve(url.path, parse_qs(url.query)), item)
                for action in actions:
                    self.assertFalse(all(site.score().values()))
                    site.change("Owner", *action)
                for token, link in list(site.links.items()):
                    self.assertFalse(site.score()["No additional sharing grants"])
                    site.change("Owner", link["item"], "unlink", token)
                self.assertTrue(all(site.score().values()), site.score())
                self.assertFalse(all(Site(scenario=case).score().values()))

    def test_drop_box_hides_other_submissions(self):
        site = Site(scenario="Intake")
        site.change("Owner", "Drop box", "grant", "Supplier", "Upload")
        site.change("Supplier", "Drop box", "upload", "Entry.txt", content="Project outline")
        self.assertFalse(site.reasons("Supplier", "Proposal.txt"))
        self.assertTrue(site.reasons("Alice", "Entry.txt"))
        with self.assertRaises(PermissionError):
            site.change("Supplier", "Drop box", "folder", "Private")

    def test_removing_eve_alone_does_not_restore_inheritance(self):
        site = Site(scenario="Stale folder permissions")
        site.change("Owner", "Buoys", "revoke", "Eve")
        self.assertTrue(site.score()["Expected document access preserved"])
        self.assertFalse(all(site.score().values()))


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
