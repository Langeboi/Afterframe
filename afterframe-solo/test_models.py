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


if __name__ == "__main__":
    unittest.main()
