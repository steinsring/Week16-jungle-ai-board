import hashlib
from functools import cached_property
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


MODEL_ID = "multilingual-e5-small-int8"
DIMENSIONS = 384
MODEL_DIR = Path(__file__).resolve().parent / ".song-model"
MODEL_URL = "https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/"
MODEL_FILES = {
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
    "onnx/model_quantized.onnx": "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193",
}


def install_model():
    for relative_path, expected_hash in MODEL_FILES.items():
        path = MODEL_DIR / Path(relative_path).name
        if path.is_file():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with NamedTemporaryFile(dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            try:
                with urlopen(MODEL_URL + relative_path, timeout=45) as response:
                    for chunk in iter(lambda: response.read(1024 * 1024), b""):
                        output.write(chunk)
                        digest.update(chunk)
                if digest.hexdigest() != expected_hash:
                    raise ValueError(f"모델 파일 검증에 실패했어요. {path.name}")
                output.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)


class SongEmbeddings:
    @cached_property
    def encoder(self):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(MODEL_DIR / "tokenizer.json"))
        tokenizer.enable_truncation(max_length=512)
        tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        session = ort.InferenceSession(str(MODEL_DIR / "model_quantized.onnx"), options, providers=["CPUExecutionProvider"])
        return tokenizer, session

    def embed(self, texts, *, query=False):
        import numpy as np

        tokenizer, session = self.encoder
        prefix = "query: " if query else "passage: "
        batch = tokenizer.encode_batch([prefix + text for text in texts])
        inputs = {
            "input_ids": np.asarray([row.ids for row in batch], dtype=np.int64),
            "attention_mask": np.asarray([row.attention_mask for row in batch], dtype=np.int64),
            "token_type_ids": np.asarray([row.type_ids for row in batch], dtype=np.int64),
        }
        hidden, = session.run(["last_hidden_state"], {item.name: inputs[item.name] for item in session.get_inputs()})
        vectors = np.einsum("btd,bt->bd", hidden, inputs["attention_mask"], dtype=np.float32, casting="unsafe")
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if vectors.shape != (len(texts), DIMENSIONS) or not np.all(np.isfinite(norms) & (norms > 0)):
            raise ValueError("곡 임베딩을 올바르게 계산하지 못했어요.")
        return (vectors / norms).astype("<f4")
