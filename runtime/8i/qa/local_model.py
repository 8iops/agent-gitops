"""CPU-only canary. No hosted accounts, remote model code, or product credentials."""
import hashlib
import subprocess
from pathlib import Path


def complete(model, prompt, folder):
    import numpy as np
    import onnxruntime as ort
    from tokenizers import Tokenizer

    for name, checksum in model["artifacts"].items():
        path = folder / Path(name).name
        url = f"https://huggingface.co/{model['repo']}/resolve/{model['revision']}/{name}"
        subprocess.run(["curl", "--proto", "=https", "-fsSL", "--max-time", "120",
                        "--retry", "2", "--max-filesize", "140000000", "-o", str(path), url],
                       check=True, timeout=250)
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
                raise ValueError("canary artifact digest mismatch")
    tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
    session = ort.InferenceSession(str(folder / "model_int8.onnx"), providers=["CPUExecutionProvider"])
    ids = np.array([tokenizer.encode(prompt).ids], dtype=np.int64)
    feed = {"input_ids": ids, "attention_mask": np.ones_like(ids),
            "position_ids": np.arange(ids.size, dtype=np.int64)[None, :]}
    for entry in session.get_inputs():
        if entry.name.startswith("past_key_values."):
            feed[entry.name] = np.empty((1, 3, 0, 64), dtype=np.float32)
    logits, = session.run(["logits"], {entry.name: feed[entry.name] for entry in session.get_inputs()})
    # Compare equal-length candidate completions. A grammatical continuation
    # of an open sentence need not begin with a city name.
    candidates = {}
    for city in model["choices"]:
        token, = tokenizer.encode(" " + city).ids
        candidates[token] = float(logits[0, -1, token])
    if len(candidates) < 2 or not np.isfinite(list(candidates.values())).all():
        raise ValueError("invalid model scores")
    return tokenizer.decode([max(candidates, key=candidates.get)]).strip()
