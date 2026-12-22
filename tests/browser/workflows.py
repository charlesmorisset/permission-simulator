"""Optional Chromium checks. Run with python3 -m unittest tests.browser.workflows -v."""
import shutil
from threading import Thread
import unittest

from playwright.sync_api import sync_playwright

from simulator import SimulatorServer


class BrowserWorkflows(unittest.TestCase):
    def setUp(self):
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.page.set_default_timeout(5000)

    def start(self, user=None):
        server = SimulatorServer(("127.0.0.1", 0), fixed_user=user)
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.root = f"http://127.0.0.1:{server.server_port}"
        page = self.page
        if user:
            page.goto(self.root + "/sites/regional-procurement/Tenders/Forms/AllItems.aspx")
        else:
            page.goto(self.root)
            page.locator("select[name=user]").select_option(label="Owner")
        page.get_by_role("button", name="Sign in").click()
        if not user:
            page.locator("select[name=site]").select_option(label="Regional procurement")
            self.click("Open")
        for name in ("Capital works", "2026 round", "Bridges", "Lot 4", "Technical", "Panel", "Scoring"):
            page.get_by_role("link", name=name, exact=True).click()

    def click(self, name):
        self.page.get_by_text(name, exact=True).first.click()

    def search_matrix(self):
        self.page.get_by_label("Search this library").fill("Matrix")
        self.click("Search")
        self.click("Matrix.txt")

    def test_owner_switch_and_request(self):
        self.start()
        page = self.page
        page.get_by_label("Select Matrix.txt").check()
        self.assertTrue(page.get_by_role("toolbar").get_by_text("Manage access").is_visible())
        self.click("1 selected ×")
        self.click("＋ New folder")
        page.locator(".commands details[open] input[name=principal]").fill("Working papers")
        self.click("Create")
        self.click("Working papers")
        self.click("↑ Upload")
        page.locator(".commands details[open] input[name=principal]").fill("Review #1.txt")
        page.locator(".commands textarea").fill("Check budget")
        self.click("Upload simulated file")
        self.click("Review #1.txt")
        self.assertEqual(page.locator("pre").inner_text(), "Check budget")
        self.click("Scoring")
        page.get_by_label("More actions for Matrix.txt").click()
        page.locator(".menu[open]").get_by_text("Manage access").click()
        self.assertTrue(page.locator("aside details[open]").count())
        self.click("Close preview")
        self.click("Lot 4")
        self.search_matrix()
        self.assertIn("Weight safety", page.locator("pre").inner_text())
        page.locator("select[name=user]").select_option(label="Bob")
        self.click("Switch")
        self.assertFalse(page.locator("pre").count())
        self.click("Request access")
        self.assertTrue(page.get_by_text("Access requested").is_visible())
        self.click("Sign out")
        self.assertTrue(page.get_by_role("button", name="Sign in").is_visible())

    def test_fixed_account(self):
        self.start("Alice")
        page = self.page
        self.assertFalse(page.locator("select[name=user]").count())
        self.click("Matrix.txt")
        page.get_by_label("Document content").fill("Revised weighting")
        self.click("Save document")
        self.click("Close preview")
        self.click("Panel")
        self.search_matrix()
        self.assertEqual(page.locator("pre").inner_text(), "Revised weighting")
        page.locator("aside summary").filter(has_text="Share").click()
        self.assertTrue(page.get_by_text("Sharing is restricted for this item.").is_visible())
        self.assertEqual(page.goto(self.root + "/?user=Owner").status, 403)
