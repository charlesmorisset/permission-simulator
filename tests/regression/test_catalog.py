import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from simulator import Site, load_scenarios


class CatalogTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "sites.json"
        self.example = {
            "title": "Training", "library": "Manuals", "policy": "Alice reads the handbook.",
            "paths": {"Staff/Guide.txt": "Handbook", "/Archive/Old.txt": "Previous edition"},
            "expected": {"Training": {}, "Manuals": {"Researchers": "Read"}, "Archive": {}},
            "overrides": {"Manuals": {"Alice": "Edit"}},
        }
        self.data = {"version": 1, "defaults": {"memberships": {"Researchers": ["Alice"]}},
                     "scenarios": {"Training case": self.example}}

    def load(self):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        return load_scenarios(self.path)

    def test_independent_instances(self):
        cases = self.load()
        site = Site(cases=cases)
        self.assertEqual(site.scenario, "Training case")
        self.assertEqual(site.trail("Old.txt"), ["Archive", "Old.txt"])
        self.assertTrue(site.reasons("Alice", "Guide.txt", "edit"))
        self.assertFalse(site.reasons("Bob", "Guide.txt"))
        site.change("Owner", "Manuals", "revoke", "Alice")
        site.change("Owner", "Manuals", "grant", "Researchers", "Read")
        self.assertTrue(all(site.score().values()))
        self.assertFalse(all(Site(cases=cases).score().values()))

    def test_invalid_catalog(self):
        for field, value in [
            ("paths", {"X": "", "X/File": ""}),
            ("paths", {"A/File": "", "B/File": ""}),
            ("expected", {"Training": {"Alice": "Unknown"}}),
            ("overrides", {"Absent": {}}),
            ("settings", {"sharing": "Unknown"}),
            ("memberships", {"Researchers": ["Nobody"]}),
            ("protected", ["Missing"]),
            ("pending", [{"user": "Bob", "item": "Missing"}]),
            ("links", [{"item": "Missing", "audience": "Anyone", "role": "Read"}]),
        ]:
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "Training case"):
                self.data["scenarios"]["Training case"] = {**self.example, field: value}
                self.load()

    def test_duplicate_keys_and_site_urls(self):
        self.path.write_text('{"version":1,"version":1}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            load_scenarios(self.path)
        self.data["scenarios"]["Second"] = dict(self.example, title="training")
        with self.assertRaisesRegex(ValueError, "duplicate site URL"):
            self.load()
