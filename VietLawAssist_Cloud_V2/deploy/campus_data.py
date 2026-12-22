"""Student-owned, durable conversation data. No implicit access for administrators."""
from __future__ import annotations

from contextlib import contextmanager, closing
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sqlite3
import time

RETENTION = 30
ZONE = timezone(timedelta(hours=7))


def public_time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(ZONE)


class ConversationRepository:
    """Each instance is permanently bound to a single student's database."""

    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            yield db

    def initialize(self):
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reports(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    turn INTEGER NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
                    note TEXT NOT NULL,
                    consent INTEGER NOT NULL CHECK(consent IN (0,1)),
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_reports_turn ON reports(turn);
            """)

    def purge(self, now: float) -> bool:
        oldest = datetime.fromtimestamp(now, timezone.utc) - timedelta(days=RETENTION)
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""DELETE FROM feedback_flywheel
                         WHERE julianday(created_at)<=julianday(?) OR session_id IN
                         (SELECT session_id FROM sessions WHERE julianday(updated_at)<=julianday(?))""",
                       (oldest.isoformat(), oldest.isoformat()))
            db.execute("DELETE FROM sessions WHERE julianday(updated_at)<=julianday(?)",
                       (oldest.isoformat(),))
            return bool(db.total_changes)

    @staticmethod
    def summary(row):
        date = public_time(row["updated_at"])
        return dict(id=row["first_id"], session_id=row["session_id"], title=row["title"],
                    last_turn_id=row["last_turn_id"], updated_at=date.isoformat(),
                    expires_at=(date + timedelta(days=RETENTION)).isoformat())

    _LIST = """
        SELECT s.session_id, s.updated_at, f.id AS first_id, substr(f.content,1,120) title,
          (SELECT max(id) FROM turns WHERE session_id=s.session_id) AS last_turn_id
        FROM sessions s JOIN turns f ON f.id=(
          SELECT min(id) FROM turns WHERE session_id=s.session_id AND role='user'
        )
    """

    def items(self):
        with self.connection() as db:
            return [self.summary(r) for r in db.execute(self._LIST + " ORDER BY s.updated_at DESC, f.id DESC")]

    def read(self, item_id):
        with self.connection() as db:
            # Old v4 review links can name any user turn in the conversation.
            found = db.execute(self._LIST + """ WHERE s.session_id=(
                SELECT session_id FROM turns WHERE id=? AND role='user')""", (item_id,)).fetchone()
            if not found:
                return None
            item = self.summary(found)
            turns = []
            for r in db.execute("SELECT * FROM turns WHERE session_id=? ORDER BY turn_index,id",
                                (item["session_id"],)):
                if r["role"] == "user":
                    turns.append(dict(query=r["content"], answer="", mode=r["mode"] or "AUTO",
                                      telemetry={}, state="interrupted", user_turn_id=r["id"]))
                elif r["role"] == "assistant" and turns:
                    meta = json.loads(r["telemetry_json"] or "{}")
                    prov = json.loads(r["provenance_json"] or "{}")
                    meta["turn_id"] = r["id"]
                    if prov:
                        prov["assistant_turn_id"] = r["id"]
                        meta["final_provenance"] = prov
                    if "textbook298" in prov:
                        turns[-1]["provenance"] = prov
                    turns[-1].update(answer=r["content"], state="complete", telemetry=meta,
                                     symbolic_proof=prov.get("symbolic_proof"),
                                     warnings=meta.get("warnings", []),
                                     as_of=meta.get("as_of", prov.get("as_of")))
            return {**item, "turns": turns}

    def remove(self, sid):
        with self.connection() as db:
            db.execute("DELETE FROM feedback_flywheel WHERE session_id=? OR turn_id IN "
                       "(SELECT id FROM turns WHERE session_id=?)", (sid, sid))
            db.execute("DELETE FROM sessions WHERE session_id=?", (sid,))

    def report(self, turn, message, share):
        with self.connection() as db:
            db.execute("INSERT INTO reports(turn,note,consent,created_at) VALUES(?,?,?,?)",
                       (turn, message, int(share), datetime.now(ZONE).isoformat()))

    def shared(self, slot):
        # Select the exact question and answer only when the author shared this pair.
        with self.connection() as db:
            rows = db.execute("""
                SELECT r.id,r.created_at,r.note message,u.content query,a.content answer,a.provenance_json
                FROM reports r JOIN turns a ON a.id=r.turn AND a.role='assistant'
                JOIN turns u ON u.session_id=a.session_id AND u.turn_index=a.turn_index-1 AND u.role='user'
                WHERE r.consent=1 ORDER BY r.id DESC LIMIT 50""")
            result = []
            for row in rows:
                report = dict(row)
                metadata = json.loads(report.pop("provenance_json") or "{}")
                if metadata.get("textbook298"):
                    report["textbook298"] = metadata["textbook298"]
                report["id"] = row["id"] * 100 + slot
                result.append(report)
            return result

    def metrics(self):
        with self.connection() as db:
            # Return counters only. Never expose telemetry, sessions or answer text.
            return [tuple(row) for row in db.execute("""
                SELECT t.total_ms,t.failed,t.warned,t.evidence_only FROM (
                SELECT coalesce(json_extract(telemetry_json,'$.total_ms'),0) total_ms,
                       CASE WHEN json_extract(telemetry_json,'$.outcome') IN
                            ('error','timeout','model_error','llm_error') OR
                            json_extract(telemetry_json,'$.finish_reason') IN ('error','timeout')
                            THEN 1 ELSE 0 END failed,
                       CASE WHEN json_array_length(telemetry_json,'$.warnings')>0
                            THEN 1 ELSE 0 END warned,
                       CASE WHEN json_extract(telemetry_json,'$.answer_source')='evidence_only'
                            THEN 1 ELSE 0 END evidence_only
                FROM turns WHERE role='assistant'
                ) t""")]


