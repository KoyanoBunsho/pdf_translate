"""Loopback-only HTTP server for the Fumi React application."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import select
import shutil
import socket
import tempfile
import threading
import time
from urllib.parse import urlsplit
import uuid
import webbrowser

from documents import process_document
from translation import detect_language, model

ROOT = Path(__file__).resolve().parent
MAX_PDF = 100 * 1024 * 1024
ID = r"[0-9a-f]{32}"


class Cancelled(Exception):
    pass


class Jobs:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.Lock()
        self.items = {}
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pdf")

    def create(self, stream, size, model_id):
        self.expire()
        key = uuid.uuid4().hex
        folder = self.root / key
        folder.mkdir()
        try:
            with (folder / "original.pdf").open("wb") as output:
                remaining = size
                while remaining:
                    data = stream.read(min(remaining, 1024 * 1024))
                    if not data:
                        raise ValueError("ファイルの受信が中断されました。")
                    output.write(data)
                    remaining -= len(data)
            with (folder / "original.pdf").open("rb") as upload:
                if b"%PDF-" not in upload.read(1024):
                    raise ValueError("PDFファイルを選択してください。")
        except BaseException:
            shutil.rmtree(folder)
            raise
        with self.lock:
            self.items[key] = dict(id=key, model=model_id, status="working", phase="queued", total=0,
                                   originals=0, completed=0, current=0, region=0, regions=0)
        self.executor.submit(self.run, key)
        return key

    def expire(self):
        with self.lock:
            keys = [k for k,v in self.items.items() if time.monotonic() - v.get("finished", time.monotonic()) > 86400]
            for key in keys:
                self.items.pop(key)
        for key in keys:
            shutil.rmtree(self.root / key, ignore_errors=True)

    def get(self, key):
        with self.lock:
            if key not in self.items:
                raise FileNotFoundError
            return self.items[key].copy()

    def update(self, key, **values):
        with self.lock:
            self.items[key].update(values)

    def cancel(self, key):
        with self.lock:
            item = self.items.get(key)
            if not item:
                raise FileNotFoundError
            if item["status"] == "working":
                item["status"] = "cancelled"

    def run(self, key):
        def check():
            if self.get(key)["status"] == "cancelled":
                raise Cancelled()
        try:
            translate = partial(model.translate, source="en", target="ja", check=check, model_id=self.get(key)["model"])
            process_document(self.root / key, translate,
                             partial(self.update, key), check)
            with self.lock:
                if self.items[key]["status"] == "working":
                    self.items[key]["status"] = "done"
        except Cancelled:
            pass
        except Exception as error:
            print("PDF:", type(error).__name__, str(error), flush=True)
            self.update(key, status="error", error=str(error) or "PDFの処理に失敗しました。")
        finally:
            self.update(key, finished=time.monotonic())


class Handler(BaseHTTPRequestHandler):
    server_version = "Fumi"
    def log_message(self, format, *args):
        pass

    def send_content(self, code, content_type, data=None, path=None, attachment=False):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(path.stat().st_size if path else len(data)))
        self.send_header("Cache-Control", "no-store" if self.path.startswith("/api") else "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        if attachment:
            self.send_header("Content-Disposition", 'attachment; filename="translated.pdf"')
        self.end_headers()
        if path:
            with path.open("rb") as f:
                shutil.copyfileobj(f, self.wfile)
        else:
            self.wfile.write(data)

    def json(self, value, code=200):
        self.send_content(code, "application/json; charset=utf-8", json.dumps(value, ensure_ascii=False).encode())

    def handle_api(self, method):
        host = self.headers.get("Host", "")
        hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if host not in hosts:
            return self.json({"error": "localhostから開いてください。"}, 403)
        origin = self.headers.get("Origin")
        if method != "GET" and origin and origin != f"http://{host}":
            return self.json({"error": "同じアプリの画面から操作してください。"}, 403)
        path = urlsplit(self.path).path
        jobs = self.server.jobs
        if method == "GET":
            if path == "/api/health":
                return self.json(model.catalog())
            if path in ("/", "/text"):
                return self.file(ROOT / "static/index.html")
            if re.fullmatch(r"/static/(?:[\w.-]+|sample/[\w.-]+)", path):
                return self.file(ROOT / path[1:])
        if method == "POST" and path in ("/api/pdf", "/api/translate"):
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0:
                raise ValueError("入力が空です。")
            if length > (MAX_PDF if path == "/api/pdf" else 1024 * 1024):
                return self.json({"error": "PDFは100 MBまで、テキストは50,000文字まで入力できます。"}, 413)
            if path == "/api/pdf":
                if self.headers.get_content_type() != "application/pdf":
                    raise ValueError("PDFファイルを選択してください。")
                model_id = model.select(self.headers.get("X-Folio-Model"))
                return self.json({"id": jobs.create(self.rfile, length, model_id), "model": model_id}, 202)
            if self.headers.get_content_type() != "application/json":
                raise ValueError("JSON形式のテキストが必要です。")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict) or not isinstance(body.get("text"), str):
                raise ValueError("翻訳する文章を入力してください。")
            text = body["text"].strip()
            if not text or len(text) > 50000:
                raise ValueError("1〜50,000文字の文章を入力してください。")
            source = body.get("source", "auto")
            if source == "auto":
                source = detect_language(text)
            if source not in ("en", "ja"):
                raise ValueError("日本語か英語を指定してください。")
            target = "ja" if source == "en" else "en"
            model_id = model.select(body.get("model"))
            def check():
                if select.select([self.connection], [], [], 0)[0] and self.connection.recv(1, socket.MSG_PEEK) == b"":
                    raise BrokenPipeError
            translation = model.translate(text, source, target, check, model_id=model_id)
            return self.json(dict(source=source, target=target, model=model_id, text=translation))
        match = re.fullmatch(rf"/api/pdf/({ID})(?:/(source-\d+\.png|result-\d+\.png|translated\.pdf))?", path)
        if match:
            key, name = match.groups()
            item = jobs.get(key)
            if method == "DELETE" and not name:
                jobs.cancel(key)
                return self.json({"ok": True})
            if method == "GET":
                if not name:
                    return self.json({k:v for k,v in item.items() if k != "finished"})
                if name == "translated.pdf" and item["status"] != "done":
                    raise FileNotFoundError
                return self.file(jobs.root / key / name, attachment=name.endswith(".pdf"))
        raise FileNotFoundError

    def file(self, path, attachment=False):
        if not path.is_file():
            raise FileNotFoundError
        self.send_content(200, mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                          path=path, attachment=attachment)

    def route(self):
        try:
            self.handle_api(self.command)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except FileNotFoundError:
            self.json({"error": "ファイルが見つかりません。PDFをもう一度選択してください。"}, 404)
        except (ValueError, UnicodeError) as error:
            self.json({"error": str(error)}, 400)
        except Exception as error:
            self.json({"error": str(error) or "処理に失敗しました。"}, 500)

    do_GET = do_POST = do_DELETE = route


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="fumi-pdf-") as folder:
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as http:
            http.jobs = Jobs(folder)
            url = f"http://127.0.0.1:{http.server_port}"
            print(f"Fumi  {url}   (終了: Ctrl+C)", flush=True)
            if args.open:
                webbrowser.open(url)
            try:
                http.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                for key in list(http.jobs.items):
                    http.jobs.cancel(key)
                http.jobs.executor.shutdown(wait=True, cancel_futures=True)


if __name__ == "__main__":
    main()
