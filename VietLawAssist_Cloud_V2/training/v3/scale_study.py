"""Budget-matched study using the V2 optimizer on two nested, independently approved cohorts.

The historical two-epoch protocol stays separate. Registration hashes are consistency
checks. The coordinator must enforce the live data, spending and job authorizations.
"""
from collections import Counter
from dataclasses import asdict, dataclass, replace
import json
import random

from . import qlora as q, registration as reg
from .checkpoint import _assert_safe_directory, canonical_json
from .inputs import InputPairs, TASKS


LARGE = dict(CIVIL_INHERIT=200, VPPL_ELEMENTS=175, QHPL_STRUCTURE=100, QPPL_STRUCTURE=100,
             CRIMINAL_AGE=88, TRUE_FALSE=112, GENERAL_THEORY=125, FREE_CHAT=100)
SMALL = dict(CIVIL_INHERIT=90, VPPL_ELEMENTS=78, QHPL_STRUCTURE=45, QPPL_STRUCTURE=45,
             CRIMINAL_AGE=39, TRUE_FALSE=50, GENERAL_THEORY=56, FREE_CHAT=45)
BOUNDARIES = (63, 125, 188, 250)


@dataclass(frozen=True)
class Study:
    pairs: InputPairs
    nested: tuple[str, ...]
    extra: tuple[str, ...]
    recipe: q.Recipe
    eos_id: int


def _study_splits(study):
    if (not isinstance(study, Study) or not isinstance(study.recipe, q.Recipe)
            or study.recipe.version != "V2" or type(study.eos_id) is not int):
        raise ValueError("expected a V2 optimizer and a fixed tokenizer")
    rows = study.pairs.rows
    train = {x.row_id: x.task for x in rows if x.split == "train"}
    valid = Counter(x.task for x in rows if x.split == "validation")
    if (study.pairs.rejected or len(rows) != 1064 or len({x.row_id for x in rows}) != len(rows)
            or any(not x.row_id or not x.family for x in rows)
            or len({x.family for x in rows}) != len(rows)
            or Counter(train.values()) != LARGE or valid != {task: 8 for task in TASKS}):
        raise ValueError("unexpected cohort sizes, duplicates or split leakage")
    inner, repeats = set(study.nested), set(study.extra)
    if (len(inner) != len(study.nested) or len(repeats) != len(study.extra)
            or not repeats < inner < train.keys() or Counter(train[k] for k in inner) != SMALL
            or Counter(train[k] for k in repeats) != {k: 2*LARGE[k] - 4*SMALL[k] for k in TASKS}):
        raise ValueError("expected a nested cohort and balanced repeat allocation")
    small = replace(study.pairs, rows=tuple(x for x in rows if x.split == "validation" or x.row_id in inner))
    return {448: small, 1000: study.pairs}


