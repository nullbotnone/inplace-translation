"""Regression: malformed settings must not stop the console or lose the last complete file."""
import errno
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bridge


class SettingsTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "config.json"
        self.enterContext(patch.object(bridge, "CONFIG_PATH", self.path))

    def test_unreadable_or_nonobject_settings_open_with_defaults(self):
        for raw in (b'{"source":"zh","target":', b'[{"target":"en"}]', b'null',
                    b'{"device":"USB Audio CODEC\xff"}'):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                status = bridge.Pipeline().status()
                self.assertTrue(status["config_warning"])
                self.assertEqual(status["state"], "stopped")
                self.assertEqual(status["config"], bridge.DEFAULTS)
                self.assertEqual(self.path.read_bytes(), raw)

    def test_wrong_field_types_keep_valid_settings_and_original_file(self):
        raw = (b'{"source":"zh","target":["en"],"device":"USB Audio CODEC",\n'
               b' "tts":{},"chat_size":true,"lead_ms":650,"stt":[]}')
        self.path.write_bytes(raw)
        pipeline = bridge.Pipeline()
        status = pipeline.status()
        self.assertTrue(status["config_warning"])
        self.assertEqual(status["config"], dict(bridge.DEFAULTS, source="zh",
                                                device="USB Audio CODEC", lead_ms=650))
        self.assertFalse(pipeline.update({"lead_ms": 650}))
        self.assertEqual(self.path.read_bytes(), raw)

    def test_topic_changes_update_the_live_prompt_without_restart(self):
        with patch.object(bridge, "GLOSSARY_PATH", self.path.parent / "glossary.txt"):
            pipeline = bridge.Pipeline()
            pipeline.state, pipeline.ws = "running", Mock()
            self.assertEqual(pipeline.cfg["topic"], "")
            for bad in [None, ["input"], "x" * 161, "first\nsecond"]:
                self.assertFalse(pipeline.update({"topic": bad}))
            pipeline.ws.send.assert_not_called()
            for topic in ("Battery design workshop", "细胞生物学", ""):
                self.assertFalse(pipeline.update({"topic": topic}))
                pipeline.ws.send.assert_called_once()
                message = json.loads(pipeline.ws.send.call_args.args[0])
                prompt = message["session"]["instructions"]
                self.assertEqual(prompt, bridge.instructions(dict(bridge.DEFAULTS, topic=topic)))
                self.assertEqual(bridge.Pipeline().cfg["topic"], topic)
                pipeline.ws.send.reset_mock()

    def test_changes_while_models_load_restart_the_launch(self):
        pipeline = bridge.Pipeline()
        with patch.object(pipeline, "restart") as restart:
            for change, restarts in (({"target": "en"}, 1), ({"source": "zh"}, 2), ({"lead_ms": 650}, 2)):
                pipeline.state = "starting"
                self.assertFalse(pipeline.update(change))
                self.assertEqual(restart.call_count, restarts, change)
            pipeline.state = "running"
            self.assertTrue(pipeline.update({"chat_size": 4}))
            self.assertEqual(restart.call_count, 2)

    def test_interrupted_replacement_keeps_saved_and_active_settings(self):
        raw = b'{"source":"zh","target":"en","device":null}\n'
        self.path.write_bytes(raw)
        pipeline = bridge.Pipeline()
        with patch("os.replace", side_effect=OSError(errno.EIO, "I/O error")):
            with self.assertRaises(OSError):
                pipeline.update({"device": "USB Audio CODEC"})
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertIsNone(pipeline.status()["config"]["device"])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_successful_edit_saves_fallback_and_clears_warning(self):
        self.path.write_bytes(b'{"source":"zh","target":')
        pipeline = bridge.Pipeline()
        pipeline.update({"target": "en", "source": "zh", "tts": "piper"})
        self.assertEqual(json.loads(self.path.read_text()), dict(bridge.DEFAULTS, target="en",
                         source="zh", tts="piper", voice=bridge.DEFAULT_VOICE["piper"]["en"]))
        for running in (pipeline, bridge.Pipeline()):
            self.assertFalse(running.status()["config_warning"])
            self.assertEqual(running.status()["config"]["target"], "en")


if __name__ == "__main__":
    unittest.main()
