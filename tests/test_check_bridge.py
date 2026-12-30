"""Tests for the operator helper's URL and response safety boundaries."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "check_bridge", Path(__file__).resolve().parents[1] / "scripts" / "check_bridge.py"
)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class HelperTests(unittest.TestCase):
    def test_https_origin(self):
        self.assertEqual(
            helper.origin("https://ha.example.org/"), "https://ha.example.org"
        )
        self.assertEqual(
            helper.origin("https://ha.example.org:443"), "https://ha.example.org:443"
        )

    def test_reject_unsafe_origins(self):
        for value in (
            "http://ha.example.org",
            "https://user:secret@ha.example.org",
            "https://ha.example.org/api",
            "https://ha.example.org?",
            "https://ha.example.org#",
            "https://ha.example.org:0",
            "https://ha.example.org:65536",
            "https://ha.example.org\\other",
            "https://ha.example.org\n.evil",
            "https://ha.example.org//",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                helper.origin(value)

    def test_redirect_is_never_followed(self):
        self.assertIsNone(
            helper.NoRedirect().redirect_request(
                None, None, 302, "Found", {}, "https://other.example.org"
            )
        )

    def test_empty_list_is_valid(self):
        self.assertEqual(
            helper.checked_list(
                {
                    "api_version": 1,
                    "binding_id": "binding",
                    "items": [],
                },
                "binding",
            ),
            [],
        )

    def test_wrong_binding_and_duplicate_uids_rejected(self):
        item = {"uid": "one", "summary": "Milk", "status": "needs_action"}
        for data in (
            {"api_version": 1, "binding_id": "other", "items": []},
            {"api_version": 1, "binding_id": "binding", "items": [item, item]},
        ):
            with self.subTest(data=data), self.assertRaises(ValueError):
                helper.checked_list(data, "binding")

    def run_completion(self, fresh_items):
        initial = {
            "api_version": 1,
            "binding_id": "binding",
            "items": [{"uid": "one", "summary": "Milk", "status": "needs_action"}],
        }
        receipt = {
            "operation_id": "operation",
            "uid": "one",
            "result": "completed",
            "replayed": False,
        }
        fresh = {**initial, "items": fresh_items}
        with (
            patch.object(helper, "call", side_effect=[initial, receipt, fresh]),
            patch.object(helper.uuid, "uuid4", return_value="operation"),
            patch.object(helper.getpass, "getpass", return_value="fake-watch-secret"),
            patch(
                "builtins.input",
                side_effect=[
                    "https://ha.example.org",
                    "key",
                    "binding",
                    "1",
                    "COMPLETE",
                ],
            ),
            patch("builtins.print"),
        ):
            helper.main()

    def test_completion_accepts_item_absent_from_open_snapshot(self):
        self.run_completion([])

    def test_completion_rejects_concurrent_reopen(self):
        with self.assertRaisesRegex(ValueError, "still unchecked"):
            self.run_completion(
                [{"uid": "one", "summary": "Milk", "status": "needs_action"}]
            )


if __name__ == "__main__":
    unittest.main()
