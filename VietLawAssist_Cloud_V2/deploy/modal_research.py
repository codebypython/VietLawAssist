"""Ephemeral, private Modal RPC. Only encrypted packets cross the function boundary."""

import hashlib
import json
import os
from pathlib import Path
import time

from . import modal_inference as base

LIMIT = 1500


def lease(now, end):
    seconds = end - now
    if not 0 < seconds <= LIMIT:
        raise ValueError("Invalid or expired trial")
    return seconds


def ephemeral():
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    k = X25519PrivateKey.generate()
    return k, k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def derive(key, peer):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives import hashes

    material = key.exchange(X25519PublicKey.from_public_bytes(peer))
    return AESGCM(
        HKDF(
            algorithm=hashes.SHA256(), length=32, salt=None, info=b"vl-research-v1"
        ).derive(material)
    )


def encode(data):
    return json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def seal(cipher, seq, value):
    nonce = os.urandom(12)
    return nonce + cipher.encrypt(nonce, encode(value), seq.to_bytes(8, "big"))


def unseal(cipher, seq, packet):
    return json.loads(cipher.decrypt(packet[:12], packet[12:], seq.to_bytes(8, "big")))


def receipt(request):
    parts = []
    for m in request["messages"]:
        if m["role"] != "user":
            continue
        data = json.loads(m["content"])
        for row in data.get("hoc_lieu_298", []):
            parts.append(
                [
                    row["doc_id"],
                    hashlib.sha256(row["text"].encode()).hexdigest(),
                    len(row["text"]),
                ]
            )
    if len(parts) > 2 or any(r[2] > 320 for r in parts):
        raise ValueError("Academic material over limit")
    return {
        "request_sha256": hashlib.sha256(
            encode(base.build_request(request))
        ).hexdigest(),
        "passages": parts,
    }


if base._sdk is not None:
    sdk = base._sdk

    class StudyWorker:
        @sdk.enter()
        async def start(self):
            self.end = int(os.environ["VIETLAW_INFERENCE_EXPIRES_AT"])
            lease(time.time(), self.end)
            self.k, self.pub = ephemeral()
            self.seen = set()
            t = time.monotonic()
            self.model = base.LocalInference(self.end)
            await self.model.start()
            self.start_ms = round((time.monotonic() - t) * 1000, 2)

        @sdk.exit()
        async def stop(self):
            if hasattr(self, "model"):
                self.model.stop()
            self.k = None

        @sdk.method()
        async def handshake(self):
            lease(time.time(), self.end)
            if not await self.model.probe():
                raise RuntimeError("No model")
            return self.pub, self.start_ms, base.MODEL_REVISION

        @sdk.method(is_generator=True)
        async def encrypted(self, peer, packet):
            lease(time.time(), self.end)
            if peer in self.seen or len(self.seen) >= 128 or len(packet) > 500000:
                raise RuntimeError("Invalid trial input")
            self.seen.add(peer)
            try:
                cipher = derive(self.k, peer)
                data = unseal(cipher, 0, packet)
                proof = receipt(data)
                yield seal(cipher, 1, proof)
                started = time.monotonic()
                buf = []
                seq = 2
                first = None
                # Disable key/value reuse between prompts without altering message text.
                import httpx

                class ScopedClient(httpx.AsyncClient):
                    def stream(self, *args, **kwargs):
                        kwargs["json"]["cache_salt"] = os.urandom(24).hex()
                        return super().stream(*args, **kwargs)

                async with ScopedClient(
                    timeout=httpx.Timeout(30, connect=3, read=65), trust_env=False
                ) as client:
                    async for piece in self.model._stream(client, data):
                        if first is None and isinstance(piece, str):
                            first = round((time.monotonic() - started) * 1000, 2)
                        buf.append(piece)
                        if seq == 2 or len(buf) >= 24 or isinstance(piece, dict):
                            yield seal(
                                cipher,
                                seq,
                                {
                                    "first_ms": first,
                                    "parts": buf,
                                    "elapsed_ms": round(
                                        (time.monotonic() - started) * 1000, 2
                                    ),
                                },
                            )
                            seq += 1
                            buf = []
            except Exception as exc:
                raise RuntimeError(
                    "Private inference failed: " + type(exc).__name__
                ) from None


def crypto_image(image):
    # The base vLLM image may expose the OS cryptography package without cffi.
    # Pin isolated wheels in the trial image only. Fail on CPU before reserving L4.
    return image.run_commands(
        "python3 -m pip install --target=/opt/vl-crypto --only-binary=:all: "
        "--no-cache-dir --disable-pip-version-check cffi==1.17.1 cryptography==44.0.3 pycparser==2.22",
        'PYTHONPATH=/opt/vl-crypto python3 -c "from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey; '
        'from cryptography.hazmat.primitives.ciphers.aead import AESGCM; X25519PrivateKey.generate(); AESGCM.generate_key(bit_length=256)"',
    )


def register(app, end):
    lease(time.time(), end)
    image = (
        base.inference_image(sdk, prepare=crypto_image)
        .env({"PYTHONPATH": "/root:/opt/vl-crypto"})
        .add_local_file(
            Path(__file__), "/root/VietLawAssist_Cloud_V2/deploy/modal_research.py"
        )
    )
    return app.cls(
        image=image,
        gpu="L4",
        cpu=(2.0, 2.0),
        memory=(10240, 10240),
        include_source=False,
        serialized=False,
        min_containers=0,
        max_containers=1,
        buffer_containers=0,
        scaledown_window=20,
        timeout=150,
        startup_timeout=240,
        retries=0,
        env={"VIETLAW_INFERENCE_EXPIRES_AT": str(end)},
    )(sdk.concurrent(max_inputs=4)(StudyWorker))
