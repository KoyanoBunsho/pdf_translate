import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from server import Jobs
from translation import LocalModel


class ModelSelectionTest(unittest.TestCase):
    def test_incomplete_sharded_model_is_unavailable(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            python = home / ".venv/bin/python"
            python.parent.mkdir(parents=True)
            python.touch()
            names = ("config.json", "tokenizer_config.json", "tokenizer.jsonl", "chat_template.jinja",
                     "modeling_plamo_mlx.py", "tokenization_plamo.py")
            for name in names:
                (home / name).touch()
            (home / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {
                "a": "shard1.safetensors", "b": "shard2.safetensors"}}))
            (home / "shard1.safetensors").write_bytes(b"1")
            with patch("translation.PLAMO", home), patch.dict("translation.MODEL_DIRS", {"2b":home}):
                model = LocalModel()
                with self.assertRaises(ValueError):
                    model.select("2b")
                (home / "shard2.safetensors").write_bytes(b"2")
                self.assertEqual(model.select("2b"), "2b")
                with self.assertRaises(ValueError):
                    model.select("../models/2b")

    def test_switch_releases_old_worker_and_reuses_same_model(self):
        engine = LocalModel()
        workers = []
        def start(key):
            worker = Mock()
            worker.poll.return_value = None
            worker.stdout.readline.return_value = json.dumps({"text":key, "truncated":False})
            engine.process, engine.active_model = worker, key
            workers.append(worker)
        try:
            with patch.object(engine, "_start", side_effect=start) as starts:
                for key in ["0.8b","0.8b","2b","31b","0.8b"]:
                    self.assertEqual(engine.translate("Hello", "en", "ja", model_id=key), key)
                self.assertEqual([c.args for c in starts.call_args_list], [("0.8b",),("2b",),("31b",),("0.8b",)])
                for old in workers[:-1]:
                    old.terminate.assert_called_once()
                workers[-1].terminate.assert_not_called()
        finally:
            engine.close()

    def test_pdf_keeps_chosen_model_for_every_region(self):
        calls = []
        def fake_translate(text, source, target, check, model_id):
            check()
            calls.append((text, model_id))
            return text
        def fake_document(folder, translate, update, check):
            translate("First region")
            translate("Last region")
        with tempfile.TemporaryDirectory() as folder:
            jobs = Jobs(folder)
            with patch("server.process_document", fake_document), patch("server.model.translate", fake_translate):
                content = b"%PDF-1.7"
                keys = [jobs.create(io.BytesIO(content), len(content), m) for m in ("0.8b","2b")]
                jobs.executor.shutdown()
            self.assertEqual([jobs.get(k)["model"] for k in keys], ["0.8b","2b"])
            self.assertEqual([jobs.get(k)["status"] for k in keys], ["done","done"])
            self.assertEqual(calls, [(region,m) for m in ("0.8b","2b") for region in ("First region","Last region")])


if __name__ == "__main__":
    unittest.main()
