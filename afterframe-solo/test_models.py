import unittest

import common
import preferences
import pulse


class NewerModels(unittest.TestCase):
    def test_qwen3_requests_skip_thinking(self):
        self.assertIs(common.without_thinking({"model":"qwen3:8b"})["think"],False)
        self.assertNotIn("think",common.without_thinking({"model":"qwen2.5:7b"}))

    def test_qwen3_is_selectable_for_media_and_pulse(self):
        for name in ("qwen3:4b","qwen3:8b"):
            self.assertIn(name,preferences.MODELS)
            settings=dict(pulse.defaults(),model=name)
            self.assertEqual(pulse.validate(settings)["model"],name)

    def test_larger_qwen3_runs_from_system_ram(self):
        for name in ("qwen3:14b","qwen3:30b-a3b"):
            self.assertIn(name,preferences.MODELS)
            self.assertEqual(pulse.validate(dict(pulse.defaults(),model=name))["model"],name)
        self.assertEqual(pulse.validate(dict(pulse.defaults(),model="qwen3:32b"))["model"],"qwen3:32b")
        self.assertNotIn("qwen3:32b",preferences.MODELS)
        self.assertEqual(common.patience("qwen3:4b",600),600)
        self.assertEqual(common.patience("qwen3:30b-a3b",600),600*common.SLOW_FACTOR)
        self.assertEqual(common.patience(None,20),20)


if __name__ == "__main__":
    unittest.main()
