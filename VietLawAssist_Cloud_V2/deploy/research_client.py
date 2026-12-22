"""Client restricted to one short-lived, authenticated Modal experiment."""

from types import SimpleNamespace
from contextvars import ContextVar
from time import perf_counter
from .modal_web import CampusLLM
from .modal_research import ephemeral, derive, seal, unseal, receipt

attempts = ContextVar("academic_attempts")


class SealedCampus(CampusLLM):
    def __init__(self, worker, pub):
        self.remote = worker
        self.pub = pub
        super().__init__(
            SimpleNamespace(
                generate=SimpleNamespace(remote_gen=SimpleNamespace(aio=self.send))
            )
        )

    async def send(self, data):
        t = perf_counter()
        k, peer = ephemeral()
        cipher = derive(k, self.pub)
        proof = receipt(data)
        rec = dict(**proof, accepted=False, received=False)
        ctx = attempts.get()
        ctx["requests"].append(rec)
        rec["sent_ms"] = round((t - ctx["start"]) * 1000, 2)
        seq = 1
        async for packet in self.remote.encrypted.remote_gen.aio(
            peer, seal(cipher, 0, data)
        ):
            event = unseal(cipher, seq, packet)
            seq += 1
            if seq == 2:
                if event != proof:
                    raise RuntimeError("Receipt mismatch")
                rec.update(
                    accepted=True,
                    ack_ms=round((perf_counter() - ctx["start"]) * 1000, 2),
                )
                continue
            rec["inference_ms"] = event["elapsed_ms"]
            for part in event["parts"]:
                if not rec["received"] and isinstance(part, str) and part:
                    rec.update(
                        received=True,
                        first_ms=round((perf_counter() - ctx["start"]) * 1000, 2),
                        worker_first_ms=event["first_ms"],
                    )
                if isinstance(part, dict):
                    rec["reason"] = part.get("finish_reason")
                yield part
