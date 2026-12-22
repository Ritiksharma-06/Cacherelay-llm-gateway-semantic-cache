"""Local CPU inference, optional outside the semantic workload."""

import asyncio
import hashlib
import math
import struct
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from typing import Protocol

DIM = 384
REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
VERSION = f"sentence-transformers/all-MiniLM-L6-v2@{REVISION}:mean-l2-f32-{DIM}:v1"
VECTOR = struct.Struct(f"<{DIM}f")
FILES = {
    "config.json": "953f9c0d463486b10a6871cc2fd59f223b2c70184f49815e7efbcab5d8908b41",
    "model.safetensors": "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db",
    "tokenizer.json": "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
}


class EmbeddingBusy(RuntimeError):
    pass


class EncodedVector(bytes):
    tokens: int


class Embedder(Protocol):
    @property
    def version(self) -> str: ...
    async def embed(self, text: str) -> bytes: ...


def unpack(blob: bytes) -> tuple[float, ...]:
    if len(blob) != VECTOR.size:
        raise ValueError("Invalid dimension")
    values = VECTOR.unpack(blob)
    if not math.isclose(math.sumprod(values, values), 1, abs_tol=1e-5):
        raise ValueError("Expected a finite unit vector")
    return values


def cosine(left: bytes, right: bytes) -> float:
    a, b = unpack(left), unpack(right)
    score = math.sumprod(a, b) / math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))
    return min(1.0, max(-1.0, score))


def load_minilm(directory: Path) -> Callable[[str], bytes]:
    for name, expected in FILES.items():
        with (directory / name).open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise ValueError("Embedding revision mismatch")
    # Optional CPU dependencies. No hub access, dynamic model code or pickle.
    torch = import_module("torch")
    transformers = import_module("transformers")
    torch.set_num_threads(1)
    tokenizer = import_module("tokenizers").Tokenizer.from_file(str(directory / "tokenizer.json"))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    config = transformers.BertConfig.from_json_file(str(directory / "config.json"))
    model = transformers.BertModel.from_pretrained(
        str(directory), config=config, local_files_only=True, use_safetensors=True
    ).eval()

    def encode(text: str) -> bytes:
        ids = tokenizer.encode(text).ids
        if len(ids) > 256:
            raise ValueError("Refusing truncated input")
        with torch.inference_mode():
            pooled = model(torch.tensor([ids])).last_hidden_state.mean(dim=1)
            normalized = torch.nn.functional.normalize(pooled, dim=1)
            result = EncodedVector(VECTOR.pack(*normalized[0].tolist()))
            result.tokens = len(ids)
            return result

    return encode


class LocalEmbedding:
    version = VERSION

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._encode: Callable[[str], bytes] | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="faq")
        self._idle = asyncio.Event()
        self._idle.set()

    async def _run[T](self, func: Callable[[], T]) -> T:
        # Cancellation cannot stop native inference. Keep the slot occupied
        # until the underlying job finishes, even after the caller times out.
        if not self._idle.is_set():
            raise EmbeddingBusy("Embedding capacity exhausted")
        job = asyncio.get_running_loop().run_in_executor(self._executor, func)
        self._idle.clear()

        def finished(future: asyncio.Future[T]) -> None:
            self._idle.set()
            if not future.cancelled():
                future.exception()

        job.add_done_callback(finished)
        return await asyncio.shield(job)

    async def start(self) -> None:
        self._encode = await self._run(lambda: load_minilm(self.directory))

    async def embed(self, text: str) -> bytes:
        encode = self._encode
        if encode is None or not 1 <= len(text) <= 256:
            raise ValueError("Unavailable model or invalid input")
        return await self._run(lambda: encode(text))

    def close(self) -> None:
        self._encode = None
        self._executor.shutdown(wait=False, cancel_futures=True)
