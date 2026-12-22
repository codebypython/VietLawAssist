"""In-memory boundary for an isolated custodian. No I/O and no default authorization.

Only an external, trusted custodian can authorize the commitment. Their adapter
must verify the frozen inventories, annotations, scope, exclusion allowlist and
rights and must atomically consume the nonce once. Never expose this as a
query service. Do not log or export intermediate commitments or exceptions.
"""
from copy import deepcopy
from hashlib import sha256
import json
import re

from .leakage import K08, OPEN, POLICY, custodian_flags, prepare, words
from .recovery import require

HEX = re.compile(r"[a-f0-9]{64}")
KEYS = {"id","family_id","source_group","variant_root","question","answer","split","graph","entities"}


def _valid_pin(value):
    return type(value) is str and HEX.fullmatch(value) is not None


def commitment(*,candidates,references,exclusions,approved,nonce):
    """Compute the private inventory digest locally. This is not a public offer."""
    require(type(candidates) is list and candidates and type(references) is list and references
            and _valid_pin(nonce), "inventory")
    rows=candidates+references
    require(type(approved) in (set,frozenset) and type(exclusions) is dict, "proof inventory")
    for item in approved:
        require(type(item) is tuple and len(item)==2 and item[0] in ("law","rubric")
                and _valid_pin(item[1]), "approved span")
    proof_list=[]
    for i,proofs in exclusions.items():
        require(type(i) is int and 0<=i<len(rows) and type(proofs) is list, "exclusion index")
        for proof in proofs:
            require(type(proof) is tuple and len(proof)==4 and proof[2:] in approved,"proof")
            first,last,_,pin=proof
            body=rows[i]["answer"]
            require(type(first) is int and type(last) is int and 0<=first<last<=len(body)
                    and sha256(body[first:last].encode()).hexdigest()==pin,"proof slice")
        proof_list.append((i,proofs))
    for i,row in enumerate(rows):
        require(type(row) is dict and row.keys()==KEYS and row["graph"] is not None
                and row["graph"]["issues"] and words(row["answer"]), "annotations")
        require(row["split"] in (OPEN if i<len(candidates) else
                {"test","blind","holdout","legacy","safety"}), "wrong partition")
        prepare(row)
    require(len({r["id"].casefold() for r in rows})==len(rows),"duplicate ID")
    obj=["vla03/custody-match/v1",K08,POLICY,nonce,candidates,references,
         sorted(proof_list),sorted(approved)]
    return sha256(json.dumps(obj,ensure_ascii=False,sort_keys=True,
                              separators=(",",":"),allow_nan=False).encode()).hexdigest()


def scan(*,candidates,references,exclusions,approved,nonce,authorize=None):
    """Return only public candidate IDs and reason codes, or one opaque error."""
    try:
        frozen=deepcopy(dict(candidates=candidates,references=references,exclusions=exclusions,
                             approved=approved,nonce=nonce))
        if authorize is not None and authorize(commitment(**frozen)) is True:
            return custodian_flags(frozen["candidates"],frozen["references"],
                                   exclusions=frozen["exclusions"],approved=frozen["approved"])
    except Exception:
        pass
    raise ValueError("custody scan unavailable") from None
