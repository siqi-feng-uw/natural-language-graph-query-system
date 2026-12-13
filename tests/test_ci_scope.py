import unittest
from scripts.ci_scope import runtime_change


class Scope(unittest.TestCase):
    def test_offline_only(self):
        self.assertFalse(runtime_change(["README.md", "docs/intro.md", "tests/test_ci_scope.py",
                                         "ops/cloud/main.tf", "data/journey-holdout.json"]))
    def test_never_skip_mixed_changes(self):
        for path in ["prompts/journey-v3.txt", "journey_agent.py", "data/journey-cases.json",
                     "planner.py", "web/navigation.html", "Dockerfile", "unknown", "render.yaml"]:
            with self.subTest(path=path):
                self.assertTrue(runtime_change(["README.md", path]))
