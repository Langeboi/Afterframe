import unittest

import common
import preferences


class NewerModels(unittest.TestCase):
    def test_qwen3_requests_skip_thinking(self):
        self.assertIs(common.without_thinking({"model":"qwen3:8b"})["think"],False)
        self.assertNotIn("think",common.without_thinking({"model":"qwen2.5:7b"}))

    def test_qwen3_is_selectable_for_media(self):
        for name in ("qwen3:4b","qwen3:8b"):
            self.assertIn(name,preferences.MODELS)

    def test_larger_qwen3_runs_from_system_ram(self):
        for name in ("qwen3:14b","qwen3:30b-a3b"):
            self.assertIn(name,preferences.MODELS)
        self.assertNotIn("qwen3:32b",preferences.MODELS)
        self.assertEqual(common.patience("qwen3:4b",600),600)
        self.assertEqual(common.patience("qwen3:30b-a3b",600),600*common.SLOW_FACTOR)
        self.assertEqual(common.patience(None,20),20)


if __name__ == "__main__":
    unittest.main()