class FeedbackService:
    def __init__(self, repo):
        self.repo = repo

    def submit(self, payload):
        if not isinstance(payload, dict):
            return 422
        cid, index = payload.get("conversation_id"), payload.get("turn_index")
        consent, note = payload.get("share_content"), payload.get("message")
        if (type(cid) is not int or not 0 < cid < 2**63 or type(index) is not int or index < 0
                or type(consent) is not bool or not isinstance(note, str) or not 1 <= len(note.strip()) <= 1500):
            return 422
        data = self.repo.read(cid)
        if not data or len(data["turns"]) <= index:
            return 404
        turn = data["turns"][index]
        if turn["state"] != "complete":
            return 409
        answer_id = turn["telemetry"]["turn_id"]
        for key, want in (("last_turn_id", data["last_turn_id"]), ("turn_id", answer_id)):
            if (consent or key in payload) and (type(payload.get(key)) is not int or payload[key] != want):
                return 409
        self.repo.report(answer_id, note.strip(), consent)
        return 200


class AdminService:
    def __init__(self, corpus_path: Path):
        with closing(sqlite3.connect(corpus_path)) as db:
            self.articles = db.execute("SELECT count(*) FROM articles").fetchone()[0]
            self.textbooks = db.execute("SELECT count(*) FROM textbook_chunks").fetchone()[0]

    def overview(self, accounts, repositories):
        metrics, reports = [], []
        for account in accounts:
            repo = repositories[account["id"]]
            metrics.extend(repo.metrics())
            reports.extend(repo.shared(int(account["id"][5:])))
        latencies = sorted(r[0] for r in metrics)
        stats = dict(requests=len(metrics), errors=sum(r[1] for r in metrics),
                     warnings=sum(r[2] for r in metrics), evidence_only=sum(r[3] for r in metrics),
                     p95_ms=round(latencies[math.ceil(len(latencies) * .95) - 1]) if latencies else 0,
                     articles=self.articles, textbooks=self.textbooks,
                     scope="Các lời giải còn lưu, tính thời gian từ khi máy chủ nhận đề đến khi tạo lời cuối.")
        research = [
            ("Qwen2.5-7B-Instruct-AWQ", "live", "Nhóm phát triển hệ thống VietLaw trên mô hình nền Qwen. Bản này dùng trọng số AWQ, chưa dùng bộ tinh chỉnh."),
            ("Truy xuất căn cứ", "live", "Nhóm kết hợp tìm kiếm toàn văn FTS5 với xếp hạng điều luật, đưa trích đoạn vào ngữ cảnh trả lời."),
            ("Bộ giải hai lượt", "live", "Tách dữ kiện, tính phần chia và đối chiếu tổng trước khi diễn giải. Kết quả số học phụ thuộc dữ kiện đã nhận."),
            ("Kiểm chứng nguồn", "live", "Đối chiếu trích dẫn với kho luật cục bộ và đánh dấu phần cần kiểm tra. Cần xác minh hiệu lực khi áp dụng."),
            ("Tinh chỉnh QLoRA và truy xuất vector", "research", "Các hướng đã nghiên cứu. Thử nghiệm giảm mất mát chưa chứng minh cải thiện lời giải cuối."),
        ]
        experiments = [
            dict(title="QLoRA · Qwen2.5-7B-Instruct · 20 bước", status="research",
                 description="Thử nghiệm trên T4, 80 dòng huấn luyện và 18 dòng kiểm tra. Loss trung bình theo dạng giảm từ 2,0317 xuống 1,3586. Nguồn nội bộ academic/experiment.json."),
            dict(title="Đối chứng 22 ca mở · adapter bước 20",status="research",
                 description="Điểm trung bình bản nền 5,375/10, bản tinh chỉnh 4,216/10. Khoảng bootstrap 95% cho chênh lệch từ −2,398 đến +0,114. Chưa đủ bằng chứng chọn adapter. Nguồn nội bộ academic/README.md."),
        ]
        return dict(accounts=accounts,stats=stats,
                    research=[dict(title=t,status=s,description=d) for t,s,d in research],
                    experiments=experiments, reports=sorted(reports,key=lambda r:r["created_at"],reverse=True))
