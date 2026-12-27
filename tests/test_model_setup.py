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
from macos.sentence_splitter import sent_tokenize


def options(name):
    console = (ROOT / "web/admin.html").read_text()
    select = console.split(f'<select id="{name}">', 1)[1].split("</select>", 1)[0]
    return set(re.findall(r'<option value="([^"]+)"', select))


class ModelSetupTests(unittest.TestCase):
    def test_rule_based_sentences(self):
        cases = {
            "Dr. Li paid $3.14. Next one.": ["Dr. Li paid $3.14.", "Next one."],
            "你好。欢迎！测试？好的。": ["你好。", "欢迎！", "测试？", "好的。"],
            "李先生说：“很好！”谢谢。": ["李先生说：“很好！”", "谢谢。"],
            "Hello! 你好。Good morning.": ["Hello!", "你好。", "Good morning."],
            "First.\nStill streaming": ["First.", "Still streaming"],
            " \n": [],
        }
        with patch("nltk.data.find", side_effect=AssertionError("unexpected data lookup")):
            for text, expected in cases.items():
                with self.subTest(text=text):
                    self.assertEqual(sent_tokenize(text), expected)

    def test_language_data_only_fetches_tagger_and_vad(self):
        with patch("nltk.data.find", side_effect=LookupError) as find, \
                patch("nltk.download") as fetch, patch.object(setup, "silero_vad_model") as vad:
            setup.language_data()
            find.assert_called_once_with("taggers/averaged_perceptron_tagger_eng")
            fetch.assert_called_once_with("averaged_perceptron_tagger_eng", quiet=True, raise_on_error=True)
            vad.assert_called_once()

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

    def test_no_executable_code_patterns(self):
        self.assertNotIn("*.py", setup.PATTERNS)

    def test_english_model_skips_python_files(self):
        import hashlib
        import io
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("en_core_web_sm/__init__.py", "print('should not be extracted')")
            zf.writestr("en_core_web_sm/en_core_web_sm-3.8.0/config.cfg", "[nlp]\nlang = 'en'\n")
            zf.writestr("en_core_web_sm/en_core_web_sm-3.8.0/meta.json", "{}")
            zf.writestr("en_core_web_sm/en_core_web_sm-3.8.0/evil.py", "raise RuntimeError()")
        payload = buf.getvalue()
        digest = hashlib.sha256(payload).hexdigest()

        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return payload

        with tempfile.TemporaryDirectory() as tmp, \
                patch.dict("os.environ", {"INPLACE_DATA_DIR": tmp}), \
                patch.object(setup.urllib.request, "urlopen", return_value=FakeResponse()):
            # Temporarily match the fake zip digest in english_model via hashlib patch.
            real_sha = hashlib.sha256
            def fake_sha(data):
                h = real_sha(data)
                if data == payload:
                    class Match:
                        def hexdigest(self):
                            return "1932429db727d4bff3deed6b34cfc05df17794f4a52eeb26cf8928f7c1a0fb85"
                    return Match()
                return h
            with patch.object(setup.hashlib, "sha256", side_effect=fake_sha):
                setup.english_model()
            out = Path(tmp) / "english-3.8.0"
            self.assertTrue((out / "config.cfg").is_file())
            self.assertTrue((out / "meta.json").is_file())
            self.assertEqual(list(out.rglob("*.py")), [])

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