def _plan(study, rows):
    ids = [x.row_id for x in rows if x.split == "train"]
    rng = random.Random(study.recipe.seed)
    indices = list(range(len(ids)))
    blocks = [indices.copy() for _ in range(2000 // len(ids))]
    if len(ids) == 448:
        extra = set(study.extra)
        blocks.append([i for i, key in enumerate(ids) if key in extra])
    steps = []
    for epoch, block in enumerate(blocks, 1):
        rng.shuffle(block)
        for pos in range(0, len(block), 8):
            number = len(steps) + 1
            steps.append(q.Update(tuple(block[pos:pos+8]), number, epoch, number in BOUNDARIES))
    if len(steps) != 250 or any(len(s.indices) != 8 for s in steps):
        raise ValueError("incomplete accumulation window")
    return tuple(steps)


def _measure(study, pairs):
    for row in pairs.rows:
        if (len(set(row.support)) != len(row.support)
                or len(set(row.c4_selected)) != len(row.c4_selected)):
            raise ValueError("duplicate evidence")
    data = {arm: q.partition(pairs, arm, study.eos_id) for arm in ("C3", "C4")}
    if (data["C3"].validation != data["C4"].validation
            or data["C3"].order_pin != data["C4"].order_pin
            or not any(row.split == "train" and len(row.c4_selected) > len(row.support)
                       and row.c3.input_ids != row.c4.input_ids for row in pairs.rows)):
        raise ValueError("paired validation, order or context contrast missing")
    plan = _plan(study, pairs.rows)
    visits = [i for s in plan for i in s.indices]
    budget = {
        "supervised": sum(data["C3"].train[i].supervised_tokens for i in visits),
        **{arm: sum(len(batch.train[i].input_ids) for i in visits) for arm, batch in data.items()},
    }
    return data, plan, budget


def prepare(study, size):
    """Recompute both token budgets and bind the exact rows, selections and update order."""
    if type(size) is not int or size not in (448, 1000):
        raise ValueError("unsupported scale")
    groups = _study_splits(study)
    views = {n: _measure(study, pairs) for n, pairs in groups.items()}
    seals = {}
    for n, (batches, steps, totals) in views.items():
        seals[str(n)] = dict(order=batches["C3"].order_pin, budget=totals,
                             inputs={arm: b.inputs_pin for arm, b in batches.items()},
                             schedule=q.digest([asdict(s) for s in steps]))
    specs = dict(protocol="nested-448-1000-v1", cohorts=seals, recipe=asdict(study.recipe),
                 revision=q.REVISION, base=q.digest(q.BASE_FILES), versions=dict(q.VERSIONS),
                 eos_id=study.eos_id, targets=list(q.TARGETS), kernel="sdpa", quantization="nf4_double",
                 lr=1.e-4, optimizer="paged_adamw_8bit", warmup=.05, scheduler="cosine",
                 dropout=.05, clip=1., microbatch=1, accumulation=8, early_stopping=False, min_delta=.001,
                 validation_policy="clean", shortlist="lowest_two_nll_then_earliest")
    # Both arms must use the same number of response tokens and similar total work.
    left, right = (views[n][2] for n in (448, 1000))
    if (left["supervised"] != right["supervised"]
            or any(100 * abs(left[k] - right[k]) > right[k] for k in ("C3", "C4"))):
        raise ValueError("unmatched token budgets")
    current = seals[str(size)]
    config = dict(**specs, train=size, validation=64, updates=250, boundaries=list(BOUNDARIES),
                  exposures={k: 2*v for k, v in LARGE.items()}, schedule=current["schedule"],
                  study_sha256=q.digest(specs))
    return config, views[size][0], views[size][1]


def pair_config(study, size):
    return prepare(study, size)[0]


def validate_fit(study, train, validation, plan, identity):
    config, data, expected = prepare(study, len(train))
    selected = data[identity["arm"]]
    if (q.digest(config) != identity["config_sha256"] or identity["model_revision"] != q.REVISION
            or identity["seed"] != study.recipe.seed or plan != expected
            or selected.train != train or selected.validation != validation):
        raise ValueError("scale registration, seed, training rows or order mismatch")


def run_arm(*, study, size, arm, identities, expected_pin, authorize, root, base, resume=None):
    """Run an approved fixed-budget arm. The live lease is always required."""
    identities = json.loads(canonical_json(identities))
    pin = reg.registration_pin(identities)
    if arm not in ("C3", "C4") or pin != expected_pin:
        raise ValueError("unregistered scale pair")

    def live():
        return callable(authorize) and authorize(pin, arm) is True

    q.require_live(live)
    root = _assert_safe_directory(root)
    if any(root.iterdir()):
        raise ValueError("use an empty attempt directory")
    config, batches, plan = prepare(study, size)
    identity = identities[arm]
    if identity["seed"] != study.recipe.seed or q.digest(config) != identity["config_sha256"]:
        raise ValueError("scale input, schedule or seed changed")
    engine = q.load_fresh(base, study.recipe, len(plan), live)
    q.require_live(live)
    data = batches[arm]
    result = q.fit(engine, data.train, data.validation, plan, identity, root, live,
                   study=study, resume=resume)
    completed = len(result["training"])
    return {**result, "run_id": identity["run_id"], "arm": arm, "registration_sha256": pin,
            "study_sha256": config["study_sha256"], "config_sha256": identity["config_sha256"],
            "completed_steps": completed, "full_budget": completed == len(plan),
            "dev_candidates": reg.shortlist(result["validation"])}
