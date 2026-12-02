"""Keep one local model warm across PDF regions and text requests."""
import atexit
import json
import os
from pathlib import Path
import re
import subprocess
import threading

ROOT = Path(__file__).resolve().parent
PLAMO = Path(os.getenv("PLAMO_HOME", "~/Applications/PLaMo-Translate-31B")).expanduser()
MODEL_DIRS = {"0.8b": ROOT / "models/0.8b", "2b": ROOT / "models/2b", "31b": PLAMO / "model"}
JAPANESE = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾟ々〆〇一-鿿𠀀-𯿿]")


def detect_language(text):
    return "ja" if JAPANESE.search(text) else "en"


def cut_at(text, limit):
    # Prefer complete sentences, then words. Always consume at least one character.
    candidates = list(re.finditer(r"[。！？!?]\s*|\.\s+|\n+", text[:limit]))
    if candidates and candidates[-1].end() >= limit // 3:
        return candidates[-1].end()
    space = text.rfind(" ", limit // 3, limit)
    return space + 1 if space >= 0 else limit


class LocalModel:
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.active_model = None
        self.timer = None
        self.device = os.getenv("FOLIO_MLX_DEVICE", "auto")

    def installed(self, model_id):
        folder = MODEL_DIRS[model_id]
        if not (PLAMO / ".venv/bin/python").is_file():
            return False
        if not all((folder / name).is_file() for name in
                   ("config.json", "tokenizer_config.json", "tokenizer.jsonl", "chat_template.jinja",
                    "modeling_plamo_mlx.py", "tokenization_plamo.py")):
            return False
        index = folder / "model.safetensors.index.json"
        try:
            weights = set(json.loads(index.read_text())["weight_map"].values()) if index.is_file() else {"model.safetensors"}
            return bool(weights) and all((folder / name).stat().st_size > 0 for name in weights)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return False

    def catalog(self):
        entries = [{"id": key, "label": f"PLaMo {key.upper()}", "installed": self.installed(key)}
                   for key in MODEL_DIRS]
        default = next((item["id"] for item in entries if item["installed"]), None)
        return {"app": "Fumi", "models": entries, "default_model": default,
                "installed": default is not None, "model": f"PLaMo 3 Translate {default.upper()}" if default else None}

    def select(self, model_id):
        if model_id is None:
            # Callers predating model selection used the original 31B checkpoint.
            model_id = "31b" if self.installed("31b") else self.catalog()["default_model"]
        if model_id is None:
            raise ValueError("利用できるPLaMoモデルがありません。")
        if not isinstance(model_id, str) or model_id not in MODEL_DIRS:
            raise ValueError("モデル一覧から翻訳モデルを選択してください。")
        if not self.installed(model_id):
            raise ValueError(f"PLaMo {model_id.upper()} のモデルファイルまたはMLX実行環境が見つかりません。")
        return model_id

    def _start(self, model_id):
        self.select(model_id)
        cache = ROOT / ".cache" / "plamo"
        cache.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ, HF_HOME=str(cache), HF_MODULES_CACHE=str(cache / "modules"),
                   HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                   TOKENIZERS_PARALLELISM="false", PYTHONDONTWRITEBYTECODE="1",
                   FOLIO_MLX_DEVICE=self.device)
        self.process = subprocess.Popen(
            [str(PLAMO / ".venv/bin/python"), "-u", str(ROOT / "model_worker.py"), str(MODEL_DIRS[model_id])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", env=env,
        )
        self.active_model = model_id

    def _stop(self):
        process, self.process = self.process, None
        self.active_model = None
        if process:
            process.stdin.close()
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()

    def close(self):
        with self.lock:
            if self.timer:
                self.timer.cancel()
            self._stop()

    def _expire(self, process, timer):
        with self.lock:
            if self.process is process and self.timer is timer:
                self._stop()

    def _exchange(self, text, source, target, model_id):
        if self.active_model != model_id or self.process is None or self.process.poll() is not None:
            self._stop()
            self._start(model_id)
        try:
            self.process.stdin.write(json.dumps(dict(text=text, source=source, target=target)) + "\n")
            self.process.stdin.flush()
            return json.loads(self.process.stdout.readline())
        except (OSError, ValueError) as error:
            self._stop()
            raise RuntimeError("PLaMoの起動または推論に失敗しました。Macの空きメモリと起動ログを確認してください。") from error

    def _request(self, text, source, target, check, model_id):
        with self.lock:
            check()
            if self.timer:
                self.timer.cancel()
            response = self._exchange(text, source, target, model_id)
            if response.get("metal_error") and self.device == "auto":
                self._stop()
                self.device = "cpu"
                print("Metalを使用できないため、PLaMoをCPUで実行します。", flush=True)
                check()
                response = self._exchange(text, source, target, model_id)
            process = self.process
            timer = threading.Timer(300, lambda: self._expire(process, timer))
            timer.daemon = True
            self.timer = timer
            timer.start()
        if "error" in response:
            raise RuntimeError(response["error"])
        if response["truncated"]:
            if len(text) < 60:
                raise RuntimeError("訳文がモデルの出力上限を超えました。")
            middle = cut_at(text, len(text) // 2)
            parts = (self.translate(part, source, target, check, model_id=model_id)
                     for part in (text[:middle], text[middle:]))
            return (" " if target == "en" else "").join(parts)
        return response["text"]

    def translate(self, text, source, target, check=lambda: None, *, model_id="31b"):
        output = []
        for paragraph in re.split(r"(\n\s*\n)", text.strip()):
            if not paragraph.strip():
                output.append(paragraph)
                continue
            chunks = []
            while paragraph:
                end = cut_at(paragraph, 2200) if len(paragraph) > 2200 else len(paragraph)
                part, paragraph = paragraph[:end].strip(), paragraph[end:].lstrip()
                if part:
                    chunks.append(self._request(part, source, target, check, model_id))
            output.append((" " if target == "en" else "").join(chunks))
        return "".join(output)


model = LocalModel()
atexit.register(model.close)
