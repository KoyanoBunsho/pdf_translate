"""JSON-lines inference worker, launched with the installed PLaMo MLX interpreter."""
import contextlib
import json
import os
from pathlib import Path
import sys


def main():
    channel = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        import mlx.core as mx
        if os.getenv("FOLIO_MLX_DEVICE") == "cpu":
            mx.set_default_device(mx.cpu)
            mx.disable_compile()
        from mlx_lm import load, stream_generate
        from mlx_lm.sample_utils import make_sampler

        model, tokenizer = load(
            str(Path(sys.argv[1])), trust_remote_code=True,
            tokenizer_config={"trust_remote_code": True},
        )
        sampler = make_sampler(temp=0)
        for line in sys.stdin:
            try:
                request = json.loads(line)
                prompt = tokenizer.apply_chat_template(
                    [{"role": "user", "content": request["text"]}],
                    source_lang=request["source"], target_lang=request["target"],
                    add_generation_prompt=True, tokenize=False,
                )
                has_bos = tokenizer.bos_token and prompt.startswith(tokenizer.bos_token)
                tokens = tokenizer.encode(prompt, add_special_tokens=not has_bos)
                parts, finish = [], None
                for item in stream_generate(model, tokenizer, prompt=tokens, max_tokens=4096,
                                            sampler=sampler, prefill_step_size=512):
                    parts.append(item.text)
                    finish = item.finish_reason
                value = "".join(parts).strip()
                if not value:
                    raise ValueError("モデルが空の訳文を返しました。")
                result = {"text": value, "truncated": finish == "length"}
            except Exception as error:
                print(type(error).__name__, str(error), file=sys.stderr, flush=True)
                metal_error = any(word in str(error) for word in
                                  ("MTLCompilerService", "Unable to build metal library", "No Metal device"))
                result = {"error": "PLaMoでの推論に失敗しました。", "metal_error": metal_error}
            print(json.dumps(result, ensure_ascii=False), file=channel, flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
