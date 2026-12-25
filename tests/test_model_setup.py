"""Check first-launch coverage without downloading models or opening the microphone."""
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bridge
from macos import model_setup as setup


def options(name):
    console = (ROOT / "web/admin.html").read_text()
    select = console.split(f'<select id="{name}">', 1)[1].split("</select>", 1)[0]
    return set(re.findall(r'<option value="([^"]+)"', select))


class ModelSetupTests(unittest.TestCase):
    def test_first_launch(self):
        for everything in (False, True):
            with self.subTest(everything=everything), patch.object(setup, "language_data") as data, \
                    patch.object(setup, "english_model") as english, patch.object(setup, "download") as hf, \
                    patch.object(setup, "piper_voice") as piper:
                setup.first_launch(everything)
                data.assert_called_once()
                english.assert_called_once()
                repos = {call.args[0]: call.args[1] for call in hf.call_args_list}
                expected = {setup.WHISPER, setup.PROCESSOR, setup.KOKORO, bridge.DEFAULTS["model"]}
                if everything:
                    expected.update(options("model"), {bridge.OMNI_MODEL, setup.QWEN_VOICE})
                self.assertEqual(set(repos), expected)
                self.assertEqual(options("tts"), {"kokoro", "piper", "qwen3"})
                for voices in bridge.VOICES["kokoro"].values():
                    for voice in voices:
                        self.assertIn(f"voices/{voice}.safetensors", repos[setup.KOKORO])
                voices = {v for group in bridge.VOICES["piper"].values() for v in group}
                self.assertEqual({c.args[0] for c in piper.call_args_list}, voices if everything else set())

    def test_interrupted_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "config.json").write_text("{}")
            index = "model.safetensors.index.json"
            (folder / index).write_text(json.dumps({"weight_map": {"a": "part1", "b": "part2"}}))
            (folder / "part1").write_bytes(b"first")
            required = ["config.json", index]
            self.assertFalse(setup.cached(folder, required))
            (folder / "part2").touch()
            self.assertFalse(setup.cached(folder, required))
            (folder / "part2").write_bytes(b"second")
            with patch.object(setup, "snapshot_download", return_value=tmp) as fetch:
                setup.download("example/translator", required, setup.PATTERNS)
                fetch.assert_called_once_with("example/translator", local_files_only=True,
                                              allow_patterns=setup.PATTERNS)


if __name__ == "__main__":
    unittest.main()
