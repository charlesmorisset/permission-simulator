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
        site.change("Owner", "Protocol.txt", "revoke", "Alice")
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
            "Missing reviewer access": ("Protocol.txt", "grant", "Researchers", "Read"),
            "Excess editing rights": ("Projects", "grant", "Researchers", "Read"),
            "Stale folder permissions": ("Study", "restore"),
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
        site.change("Owner", "Study", "revoke", "Eve")
        self.assertTrue(site.score()["Expected document access preserved"])
        self.assertFalse(all(site.score().values()))
