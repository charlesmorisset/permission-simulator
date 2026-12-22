import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from agent import run
from tests.functional.test_http import Browser
from simulator import SimulatorServer, load_scenarios
from threading import Thread


ROOT = Path(__file__).resolve().parents[2]


class AgentTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.catalog = self.folder / "custom.json"
        self.catalog.write_text(json.dumps({"version": 1, "scenarios": {"Custom": {
            "title": "Staff office", "library": "Records", "policy": "Allow Alice to read.",
            "expected": {"Staff office": {}, "Records": {"Alice": "Read"}},
            "paths": {"Minutes.txt": "Notes & <details>"}
        }}}))
        self.job = self.folder / "task.json"

    def task(self, *steps):
        self.job.write_text(json.dumps({
            "version": 1, "catalog": self.catalog.name, "scenario": "Custom", "user": "Alice",
            "steps": [{"action": "open", "name": "Minutes.txt"}, *steps]
        }))
        return self.job

    def test_cli_without_bundled_catalog(self):
        for name in ("simulator.py", "agent.py"):
            (self.folder / name).write_bytes((ROOT / name).read_bytes())
        job = self.task({"action": "read"})
        result = subprocess.run([sys.executable, str(self.folder / "agent.py"), str(job)],
                                cwd=ROOT, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["results"][-1]["result"], "Notes & <details>")

    def test_custom_server_reset(self):
        with SimulatorServer(("127.0.0.1", 0), cases=load_scenarios(self.catalog)) as server:
            thread = Thread(target=server.serve_forever, args=(0.02,))
            thread.start()
            try:
                browser = Browser(server)
                page = browser.login("Owner")
                self.assertIn("Staff office", page)
                self.assertNotIn("Research workspace", page)
                target = dict(site="staff-office", item="Minutes.txt")
                self.assertIn("Rewritten", browser.post(op="edit", content="Rewritten", **target))
                browser.post(op="reset", **target)
                self.assertIn("Notes &amp; &lt;details&gt;", browser.visit("/?item=Minutes.txt"))
            finally:
                server.shutdown()
                thread.join()

    def test_denied_and_invalid_actions(self):
        with self.assertRaisesRegex(ValueError, "Step 2.*unavailable"):
            run(self.task({"action": "edit", "content": "Denied"}))
        for step in ({"action": "read", "user": "Owner"}, {"action": "login"}, {"action": "edit"}):
            with self.subTest(step=step), self.assertRaisesRegex(ValueError, "step 2"):
                run(self.task(step))

    def test_examples(self):
        steps = run(ROOT / "agents/procurement.json")["results"]
        self.assertNotEqual(steps[9]["result"], steps[-1]["result"])
        self.assertIn("Confirm the remaining weights", steps[-1]["result"])
        self.assertEqual(run(ROOT / "agents/approval.json")["results"][-1]["result"], ["Oncology"])
