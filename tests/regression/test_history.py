import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from simulator import DEFAULT_CATALOG, Site, load_scenarios


TEMPLATE = DEFAULT_CATALOG.parent / "templates" / "scenario.json"


class ScenarioFiles(unittest.TestCase):
    def test_each_site_loads_independently(self):
        cases = load_scenarios()
        paths = sorted(DEFAULT_CATALOG.glob("*.json"))
        self.assertEqual(len(paths), 20)
        for name, path in zip(cases, paths, strict=True):
            with self.subTest(path=path):
                self.assertEqual(load_scenarios(path), {name: cases[name]})
                actions = {event["action"] for event in cases[name].history}
                self.assertTrue({"create_user", "create_file", "delete_file", "set_permissions"} <= actions)

    def test_history_is_independent_of_live_actions(self):
        cases = load_scenarios(TEMPLATE)
        site = Site(cases=cases)
        self.assertFalse(site.events)
        self.assertNotIn("Minutes - draft.txt", site.documents)
        self.assertTrue(site.reasons("Alice", "Minutes.txt", "edit"))
        site.change("Owner", "Records", "grant", "Alice", "Read")
        self.assertFalse(site.reasons("Alice", "Minutes.txt", "edit"))
        self.assertEqual(len(site.events), 1)
        self.assertEqual(site.history[-1]["grants"], {"Alice": "Edit"})
        site.history[-1]["grants"].clear()
        fresh = Site(cases=cases)
        self.assertFalse(fresh.events)
        self.assertEqual(fresh.history[-1]["grants"], {"Alice": "Edit"})

    def test_invalid_history_is_rejected(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            for index, change in [
                (0, {"action": "unknown"}), (0, {"user": "Owner"}),
                (1, {"actor": "Unknown"}), (1, {"at": "2000-01-01T00:00:00Z"}),
                (3, {"path": "Missing.txt"}), (3, {"path": "Meetings/Minutes.txt"}),
                (-1, {"grants": {"Alice": "Read"}}), (-1, {"item": "Absent"}),
            ]:
                with self.subTest(change=change):
                    data = json.loads(TEMPLATE.read_text())
                    data["history"][index].update(change)
                    path.write_text(json.dumps(data))
                    with self.assertRaisesRegex(ValueError, "bad.json.*history"):
                        load_scenarios(path)

    def test_duplicate_name_across_files(self):
        with TemporaryDirectory() as tmp:
            for n in range(2):
                (Path(tmp) / f"{n}.json").write_bytes(TEMPLATE.read_bytes())
            with self.assertRaisesRegex(ValueError, "duplicate scenario name"):
                load_scenarios(tmp)
