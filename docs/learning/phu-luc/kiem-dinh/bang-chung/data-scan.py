import ast, hashlib, json, os, re, sqlite3, unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import quote
root = Path("VietLawAssist_Cloud_V2")
load = lambda p: json.loads(p.read_text(encoding="utf-8"))
sha = lambda p: hashlib.file_digest(p.open("rb"), "sha256").hexdigest()
dbp = root / "runtime_data/vietlaw_v2.db"
db = sqlite3.connect(dbp.resolve().as_uri()+"?mode=ro", uri=True)
db.row_factory = sqlite3.Row
articles = [dict(r) for r in db.execute("SELECT * FROM articles")]
clauses = [dict(r) for r in db.execute("SELECT * FROM article_clauses")]
chunks = [dict(r) for r in db.execute("SELECT * FROM textbook_chunks")]
meta = dict(db.execute("SELECT key,value FROM corpus_metadata").fetchall())
index = load(root/"runtime_data/indices/dense_index_meta.json")
ids = {x["id"] for x in articles}|{x["chunk_id"] for x in chunks}
hp = root/"contracts/holdout_v2.json"
holdout = load(hp)["items"]
gold = {c for r in holdout if not r["expect_abstain"] for c in r["expected_citations"]}
def key(text):
    return " ".join(re.findall(r"\w+",unicodedata.normalize("NFC",text).casefold()))
def grams(text):
    words = key(text).split()
    return set(zip(words,words[1:],words[2:],words[3:],words[4:]))
def q(row):
    msgs = row.get("messages") or row.get("prompt") or []
    if isinstance(msgs,list):
        return next((x["content"] for x in reversed(msgs) if x.get("role")=="user"),"")
    return msgs if isinstance(msgs,str) else ""
train = root / "training/artifacts_v22"
packs = {}
for part in ("train_sft","val_sft","train_dpo","val_dpo"):
    path = train/(part+"_v2.jsonl")
    packs[part] = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
golds = [(r["id"],key(r["question"]),grams(r["question"])) for r in holdout]
def overlap(a,b):
    return sorted({x["scenario_family_id"] for x in packs[a]} & {x["scenario_family_id"] for x in packs[b]})
stats = {}
for name,rows in packs.items():
    counts = Counter(key(q(x)) for x in rows)
    hits=[]
    for row in rows:
        text=q(row); g=grams(text)
        for hid,hq,hg in golds:
            score=len(g&hg)/len(g|hg) if g and hg else 0
            if key(text)==hq or score>=.6:
                hits.append([row["id"],hid,key(text)==hq,round(score,4)])
    invalid=[]
    for row in rows:
        if name.endswith("sft"):
            roles=[x.get("role") for x in row.get("messages",[])]
            valid=bool(q(row) and roles and roles[-1]=="assistant" and row["messages"][-1].get("content"))
        else:
            valid=bool(q(row) and row.get("chosen") and row.get("rejected") and row["chosen"]!=row["rejected"])
        if not valid: invalid.append(row["id"])
    stats[name]={"rows":len(rows),"families":len({r["scenario_family_id"] for r in rows}),"duplicate_query_groups":sum(v>1 for v in counts.values()),"bad_shape":invalid,"holdout_exact_or_5gram_jaccard_ge_0_6":hits,"metadata_keys":list(rows[0].get("metadata",{}))}
code={}
for name in ["VietLawAssist_Cloud_V2/backend","VietLawAssist_Cloud_V2/rag","VietLawAssist_Cloud_V2/data","VietLawAssist_Cloud_V2/symbolic","VietLawAssist_Cloud_V2/training","VietLawAssist_Cloud_V2/eval","engine/app"]:
    files=sorted(Path(name).rglob("*.py"))
    counts=[]
    for p in files:
        src=p.read_text(encoding="utf-8-sig")
        tree=ast.parse(src,filename=str(p))
        counts.append((len(src.splitlines()),sum(isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) for n in ast.walk(tree))))
    code[name]={"files":len(files),"lines":sum(x for x,y in counts),"functions":sum(y for x,y in counts)}
out={"db":{"file_sha256":sha(dbp),"corpus_sha256":meta.get("corpus_sha256"),"quick_check":db.execute("PRAGMA quick_check").fetchone()[0],"fk_errors":len(db.execute("PRAGMA foreign_key_check").fetchall()),"counts":[len(articles),len(clauses),len(chunks)],"empty_content":{name:[r[next(iter(r))] for r in rows if not r["content"].strip()] for name,rows in [("articles",articles),("clauses",clauses),("chunks",chunks)]},"missing_source":[x["id"] for x in articles if not x["source_doc"]],"missing_effective_date":[x["id"] for x in articles if not x["effective_date"]],"non_nfc_count":sum(unicodedata.normalize("NFC",x["content"])!=x["content"] for x in articles+clauses+chunks),"duplicate_article_identity":[list(k) for k,v in Counter((r["law_code"],r["article_number"]) for r in articles).items() if v>1],"clause_identity_mismatch":db.execute("SELECT count(*) FROM article_clauses c JOIN articles a ON a.id=c.article_id WHERE a.law_code<>c.law_code OR a.article_number<>c.article_number").fetchone()[0],"dense_docs":len(index["doc_ids"]),"dense_unique_docs":len(set(index["doc_ids"])),"dense_docs_missing":sorted(ids-set(index["doc_ids"])),"dense_extra_docs":sorted(set(index["doc_ids"])-ids),"dense_hash_matches":index["corpus_sha256"]==meta.get("corpus_sha256"),"holdout_cited_ids_count":len(gold),"holdout_missing_ids":sorted(gold-ids)},"holdout":{"sha256":sha(hp),"freeze_matches":sha(hp)==(root/"contracts/holdout_v2.sha256").read_text(encoding="utf-8").split()[0],"modes":dict(Counter(r["mode"] for r in holdout)),"abstain_count":sum(r["expect_abstain"] for r in holdout)},"training":stats,"family_overlap":{"sft":overlap("train_sft","val_sft"),"dpo":overlap("train_dpo","val_dpo")},"code_ast":code}
print(json.dumps(out,ensure_ascii=True,indent=2))
