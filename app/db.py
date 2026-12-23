import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, date
from pathlib import Path
from typing import Any

import numpy as np

from app.config import (
    DB_PATH,
    DEFAULT_CLUSTER_DISTANCE_THRESHOLD,
    DEFAULT_LLM_API_KEY,
    DEFAULT_LLM_BASE_URL,
    DEFAULT_LLM_MODEL,
    DEFAULT_SPEAKER_MATCH_THRESHOLD,
    SPEAKER_COLORS,
    WHISPER_LANGUAGE,
)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def today_str() -> str:
    return date.today().isoformat()


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex[:12]
    return f"{prefix}{raw}" if prefix else raw


def normalize_embedding(vec: list[float] | np.ndarray) -> list[float]:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm > 1e-8:
        arr = arr / norm
    return arr.tolist()


@contextmanager
def get_conn(db_path: Path = DB_PATH):
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS speakers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                is_enrolled INTEGER NOT NULL DEFAULT 0,
                is_self INTEGER NOT NULL DEFAULT 0,
                color TEXT NOT NULL DEFAULT '#3b82f6',
                embedding TEXT,
                sample_count INTEGER NOT NULL DEFAULT 0,
                sample_audio_path TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS speaker_samples (
                id TEXT PRIMARY KEY,
                speaker_id TEXT NOT NULL REFERENCES speakers(id) ON DELETE CASCADE,
                embedding TEXT NOT NULL,
                audio_path TEXT,
                source_recording_id TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS recordings (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'upload',
                audio_path TEXT,
                duration_sec REAL NOT NULL DEFAULT 0.0,
                status TEXT NOT NULL DEFAULT 'ready',
                language TEXT,
                recorded_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                error_message TEXT
            );

            CREATE TABLE IF NOT EXISTS segments (
                id TEXT PRIMARY KEY,
                recording_id TEXT NOT NULL REFERENCES recordings(id) ON DELETE CASCADE,
                seq_index INTEGER NOT NULL,
                start_sec REAL NOT NULL,
                end_sec REAL NOT NULL,
                text TEXT NOT NULL,
                speaker_id TEXT REFERENCES speakers(id) ON DELETE SET NULL,
                speaker_label TEXT NOT NULL DEFAULT '说话人 1',
                confidence REAL NOT NULL DEFAULT 0.0,
                embedding TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_segments_recording
                ON segments(recording_id, seq_index);

            CREATE TABLE IF NOT EXISTS daily_reports (
                id TEXT PRIMARY KEY,
                report_date TEXT NOT NULL UNIQUE,
                summary TEXT NOT NULL DEFAULT '',
                completed_work_json TEXT NOT NULL DEFAULT '[]',
                key_discussions_json TEXT NOT NULL DEFAULT '[]',
                markdown TEXT NOT NULL DEFAULT '',
                generator_mode TEXT NOT NULL DEFAULT 'local',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS todos (
                id TEXT PRIMARY KEY,
                report_date TEXT NOT NULL,
                recording_id TEXT,
                title TEXT NOT NULL,
                assignee TEXT NOT NULL DEFAULT '我',
                is_mine INTEGER NOT NULL DEFAULT 1,
                priority TEXT NOT NULL DEFAULT 'medium',
                due_hint TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                source_quote TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_todos_date
                ON todos(report_date, status);

            CREATE TABLE IF NOT EXISTS speaker_prototypes (
                id TEXT PRIMARY KEY,
                speaker_id TEXT NOT NULL REFERENCES speakers(id) ON DELETE CASCADE,
                prototype_index INTEGER NOT NULL DEFAULT 0,
                embedding TEXT NOT NULL,
                weight REAL NOT NULL DEFAULT 1.0,
                source TEXT NOT NULL DEFAULT 'manual',
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_prototypes_speaker
                ON speaker_prototypes(speaker_id, prototype_index);

            CREATE TABLE IF NOT EXISTS voiceprint_feedback (
                id TEXT PRIMARY KEY,
                feedback_type TEXT NOT NULL,
                query_embedding TEXT NOT NULL,
                target_speaker_id TEXT,
                wrong_speaker_id TEXT,
                original_score REAL NOT NULL DEFAULT 0.0,
                segment_duration REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )

        # Idempotent schema migrations for existing databases
        spk_cols = {r["name"] for r in conn.execute("PRAGMA table_info(speakers)").fetchall()}
        if "match_threshold" not in spk_cols:
            conn.execute("ALTER TABLE speakers ADD COLUMN match_threshold REAL")
        if "prototype_count" not in spk_cols:
            conn.execute("ALTER TABLE speakers ADD COLUMN prototype_count INTEGER NOT NULL DEFAULT 1")
        if "feedback_count" not in spk_cols:
            conn.execute("ALTER TABLE speakers ADD COLUMN feedback_count INTEGER NOT NULL DEFAULT 0")

        smp_cols = {r["name"] for r in conn.execute("PRAGMA table_info(speaker_samples)").fetchall()}
        if "source" not in smp_cols:
            conn.execute("ALTER TABLE speaker_samples ADD COLUMN source TEXT NOT NULL DEFAULT 'auto'")
        if "duration_sec" not in smp_cols:
            conn.execute("ALTER TABLE speaker_samples ADD COLUMN duration_sec REAL NOT NULL DEFAULT 0.0")

        rec_cols = {r["name"] for r in conn.execute("PRAGMA table_info(recordings)").fetchall()}
        if "summary_json" not in rec_cols:
            conn.execute("ALTER TABLE recordings ADD COLUMN summary_json TEXT")
        if "summary_updated_at" not in rec_cols:
            conn.execute("ALTER TABLE recordings ADD COLUMN summary_updated_at TEXT")
        if "summary_status" not in rec_cols:
            conn.execute("ALTER TABLE recordings ADD COLUMN summary_status TEXT NOT NULL DEFAULT 'idle'")
        if "summary_error" not in rec_cols:
            conn.execute("ALTER TABLE recordings ADD COLUMN summary_error TEXT")
        # Backfill summary_status for recordings that already have summaries
        conn.execute(
            "UPDATE recordings SET summary_status = 'completed' WHERE summary_json IS NOT NULL AND summary_status = 'idle'"
        )
        # Reset stale running/queued jobs after server restart
        conn.execute(
            "UPDATE recordings SET summary_status = CASE WHEN summary_json IS NOT NULL THEN 'completed' ELSE 'idle' END "
            "WHERE summary_status IN ('queued', 'running')"
        )

        todo_cols = {r["name"] for r in conn.execute("PRAGMA table_info(todos)").fetchall()}
        if "item_type" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN item_type TEXT NOT NULL DEFAULT 'todo'")
        if "scheduled_time" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN scheduled_time TEXT NOT NULL DEFAULT ''")
        if "source_recording_title" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN source_recording_title TEXT NOT NULL DEFAULT ''")
        if "source_start_sec" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN source_start_sec REAL")
        if "source_end_sec" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN source_end_sec REAL")
        if "auto_extracted" not in todo_cols:
            conn.execute("ALTER TABLE todos ADD COLUMN auto_extracted INTEGER NOT NULL DEFAULT 0")

        defaults = {
            "speaker_match_threshold": str(DEFAULT_SPEAKER_MATCH_THRESHOLD),
            "cluster_distance_threshold": str(DEFAULT_CLUSTER_DISTANCE_THRESHOLD),
            "enable_audio_enhancement": "true",
            "fusion_weight_primary": "0.62",
            "fusion_weight_secondary": "0.38",
            "llm_base_url": DEFAULT_LLM_BASE_URL,
            "llm_api_key": DEFAULT_LLM_API_KEY,
            "llm_model": DEFAULT_LLM_MODEL,
            "whisper_language": WHISPER_LANGUAGE,
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings (key, value) VALUES (?, ?)",
                (k, v),
            )


def get_settings(db_path: Path = DB_PATH) -> dict[str, str]:
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT key, value FROM app_settings").fetchall()
        return {r["key"]: r["value"] for r in rows}


def update_settings(updates: dict[str, str], db_path: Path = DB_PATH) -> dict[str, str]:
    with get_conn(db_path) as conn:
        for k, v in updates.items():
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, str(v)),
            )
    return get_settings(db_path)


def pick_speaker_color(db_path: Path = DB_PATH) -> str:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM speakers").fetchone()
        idx = int(row["cnt"]) if row else 0
        return SPEAKER_COLORS[idx % len(SPEAKER_COLORS)]


def create_speaker(
    name: str,
    is_enrolled: bool = False,
    is_self: bool = False,
    embedding: list[float] | None = None,
    sample_audio_path: str | None = None,
    source_recording_id: str | None = None,
    color: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    spk_id = new_id("spk_")
    now = now_iso()
    norm_emb = normalize_embedding(embedding) if embedding is not None else None
    emb_json = json.dumps(norm_emb) if norm_emb is not None else None
    chosen_color = color or pick_speaker_color(db_path)

    with get_conn(db_path) as conn:
        if is_self:
            conn.execute("UPDATE speakers SET is_self = 0 WHERE is_self = 1")
        conn.execute(
            """
            INSERT INTO speakers
                (id, name, is_enrolled, is_self, color, embedding, sample_count, sample_audio_path, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                spk_id,
                name,
                1 if is_enrolled else 0,
                1 if is_self else 0,
                chosen_color,
                emb_json,
                1 if norm_emb is not None else 0,
                sample_audio_path,
                now,
                now,
            ),
        )
        if norm_emb is not None:
            conn.execute(
                """
                INSERT INTO speaker_samples (id, speaker_id, embedding, audio_path, source_recording_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (new_id("smp_"), spk_id, emb_json, sample_audio_path, source_recording_id, now),
            )
    return get_speaker(spk_id, db_path)


def get_speaker(speaker_id: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM speakers WHERE id = ?", (speaker_id,)).fetchone()
        return _row_to_speaker(row) if row else None


def _row_to_speaker(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["is_enrolled"] = bool(d["is_enrolled"])
    d["is_self"] = bool(d["is_self"])
    d["has_voiceprint"] = bool(d.get("embedding"))
    d["embedding"] = json.loads(d["embedding"]) if d.get("embedding") else None
    return d


def list_speakers(enrolled_only: bool = False, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        if enrolled_only:
            rows = conn.execute(
                "SELECT * FROM speakers WHERE is_enrolled = 1 ORDER BY is_self DESC, updated_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM speakers ORDER BY is_enrolled DESC, is_self DESC, updated_at DESC"
            ).fetchall()
        return [_row_to_speaker(r) for r in rows]


def recompute_speaker_centroid(speaker_id: str, conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT embedding FROM speaker_samples WHERE speaker_id = ? ORDER BY created_at DESC",
        (speaker_id,),
    ).fetchall()
    vecs = []
    target_dim: int | None = None
    for r in rows:
        if r["embedding"]:
            arr = np.asarray(json.loads(r["embedding"]), dtype=np.float32).reshape(-1)
            if target_dim is None:
                target_dim = arr.shape[0]
            if arr.shape[0] == target_dim:
                vecs.append(arr)
    if not vecs:
        conn.execute(
            "UPDATE speakers SET embedding = NULL, sample_count = 0, updated_at = ? WHERE id = ?",
            (now_iso(), speaker_id),
        )
        return
    mean_vec = np.mean(np.stack(vecs, axis=0), axis=0)
    centroid = normalize_embedding(mean_vec)
    conn.execute(
        "UPDATE speakers SET embedding = ?, sample_count = ?, updated_at = ? WHERE id = ?",
        (json.dumps(centroid), len(vecs), now_iso(), speaker_id),
    )


def list_speakers_with_samples(
    enrolled_only: bool | None = None,
    max_samples_per_speaker: int = 24,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Return global speakers along with their multi-sample voiceprint vectors for KNN matching."""
    with get_conn(db_path) as conn:
        if enrolled_only is True:
            rows = conn.execute(
                "SELECT * FROM speakers WHERE is_enrolled = 1 ORDER BY is_self DESC, updated_at DESC"
            ).fetchall()
        elif enrolled_only is False:
            rows = conn.execute(
                "SELECT * FROM speakers WHERE is_enrolled = 0 ORDER BY updated_at DESC"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM speakers ORDER BY is_enrolled DESC, is_self DESC, updated_at DESC"
            ).fetchall()

        speakers = [_row_to_speaker(r) for r in rows]
        for spk in speakers:
            s_rows = conn.execute(
                "SELECT embedding FROM speaker_samples WHERE speaker_id = ? ORDER BY CASE source WHEN 'manual' THEN 0 ELSE 1 END, created_at DESC LIMIT ?",
                (spk["id"], max_samples_per_speaker),
            ).fetchall()
            spk["samples"] = [json.loads(sr["embedding"]) for sr in s_rows if sr["embedding"]]
            p_rows = conn.execute(
                "SELECT embedding, weight FROM speaker_prototypes WHERE speaker_id = ? ORDER BY prototype_index ASC",
                (spk["id"],),
            ).fetchall()
            spk["prototypes"] = [
                {"embedding": json.loads(pr["embedding"]), "weight": float(pr["weight"])}
                for pr in p_rows
                if pr["embedding"]
            ]
        return speakers


def next_global_unknown_speaker_index(db_path: Path = DB_PATH) -> int:
    """Return next globally unique index N for '说话人 N' across all recordings."""
    import re

    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT name FROM speakers").fetchall()
    max_n = 0
    for r in rows:
        m = re.match(r"^说话人\s*(\d+)$", (r["name"] or "").strip())
        if m:
            max_n = max(max_n, int(m.group(1)))
    return max_n + 1


def merge_speaker_into(
    src_speaker_id: str,
    target_speaker_id: str,
    db_path: Path = DB_PATH,
) -> bool:
    """Globally merge src_speaker_id into target_speaker_id across ALL recordings."""
    if src_speaker_id == target_speaker_id:
        return False
    now = now_iso()
    with get_conn(db_path) as conn:
        src = conn.execute("SELECT * FROM speakers WHERE id = ?", (src_speaker_id,)).fetchone()
        target = conn.execute("SELECT * FROM speakers WHERE id = ?", (target_speaker_id,)).fetchone()
        if not src or not target:
            return False
        conn.execute(
            "UPDATE speaker_samples SET speaker_id = ? WHERE speaker_id = ?",
            (target_speaker_id, src_speaker_id),
        )
        conn.execute(
            "UPDATE segments SET speaker_id = ?, speaker_label = ? WHERE speaker_id = ?",
            (target_speaker_id, target["name"], src_speaker_id),
        )
        if not target["sample_audio_path"] and src["sample_audio_path"]:
            conn.execute(
                "UPDATE speakers SET sample_audio_path = ?, updated_at = ? WHERE id = ?",
                (src["sample_audio_path"], now, target_speaker_id),
            )
        recompute_speaker_centroid(target_speaker_id, conn)
        conn.execute("DELETE FROM speakers WHERE id = ?", (src_speaker_id,))
    return True


def propagate_speaker_globally(
    target_speaker_id: str,
    match_threshold: float | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """
    After identifying/updating a speaker, automatically scan ALL historical unidentified
    speakers & segments across ALL recordings using KNN and link matching ones.
    """
    from app.speaker_engine import speaker_engine

    settings = get_settings(db_path)
    threshold = match_threshold if match_threshold is not None else float(settings.get("speaker_match_threshold", "0.56"))

    all_enrolled = list_speakers_with_samples(enrolled_only=True, db_path=db_path)
    target_list = [s for s in all_enrolled if s["id"] == target_speaker_id]
    if not target_list:
        return {"auto_merged_speakers": 0, "auto_updated_segments": 0}
    target = target_list[0]

    unknowns = list_speakers_with_samples(enrolled_only=False, db_path=db_path)
    merged_speakers = 0
    for unk in unknowns:
        if unk["id"] == target_speaker_id or not unk.get("embedding"):
            continue
        matched, _score = speaker_engine.match_speaker_knn(
            unk["embedding"], target_list, threshold=threshold, top_k=5
        )
        if matched is not None:
            if merge_speaker_into(unk["id"], target_speaker_id, db_path=db_path):
                merged_speakers += 1

    # Also check individual unidentified segments across all recordings
    updated_segments = 0
    with get_conn(db_path) as conn:
        seg_rows = conn.execute(
            """
            SELECT s.id, s.embedding
            FROM segments s
            LEFT JOIN speakers sp ON s.speaker_id = sp.id
            WHERE (sp.is_enrolled IS NULL OR sp.is_enrolled = 0)
              AND s.embedding IS NOT NULL
            """
        ).fetchall()
        for sr in seg_rows:
            emb = json.loads(sr["embedding"])
            matched, score = speaker_engine.match_speaker_knn(
                emb, target_list, threshold=threshold, top_k=5
            )
            if matched is not None:
                conn.execute(
                    "UPDATE segments SET speaker_id = ?, speaker_label = ?, confidence = ? WHERE id = ?",
                    (target_speaker_id, target["name"], score, sr["id"]),
                )
                updated_segments += 1

    return {
        "auto_merged_speakers": merged_speakers,
        "auto_updated_segments": updated_segments,
    }


def upgrade_legacy_embeddings(db_path: Path = DB_PATH) -> int:
    """
    Re-extract 704-dim dual-model voiceprints (with GTCRN denoising + enhancement)
    for any historical segments/speakers whose stored embedding is missing or has legacy dimension.
    """
    from app.audio_enhance import audio_enhancer
    from app.audio_utils import load_audio_16k
    from app.speaker_engine import speaker_engine

    speaker_engine._load()
    expected_dim = 704 if speaker_engine._secondary_ext is not None else 512

    upgraded_segs = 0
    touched_speakers: set[str] = set()

    with get_conn(db_path) as conn:
        recs = conn.execute("SELECT id, audio_path FROM recordings WHERE audio_path IS NOT NULL").fetchall()

    for rec in recs:
        wav_path = Path(rec["audio_path"])
        if not wav_path.exists():
            continue

        with get_conn(db_path) as conn:
            segs = conn.execute(
                "SELECT id, start_sec, end_sec, speaker_id, embedding FROM segments WHERE recording_id = ?",
                (rec["id"],),
            ).fetchall()

        need_upgrade = []
        for s in segs:
            if not s["embedding"]:
                need_upgrade.append(s)
            else:
                try:
                    dim = len(json.loads(s["embedding"]))
                    if dim != expected_dim:
                        need_upgrade.append(s)
                except Exception:
                    need_upgrade.append(s)

        if not need_upgrade:
            continue

        audio, sr = load_audio_16k(wav_path)
        enhanced = audio_enhancer.enhance(audio, sr=sr)

        with get_conn(db_path) as conn:
            for s in need_upgrade:
                s_i = max(0, int(float(s["start_sec"]) * sr))
                e_i = min(len(enhanced), int(float(s["end_sec"]) * sr))
                clip = enhanced[s_i:e_i]
                emb = speaker_engine.extract_embedding(clip, sr=sr)
                if emb is not None:
                    norm_emb = normalize_embedding(emb)
                    conn.execute(
                        "UPDATE segments SET embedding = ? WHERE id = ?",
                        (json.dumps(norm_emb), s["id"]),
                    )
                    upgraded_segs += 1
                    if s["speaker_id"]:
                        touched_speakers.add(s["speaker_id"])

    # Rebuild speaker_samples & centroids for all touched speakers (or any speaker with legacy dim)
    with get_conn(db_path) as conn:
        all_spks = conn.execute("SELECT id, embedding FROM speakers").fetchall()
        for sp in all_spks:
            if sp["embedding"]:
                try:
                    if len(json.loads(sp["embedding"])) != expected_dim:
                        touched_speakers.add(sp["id"])
                except Exception:
                    touched_speakers.add(sp["id"])

        for spk_id in touched_speakers:
            seg_rows = conn.execute(
                "SELECT embedding, recording_id FROM segments WHERE speaker_id = ? AND embedding IS NOT NULL ORDER BY (end_sec - start_sec) DESC LIMIT 20",
                (spk_id,),
            ).fetchall()
            valid_embs = []
            for sr_row in seg_rows:
                vec = json.loads(sr_row["embedding"])
                if len(vec) == expected_dim:
                    valid_embs.append((vec, sr_row["recording_id"]))
            if valid_embs:
                conn.execute("DELETE FROM speaker_samples WHERE speaker_id = ?", (spk_id,))
                now = now_iso()
                for vec, rec_id in valid_embs:
                    conn.execute(
                        "INSERT INTO speaker_samples (id, speaker_id, embedding, audio_path, source_recording_id, created_at) VALUES (?, ?, ?, NULL, ?, ?)",
                        (new_id("smp_"), spk_id, json.dumps(vec), rec_id, now),
                    )
                recompute_speaker_centroid(spk_id, conn)

    return upgraded_segs


def smooth_and_merge_recording_segments(
    recording_id: str,
    max_temporal_gap: float = 2.5,
    max_merge_gap: float = 1.8,
    max_merged_duration: float = 15.0,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """
    Time-proximity speaker smoothing & adjacent turn aggregation for a recording:
    1. Sandwich smoothing: short unidentified/low-confidence segment (<2.5s) between two
       segments of the same speaker (gaps <= 2.5s) inherits that speaker.
    2. Temporal-proximity continuity: when gap between adjacent segments <= 2.5s, apply
       time-decayed continuity bonus (+0.12 * (1 - gap/3.0)) to merge stray unknown/short
       fragments into the preceding speaker.
    3. Adjacent turn merging: consecutive segments of the SAME speaker with gap <= 1.8s
       and combined duration <= 15s are merged into one coherent subtitle block.
    """
    from app.speaker_engine import cosine_similarity

    settings = get_settings(db_path)
    base_thresh = float(settings.get("speaker_match_threshold", "0.48"))

    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT s.*, COALESCE(sp.is_enrolled, 0) AS spk_enrolled, COALESCE(sp.name, s.speaker_label) AS spk_name
            FROM segments s
            LEFT JOIN speakers sp ON s.speaker_id = sp.id
            WHERE s.recording_id = ?
            ORDER BY s.seq_index ASC, s.start_sec ASC
            """,
            (recording_id,),
        ).fetchall()
        if len(rows) < 2:
            return {"smoothed": 0, "merged": 0}

        segs: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["emb_arr"] = (
                np.asarray(json.loads(d["embedding"]), dtype=np.float32).reshape(-1)
                if d.get("embedding")
                else None
            )
            d["dur"] = max(0.0, float(d["end_sec"]) - float(d["start_sec"]))
            segs.append(d)

        smoothed = 0

        # Pass 1: Sandwich smoothing (A - short unknown B - A -> A - A - A)
        for i in range(1, len(segs) - 1):
            cur = segs[i]
            prev_s = segs[i - 1]
            next_s = segs[i + 1]
            if cur["speaker_id"] == prev_s["speaker_id"]:
                continue
            if prev_s["speaker_id"] and prev_s["speaker_id"] == next_s["speaker_id"]:
                gap_prev = float(cur["start_sec"]) - float(prev_s["end_sec"])
                gap_next = float(next_s["start_sec"]) - float(cur["end_sec"])
                is_weak_unknown = (not bool(cur["spk_enrolled"])) or float(cur["confidence"] or 0.0) < base_thresh
                if gap_prev <= max_temporal_gap and gap_next <= max_temporal_gap and cur["dur"] <= 2.8 and is_weak_unknown:
                    cur["speaker_id"] = prev_s["speaker_id"]
                    cur["speaker_label"] = prev_s["spk_name"]
                    cur["spk_name"] = prev_s["spk_name"]
                    cur["spk_enrolled"] = prev_s["spk_enrolled"]
                    smoothed += 1

        # Pass 2: Forward & backward temporal-proximity affinity smoothing
        for i in range(1, len(segs)):
            cur = segs[i]
            prev_s = segs[i - 1]
            if not prev_s["speaker_id"] or cur["speaker_id"] == prev_s["speaker_id"]:
                continue
            gap = float(cur["start_sec"]) - float(prev_s["end_sec"])
            if gap > max_temporal_gap:
                continue
            # Only absorb unidentified or low-confidence fragments
            if bool(cur["spk_enrolled"]) and float(cur["confidence"] or 0.0) >= base_thresh + 0.06:
                continue

            bonus = 0.14 * max(0.0, 1.0 - max(0.0, gap) / 3.0)
            sim = 0.0
            if cur["emb_arr"] is not None and prev_s["emb_arr"] is not None:
                sim = cosine_similarity(cur["emb_arr"], prev_s["emb_arr"])

            # Short utterances (<1.6s) have noisy embeddings -> more permissive with close gap
            short_ok = cur["dur"] <= 1.6 and gap <= 1.5 and (sim >= 0.24 or cur["emb_arr"] is None)
            affinity_ok = (sim + bonus) >= (base_thresh - 0.04) and sim >= 0.28
            if short_ok or affinity_ok:
                cur["speaker_id"] = prev_s["speaker_id"]
                cur["speaker_label"] = prev_s["spk_name"]
                cur["spk_name"] = prev_s["spk_name"]
                cur["spk_enrolled"] = prev_s["spk_enrolled"]
                cur["confidence"] = max(float(cur["confidence"] or 0.0), round(sim, 4))
                smoothed += 1

        # Pass 3: Merge consecutive segments of the SAME speaker when time gap is small
        merged_list: list[dict[str, Any]] = []
        merged_count = 0
        for seg in segs:
            if not merged_list:
                merged_list.append(seg)
                continue
            prev_m = merged_list[-1]
            gap = float(seg["start_sec"]) - float(prev_m["end_sec"])
            combined_dur = float(seg["end_sec"]) - float(prev_m["start_sec"])
            if (
                prev_m["speaker_id"] == seg["speaker_id"]
                and gap <= max_merge_gap
                and combined_dur <= max_merged_duration
            ):
                # Join Chinese/English text cleanly
                t1 = (prev_m["text"] or "").strip()
                t2 = (seg["text"] or "").strip()
                if t1 and t2:
                    sep = "" if (t1[-1] in "。！？，、；：.,!?;:" or ord(t1[-1]) > 127) else " "
                    prev_m["text"] = f"{t1}{sep}{t2}"
                elif t2:
                    prev_m["text"] = t2
                prev_m["end_sec"] = max(float(prev_m["end_sec"]), float(seg["end_sec"]))
                prev_m["confidence"] = max(float(prev_m["confidence"] or 0.0), float(seg["confidence"] or 0.0))
                # Duration-weighted embedding average
                if prev_m["emb_arr"] is not None and seg["emb_arr"] is not None and prev_m["emb_arr"].shape == seg["emb_arr"].shape:
                    w1 = max(0.3, prev_m["dur"])
                    w2 = max(0.3, seg["dur"])
                    comb = prev_m["emb_arr"] * w1 + seg["emb_arr"] * w2
                    n = float(np.linalg.norm(comb))
                    if n > 1e-8:
                        prev_m["emb_arr"] = comb / n
                        prev_m["embedding"] = json.dumps(prev_m["emb_arr"].tolist())
                elif prev_m["emb_arr"] is None and seg["emb_arr"] is not None:
                    prev_m["emb_arr"] = seg["emb_arr"]
                    prev_m["embedding"] = seg["embedding"]
                prev_m["dur"] = max(0.0, float(prev_m["end_sec"]) - float(prev_m["start_sec"]))
                merged_count += 1
            else:
                merged_list.append(seg)

        if smoothed == 0 and merged_count == 0:
            return {"smoothed": 0, "merged": 0}

        # Atomically replace segments for this recording with clean sequential seq_index
        conn.execute("DELETE FROM segments WHERE recording_id = ?", (recording_id,))
        for new_idx, item in enumerate(merged_list, start=1):
            conn.execute(
                """
                INSERT INTO segments
                    (id, recording_id, seq_index, start_sec, end_sec, text, speaker_id, speaker_label, confidence, embedding)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["id"],
                    recording_id,
                    new_idx,
                    float(item["start_sec"]),
                    float(item["end_sec"]),
                    (item["text"] or "").strip(),
                    item["speaker_id"],
                    item["spk_name"],
                    float(item["confidence"] or 0.0),
                    item["embedding"],
                ),
            )

    return {"smoothed": smoothed, "merged": merged_count}


def global_relink_all_speakers(
    match_threshold: float | None = None,
    cluster_distance_threshold: float | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, int]:
    """
    Global cross-recording speaker linking & re-clustering:
    0. Merge duplicate enrolled speakers sharing the exact same name.
    1. Upgrade any legacy-dimension historical embeddings to 704-dim (with GTCRN denoising).
    2. Match all unidentified speakers & segments against enrolled speakers via Top-K KNN and merge.
    3. Cluster remaining unidentified speakers across ALL recordings via AgglomerativeClustering.
    4. Remove orphaned temporary speakers with 0 segments.
    """
    from app.speaker_engine import speaker_engine

    settings = get_settings(db_path)
    m_thresh = match_threshold if match_threshold is not None else float(settings.get("speaker_match_threshold", "0.56"))
    c_thresh = cluster_distance_threshold if cluster_distance_threshold is not None else float(settings.get("cluster_distance_threshold", "0.46"))

    # Step 0: Merge enrolled speakers with identical names (e.g. duplicate entries)
    merged_same_name = 0
    with get_conn(db_path) as conn:
        enr_rows = conn.execute(
            "SELECT id, name, is_self, sample_count, created_at FROM speakers WHERE is_enrolled = 1 ORDER BY is_self DESC, sample_count DESC, created_at ASC"
        ).fetchall()
    by_name: dict[str, list[sqlite3.Row]] = {}
    for r in enr_rows:
        by_name.setdefault(r["name"].strip(), []).append(r)
    for _name, group in by_name.items():
        if len(group) > 1:
            canonical_id = group[0]["id"]
            for dup in group[1:]:
                if merge_speaker_into(dup["id"], canonical_id, db_path=db_path):
                    merged_same_name += 1

    # Step 1: Upgrade legacy embeddings from saved WAVs to 704-dim
    upgraded_embeddings = upgrade_legacy_embeddings(db_path=db_path)

    enrolled = list_speakers_with_samples(enrolled_only=True, db_path=db_path)
    unknowns = list_speakers_with_samples(enrolled_only=False, db_path=db_path)

    # Step 2: Match unidentified speakers against enrolled speakers via Top-K KNN
    matched_to_enrolled = 0
    remaining_unknowns: list[dict[str, Any]] = []
    for unk in unknowns:
        if enrolled and unk.get("embedding"):
            m_spk, _score = speaker_engine.match_speaker_knn(
                unk["embedding"], enrolled, threshold=m_thresh, top_k=5
            )
            if m_spk is not None:
                if merge_speaker_into(unk["id"], m_spk["id"], db_path=db_path):
                    matched_to_enrolled += 1
                    continue
        remaining_unknowns.append(unk)

    enrolled = list_speakers_with_samples(enrolled_only=True, db_path=db_path)

    # Step 3: Cluster remaining unknowns across all recordings
    merged_unknown_clusters = 0
    by_dim: dict[int, list[dict[str, Any]]] = {}
    for unk in remaining_unknowns:
        if unk.get("embedding"):
            d = len(unk["embedding"])
            by_dim.setdefault(d, []).append(unk)

    for _dim, group in by_dim.items():
        if len(group) < 2:
            continue
        embs = [u["embedding"] for u in group]
        labels = speaker_engine.cluster_unknown_embeddings(embs, distance_threshold=c_thresh)
        clusters: dict[int, list[dict[str, Any]]] = {}
        for u, lbl in zip(group, labels):
            clusters.setdefault(lbl, []).append(u)
        for _lbl, members in clusters.items():
            if len(members) <= 1:
                continue
            members.sort(key=lambda x: (-int(x.get("sample_count", 0)), x.get("created_at", "")))
            canonical = members[0]
            for dup in members[1:]:
                if merge_speaker_into(dup["id"], canonical["id"], db_path=db_path):
                    merged_unknown_clusters += 1

    # Step 4: Re-evaluate individual unidentified segments against enrolled speakers
    updated_segments = 0
    if enrolled:
        with get_conn(db_path) as conn:
            seg_rows = conn.execute(
                """
                SELECT s.id, s.embedding
                FROM segments s
                LEFT JOIN speakers sp ON s.speaker_id = sp.id
                WHERE (sp.is_enrolled IS NULL OR sp.is_enrolled = 0)
                  AND s.embedding IS NOT NULL
                """
            ).fetchall()
            for sr in seg_rows:
                emb = json.loads(sr["embedding"])
                m_spk, score = speaker_engine.match_speaker_knn(
                    emb, enrolled, threshold=m_thresh, top_k=5
                )
                if m_spk is not None:
                    conn.execute(
                        "UPDATE segments SET speaker_id = ?, speaker_label = ?, confidence = ? WHERE id = ?",
                        (m_spk["id"], m_spk["name"], score, sr["id"]),
                    )
                    updated_segments += 1

    # Step 4.5: Run time-proximity smoothing & adjacent same-speaker merging across all recordings
    total_smoothed = 0
    total_merged_segs = 0
    with get_conn(db_path) as conn:
        rec_ids = [r["id"] for r in conn.execute("SELECT id FROM recordings").fetchall()]
    for rid in rec_ids:
        res_sm = smooth_and_merge_recording_segments(rid, db_path=db_path)
        total_smoothed += res_sm["smoothed"]
        total_merged_segs += res_sm["merged"]

    # Step 5: Delete orphaned unidentified speakers with 0 segments & cleanly re-number remaining unknowns
    with get_conn(db_path) as conn:
        conn.execute(
            """
            DELETE FROM speakers
            WHERE is_enrolled = 0
              AND id NOT IN (SELECT DISTINCT speaker_id FROM segments WHERE speaker_id IS NOT NULL)
            """
        )
        rem_unks = conn.execute(
            "SELECT id FROM speakers WHERE is_enrolled = 0 ORDER BY sample_count DESC, created_at ASC"
        ).fetchall()
        for idx, row in enumerate(rem_unks, start=1):
            clean_name = f"说话人 {idx}"
            conn.execute("UPDATE speakers SET name = ? WHERE id = ?", (clean_name, row["id"]))
            conn.execute("UPDATE segments SET speaker_label = ? WHERE speaker_id = ?", (clean_name, row["id"]))

    return {
        "merged_same_name": merged_same_name,
        "upgraded_embeddings": upgraded_embeddings,
        "matched_to_enrolled": matched_to_enrolled,
        "merged_unknown_clusters": merged_unknown_clusters,
        "updated_segments": updated_segments,
        "temporal_smoothed": total_smoothed,
        "merged_adjacent_segments": total_merged_segs,
    }


def add_speaker_samples(
    speaker_id: str,
    embeddings: list[list[float]],
    audio_path: str | None = None,
    source_recording_id: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    if not embeddings:
        return get_speaker(speaker_id, db_path)
    now = now_iso()
    with get_conn(db_path) as conn:
        for emb in embeddings:
            norm_emb = normalize_embedding(emb)
            conn.execute(
                """
                INSERT INTO speaker_samples (id, speaker_id, embedding, audio_path, source_recording_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (new_id("smp_"), speaker_id, json.dumps(norm_emb), audio_path, source_recording_id, now),
            )
        if audio_path:
            conn.execute(
                "UPDATE speakers SET sample_audio_path = COALESCE(sample_audio_path, ?), updated_at = ? WHERE id = ?",
                (audio_path, now, speaker_id),
            )
        recompute_speaker_centroid(speaker_id, conn)
    return get_speaker(speaker_id, db_path)


def identify_or_rename_speaker(
    speaker_id: str,
    new_name: str,
    is_self: bool | None = None,
    merge_into_speaker_id: str | None = None,
    recording_id: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """
    Enroll/rename a speaker (e.g., '说话人 1' -> '张三' or '我'),
    or merge it into an existing enrolled speaker with self-learning:
    - Logs Must-Link feedback & original miss score
    - Updates multi-prototype sub-centroids (quality-gated, non-diluting)
    - Adapts per-speaker match threshold with impostor safety guard
    """
    from app import self_learning
    from app.speaker_engine import speaker_engine

    now = now_iso()
    learned_info: dict[str, Any] = {}
    did_merge = False
    merge_embs_with_dur: list[tuple[list[float], float]] = []
    miss_scores: list[float] = []

    with get_conn(db_path) as conn:
        src = conn.execute("SELECT * FROM speakers WHERE id = ?", (speaker_id,)).fetchone()
        if not src:
            raise ValueError(f"Speaker not found: {speaker_id}")

        if recording_id:
            seg_rows = conn.execute(
                "SELECT embedding, (end_sec - start_sec) AS dur FROM segments WHERE speaker_id = ? AND recording_id = ? AND embedding IS NOT NULL",
                (speaker_id, recording_id),
            ).fetchall()
        else:
            seg_rows = conn.execute(
                "SELECT embedding, (end_sec - start_sec) AS dur FROM segments WHERE speaker_id = ? AND embedding IS NOT NULL",
                (speaker_id,),
            ).fetchall()
        seg_embs_dur = [(json.loads(r["embedding"]), float(r["dur"] or 0.0)) for r in seg_rows if r["embedding"]]
        seg_embs = [e for e, _ in seg_embs_dur]

        # Auto-merge if user enters the exact name of an already-enrolled speaker
        if not merge_into_speaker_id and new_name.strip():
            same_name = conn.execute(
                "SELECT id FROM speakers WHERE name = ? AND is_enrolled = 1 AND id != ? ORDER BY sample_count DESC, created_at ASC LIMIT 1",
                (new_name.strip(), speaker_id),
            ).fetchone()
            if same_name:
                merge_into_speaker_id = same_name["id"]

        if merge_into_speaker_id and merge_into_speaker_id != speaker_id:
            target = conn.execute(
                "SELECT * FROM speakers WHERE id = ?", (merge_into_speaker_id,)
            ).fetchone()
            if not target:
                raise ValueError(f"Target speaker not found: {merge_into_speaker_id}")

            did_merge = True
            merge_embs_with_dur = seg_embs_dur

            # Compute pre-merge similarity score(s) against target for threshold adaptation
            target_profiles = [
                s for s in list_speakers_with_samples(enrolled_only=None, db_path=db_path)
                if s["id"] == merge_into_speaker_id
            ]
            if target_profiles:
                t_prof = target_profiles[0]
                for emb_vec, dur in seg_embs_dur:
                    if dur >= self_learning.MIN_QUALITY_DURATION_SEC or not seg_embs_dur:
                        sc = speaker_engine.score_speaker(np.asarray(emb_vec, dtype=np.float32), t_prof)
                        if sc is not None:
                            miss_scores.append(sc)
                if not miss_scores and src["embedding"]:
                    sc = speaker_engine.score_speaker(
                        np.asarray(json.loads(src["embedding"]), dtype=np.float32), t_prof
                    )
                    if sc is not None:
                        miss_scores.append(sc)

            # Move samples from source speaker into target speaker (mark as manual-confirmed)
            conn.execute(
                "UPDATE speaker_samples SET speaker_id = ?, source = 'manual' WHERE speaker_id = ?",
                (merge_into_speaker_id, speaker_id),
            )
            for emb, dur in seg_embs_dur[:12]:
                conn.execute(
                    """
                    INSERT INTO speaker_samples (id, speaker_id, embedding, audio_path, source_recording_id, source, duration_sec, created_at)
                    VALUES (?, ?, ?, ?, ?, 'manual', ?, ?)
                    """,
                    (
                        new_id("smp_"),
                        merge_into_speaker_id,
                        json.dumps(normalize_embedding(emb)),
                        src["sample_audio_path"],
                        recording_id,
                        dur,
                        now,
                    ),
                )

            if recording_id:
                conn.execute(
                    "UPDATE segments SET speaker_id = ?, speaker_label = ? WHERE speaker_id = ? AND recording_id = ?",
                    (merge_into_speaker_id, target["name"], speaker_id, recording_id),
                )
            else:
                conn.execute(
                    "UPDATE segments SET speaker_id = ?, speaker_label = ? WHERE speaker_id = ?",
                    (merge_into_speaker_id, target["name"], speaker_id),
                )

            conn.execute(
                "UPDATE speakers SET is_enrolled = 1, updated_at = ? WHERE id = ?",
                (now, merge_into_speaker_id),
            )
            if is_self is True:
                conn.execute("UPDATE speakers SET is_self = 0 WHERE is_self = 1")
                conn.execute("UPDATE speakers SET is_self = 1 WHERE id = ?", (merge_into_speaker_id,))

            recompute_speaker_centroid(merge_into_speaker_id, conn)

            rem = conn.execute(
                "SELECT COUNT(*) AS cnt FROM segments WHERE speaker_id = ?", (speaker_id,)
            ).fetchone()
            if rem and int(rem["cnt"]) == 0 and not bool(src["is_enrolled"]):
                conn.execute("DELETE FROM speakers WHERE id = ?", (speaker_id,))

            final_id = merge_into_speaker_id
        else:
            if is_self is True:
                conn.execute("UPDATE speakers SET is_self = 0 WHERE is_self = 1")
            new_is_self = (1 if is_self else 0) if is_self is not None else int(src["is_self"])
            conn.execute(
                """
                UPDATE speakers
                SET name = ?, is_enrolled = 1, is_self = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_name.strip(), new_is_self, now, speaker_id),
            )
            conn.execute(
                "UPDATE segments SET speaker_label = ? WHERE speaker_id = ?",
                (new_name.strip(), speaker_id),
            )
            conn.execute(
                "UPDATE speaker_samples SET source = 'manual' WHERE speaker_id = ?",
                (speaker_id,),
            )
            existing_cnt = conn.execute(
                "SELECT COUNT(*) AS cnt FROM speaker_samples WHERE speaker_id = ?", (speaker_id,)
            ).fetchone()["cnt"]
            if existing_cnt == 0 and seg_embs_dur:
                for emb, dur in seg_embs_dur[:12]:
                    conn.execute(
                        """
                        INSERT INTO speaker_samples (id, speaker_id, embedding, audio_path, source_recording_id, source, duration_sec, created_at)
                        VALUES (?, ?, ?, ?, ?, 'manual', ?, ?)
                        """,
                        (
                            new_id("smp_"),
                            speaker_id,
                            json.dumps(normalize_embedding(emb)),
                            src["sample_audio_path"],
                            recording_id,
                            dur,
                            now,
                        ),
                    )
                recompute_speaker_centroid(speaker_id, conn)
            merge_embs_with_dur = seg_embs_dur
            final_id = speaker_id

    # Run self-learning updates outside the initial write transaction
    proto_cnt = self_learning.update_speaker_prototypes(
        final_id, incoming_embeddings=merge_embs_with_dur or None, db_path=db_path
    )
    learned_info["prototype_count"] = proto_cnt

    if did_merge and miss_scores:
        obs = float(np.median(miss_scores))
        if merge_embs_with_dur:
            self_learning.record_feedback(
                feedback_type="must_link",
                query_embedding=merge_embs_with_dur[0][0],
                target_speaker_id=final_id,
                wrong_speaker_id=None,
                original_score=obs,
                segment_duration=merge_embs_with_dur[0][1],
                db_path=db_path,
            )
        new_tau = self_learning.adapt_speaker_threshold(
            final_id, feedback_type="must_link", observed_score=obs, db_path=db_path
        )
        learned_info["adapted_threshold"] = new_tau
        learned_info["observed_miss_score"] = round(obs, 4)

    cal = self_learning.calibrate_dual_model_weights(db_path=db_path)
    if cal:
        learned_info["calibrated_weights"] = cal

    spk_out = get_speaker(final_id, db_path)
    if spk_out is not None:
        spk_out["self_learning"] = learned_info
    return spk_out


def delete_speaker(speaker_id: str, db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM speakers WHERE id = ?", (speaker_id,))


def create_recording(
    title: str,
    source_type: str = "upload",
    audio_path: str | None = None,
    duration_sec: float = 0.0,
    status: str = "processing",
    recorded_date: str | None = None,
    recording_id: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    rec_id = recording_id or new_id("rec_")
    now = now_iso()
    rec_date = recorded_date or today_str()
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO recordings
                (id, title, source_type, audio_path, duration_sec, status, language, recorded_date, created_at, error_message)
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, NULL)
            """,
            (rec_id, title, source_type, audio_path, duration_sec, status, rec_date, now),
        )
    return get_recording(rec_id, include_segments=False, db_path=db_path)


def update_recording(
    recording_id: str,
    *,
    title: str | None = None,
    audio_path: str | None = None,
    duration_sec: float | None = None,
    status: str | None = None,
    language: str | None = None,
    error_message: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    fields = []
    values: list[Any] = []
    if title is not None:
        fields.append("title = ?")
        values.append(title)
    if audio_path is not None:
        fields.append("audio_path = ?")
        values.append(audio_path)
    if duration_sec is not None:
        fields.append("duration_sec = ?")
        values.append(duration_sec)
    if status is not None:
        fields.append("status = ?")
        values.append(status)
    if language is not None:
        fields.append("language = ?")
        values.append(language)
    if error_message is not None:
        fields.append("error_message = ?")
        values.append(error_message)
    if not fields:
        return get_recording(recording_id, include_segments=False, db_path=db_path)
    values.append(recording_id)
    with get_conn(db_path) as conn:
        conn.execute(f"UPDATE recordings SET {', '.join(fields)} WHERE id = ?", values)
    return get_recording(recording_id, include_segments=False, db_path=db_path)


def add_segment(
    recording_id: str,
    seq_index: int,
    start_sec: float,
    end_sec: float,
    text: str,
    speaker_id: str | None,
    speaker_label: str,
    confidence: float = 0.0,
    embedding: list[float] | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    seg_id = new_id("seg_")
    emb_json = json.dumps(normalize_embedding(embedding)) if embedding is not None else None
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO segments
                (id, recording_id, seq_index, start_sec, end_sec, text, speaker_id, speaker_label, confidence, embedding)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                seg_id,
                recording_id,
                seq_index,
                float(start_sec),
                float(end_sec),
                text.strip(),
                speaker_id,
                speaker_label,
                float(confidence),
                emb_json,
            ),
        )
    return {
        "id": seg_id,
        "recording_id": recording_id,
        "seq_index": seq_index,
        "start_sec": float(start_sec),
        "end_sec": float(end_sec),
        "text": text.strip(),
        "speaker_id": speaker_id,
        "speaker_name": speaker_label,
        "confidence": float(confidence),
    }


def update_segment_speaker(
    segment_id: str,
    speaker_id: str,
    enroll_sample: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    from app import self_learning
    from app.speaker_engine import speaker_engine

    old_spk_id: str | None = None
    old_spk_enrolled = False
    seg_emb: list[float] | None = None
    seg_dur = 0.0
    old_score = 0.0
    new_score = 0.0

    with get_conn(db_path) as conn:
        seg = conn.execute("SELECT * FROM segments WHERE id = ?", (segment_id,)).fetchone()
        spk = conn.execute("SELECT * FROM speakers WHERE id = ?", (speaker_id,)).fetchone()
        if not seg or not spk:
            raise ValueError("Segment or speaker not found")

        old_spk_id = seg["speaker_id"]
        seg_dur = float(seg["end_sec"] - seg["start_sec"])
        if seg["embedding"]:
            seg_emb = json.loads(seg["embedding"])
        if old_spk_id and old_spk_id != speaker_id:
            old_row = conn.execute("SELECT is_enrolled FROM speakers WHERE id = ?", (old_spk_id,)).fetchone()
            old_spk_enrolled = bool(old_row and old_row["is_enrolled"])

        # Measure pre-correction scores for adaptive threshold learning
        if seg_emb is not None:
            profiles = list_speakers_with_samples(enrolled_only=None, db_path=db_path)
            q_arr = np.asarray(seg_emb, dtype=np.float32)
            for p in profiles:
                if p["id"] == old_spk_id:
                    old_score = speaker_engine.score_speaker(q_arr, p) or float(seg["confidence"] or 0.0)
                elif p["id"] == speaker_id:
                    new_score = speaker_engine.score_speaker(q_arr, p) or 0.0

        conn.execute(
            "UPDATE segments SET speaker_id = ?, speaker_label = ? WHERE id = ?",
            (speaker_id, spk["name"], segment_id),
        )
        if enroll_sample and seg["embedding"]:
            conn.execute(
                """
                INSERT INTO speaker_samples (id, speaker_id, embedding, audio_path, source_recording_id, source, duration_sec, created_at)
                VALUES (?, ?, ?, ?, ?, 'manual', ?, ?)
                """,
                (new_id("smp_"), speaker_id, seg["embedding"], None, seg["recording_id"], seg_dur, now_iso()),
            )
            recompute_speaker_centroid(speaker_id, conn)
        row = conn.execute(
            """
            SELECT s.*, COALESCE(sp.name, s.speaker_label) AS speaker_name,
                   COALESCE(sp.color, '#3b82f6') AS speaker_color,
                   COALESCE(sp.is_enrolled, 0) AS speaker_is_enrolled,
                   COALESCE(sp.is_self, 0) AS speaker_is_self
            FROM segments s
            LEFT JOIN speakers sp ON s.speaker_id = sp.id
            WHERE s.id = ?
            """,
            (segment_id,),
        ).fetchone()
        result = _row_to_segment(row)

    # Trigger self-learning feedback for both must_link (target) and cannot_link (wrong speaker)
    if seg_emb is not None and old_spk_id != speaker_id:
        self_learning.update_speaker_prototypes(speaker_id, [(seg_emb, seg_dur)], db_path=db_path)
        self_learning.record_feedback("must_link", seg_emb, speaker_id, old_spk_id, new_score, seg_dur, db_path=db_path)
        if new_score > 0.05:
            self_learning.adapt_speaker_threshold(speaker_id, "must_link", new_score, db_path=db_path)
        if old_spk_id and old_spk_enrolled and old_score > 0.05:
            self_learning.record_feedback("cannot_link", seg_emb, speaker_id, old_spk_id, old_score, seg_dur, db_path=db_path)
            self_learning.adapt_speaker_threshold(old_spk_id, "cannot_link", old_score, db_path=db_path)
        self_learning.calibrate_dual_model_weights(db_path=db_path)

    return result


def _row_to_segment(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d.pop("embedding", None)
    d["speaker_is_enrolled"] = bool(d.get("speaker_is_enrolled", 0))
    d["speaker_is_self"] = bool(d.get("speaker_is_self", 0))
    return d


def get_recording_segments(recording_id: str, db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT s.*, COALESCE(sp.name, s.speaker_label) AS speaker_name,
                   COALESCE(sp.color, '#3b82f6') AS speaker_color,
                   COALESCE(sp.is_enrolled, 0) AS speaker_is_enrolled,
                   COALESCE(sp.is_self, 0) AS speaker_is_self
            FROM segments s
            LEFT JOIN speakers sp ON s.speaker_id = sp.id
            WHERE s.recording_id = ?
            ORDER BY s.seq_index ASC, s.start_sec ASC
            """,
            (recording_id,),
        ).fetchall()
        return [_row_to_segment(r) for r in rows]


def set_recording_summary_status(
    recording_id: str,
    status: str,
    error: str | None = None,
    db_path: Path = DB_PATH,
) -> None:
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE recordings SET summary_status = ?, summary_error = ? WHERE id = ?",
            (status, error, recording_id),
        )


def get_recording_summary_status(
    recording_id: str,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT id, title, summary_status, summary_error, summary_updated_at, summary_json FROM recordings WHERE id = ?",
            (recording_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "recording_id": row["id"],
            "title": row["title"],
            "status": row["summary_status"] or ("completed" if row["summary_json"] else "idle"),
            "error": row["summary_error"],
            "updated_at": row["summary_updated_at"],
            "summary": json.loads(row["summary_json"]) if row["summary_json"] else None,
        }


def save_recording_summary(
    recording_id: str,
    summary_data: dict[str, Any],
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    now = now_iso()
    payload = {**summary_data, "updated_at": now}
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE recordings SET summary_json = ?, summary_updated_at = ?, summary_status = 'completed', summary_error = NULL WHERE id = ?",
            (json.dumps(payload, ensure_ascii=False), now, recording_id),
        )
    return payload


def get_recording(
    recording_id: str,
    include_segments: bool = True,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM recordings WHERE id = ?", (recording_id,)).fetchone()
        if not row:
            return None
        rec = dict(row)
        raw_summary = rec.pop("summary_json", None)
        rec["summary"] = json.loads(raw_summary) if raw_summary else None
        rec["has_summary"] = rec["summary"] is not None
        if not rec.get("summary_status"):
            rec["summary_status"] = "completed" if rec["has_summary"] else "idle"
        if include_segments:
            rec["segments"] = get_recording_segments(recording_id, db_path)
            # Collect unique speakers present in this recording
            spk_rows = conn.execute(
                """
                SELECT DISTINCT sp.*, COUNT(s.id) AS segment_count
                FROM segments s
                JOIN speakers sp ON s.speaker_id = sp.id
                WHERE s.recording_id = ?
                GROUP BY sp.id
                ORDER BY sp.is_enrolled DESC, segment_count DESC
                """,
                (recording_id,),
            ).fetchall()
            speakers = []
            for r in spk_rows:
                sd = _row_to_speaker(r)
                sd.pop("embedding", None)
                sd["segment_count"] = int(r["segment_count"])
                speakers.append(sd)
            rec["speakers"] = speakers
        return rec


def list_recordings(
    recorded_date: str | None = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    with get_conn(db_path) as conn:
        if recorded_date:
            rows = conn.execute(
                """
                SELECT r.*,
                       (SELECT COUNT(*) FROM segments s WHERE s.recording_id = r.id) AS segment_count,
                       (SELECT COUNT(DISTINCT s.speaker_id) FROM segments s WHERE s.recording_id = r.id) AS speaker_count
                FROM recordings r
                WHERE r.recorded_date = ?
                ORDER BY r.created_at DESC
                """,
                (recorded_date,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT r.*,
                       (SELECT COUNT(*) FROM segments s WHERE s.recording_id = r.id) AS segment_count,
                       (SELECT COUNT(DISTINCT s.speaker_id) FROM segments s WHERE s.recording_id = r.id) AS speaker_count
                FROM recordings r
                ORDER BY r.created_at DESC
                """
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            raw_sum = d.pop("summary_json", None)
            d["has_summary"] = bool(raw_sum)
            if not d.get("summary_status"):
                d["summary_status"] = "completed" if d["has_summary"] else "idle"
            out.append(d)
        return out


def delete_recording(recording_id: str, db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM recordings WHERE id = ?", (recording_id,))


def save_daily_report(
    report_date: str,
    summary: str,
    completed_work: list[dict[str, Any]],
    key_discussions: list[dict[str, Any]],
    markdown: str,
    generator_mode: str = "local",
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    now = now_iso()
    rep_id = new_id("rep_")
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO daily_reports
                (id, report_date, summary, completed_work_json, key_discussions_json, markdown, generator_mode, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(report_date) DO UPDATE SET
                summary = excluded.summary,
                completed_work_json = excluded.completed_work_json,
                key_discussions_json = excluded.key_discussions_json,
                markdown = excluded.markdown,
                generator_mode = excluded.generator_mode,
                updated_at = excluded.updated_at
            """,
            (
                rep_id,
                report_date,
                summary,
                json.dumps(completed_work, ensure_ascii=False),
                json.dumps(key_discussions, ensure_ascii=False),
                markdown,
                generator_mode,
                now,
            ),
        )
    return get_daily_report(report_date, db_path)


def get_daily_report(report_date: str, db_path: Path = DB_PATH) -> dict[str, Any] | None:
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM daily_reports WHERE report_date = ?", (report_date,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["completed_work"] = json.loads(d.pop("completed_work_json", "[]"))
        d["key_discussions"] = json.loads(d.pop("key_discussions_json", "[]"))
        return d


def get_calendar_summary(db_path: Path = DB_PATH) -> dict[str, Any]:
    with get_conn(db_path) as conn:
        rec_rows = conn.execute(
            "SELECT recorded_date, COUNT(*) AS cnt FROM recordings GROUP BY recorded_date"
        ).fetchall()
        rep_rows = conn.execute(
            "SELECT report_date FROM daily_reports"
        ).fetchall()
        todo_rows = conn.execute(
            "SELECT report_date, item_type, COUNT(*) AS cnt FROM todos WHERE status = 'pending' GROUP BY report_date, item_type"
        ).fetchall()
        total_by_type_rows = conn.execute(
            "SELECT item_type, COUNT(*) AS cnt FROM todos WHERE status = 'pending' GROUP BY item_type"
        ).fetchall()

    pending_todo_counts: dict[str, int] = {}
    pending_schedule_counts: dict[str, int] = {}
    pending_milestone_counts: dict[str, int] = {}
    for r in todo_rows:
        dt = r["report_date"]
        if not dt:
            continue
        itype = r["item_type"] or "todo"
        cnt = int(r["cnt"])
        pending_todo_counts[dt] = pending_todo_counts.get(dt, 0) + cnt
        if itype == "schedule":
            pending_schedule_counts[dt] = pending_schedule_counts.get(dt, 0) + cnt
        elif itype == "milestone":
            pending_milestone_counts[dt] = pending_milestone_counts.get(dt, 0) + cnt

    totals_by_type = {"todo": 0, "schedule": 0, "milestone": 0}
    for r in total_by_type_rows:
        itype = r["item_type"] or "todo"
        totals_by_type[itype] = int(r["cnt"])

    return {
        "recording_counts": {r["recorded_date"]: int(r["cnt"]) for r in rec_rows if r["recorded_date"]},
        "report_dates": [r["report_date"] for r in rep_rows if r["report_date"]],
        "pending_todo_counts": pending_todo_counts,
        "pending_schedule_counts": pending_schedule_counts,
        "pending_milestone_counts": pending_milestone_counts,
        "total_pending_todos": sum(totals_by_type.values()),
        "total_pending_by_type": totals_by_type,
    }


def sync_recording_extracted_items(
    recording_id: str,
    default_date: str,
    recording_title: str,
    items: list[dict[str, Any]],
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """
    Sync auto-extracted todos, schedules, and milestones from a recording summary
    into the unified todos/agenda table so they appear openly on the schedule page.
    Preserves manually created items and already-completed items.
    """
    now = now_iso()
    with get_conn(db_path) as conn:
        # Preserve completed items from this recording to avoid duplicating them
        done_rows = conn.execute(
            "SELECT item_type, title FROM todos WHERE recording_id = ? AND status = 'done'",
            (recording_id,),
        ).fetchall()
        done_keys = {(r["item_type"] or "todo", (r["title"] or "").strip()) for r in done_rows}

        # Replace previous pending auto-extracted items for this recording
        conn.execute(
            "DELETE FROM todos WHERE recording_id = ? AND auto_extracted = 1 AND status = 'pending'",
            (recording_id,),
        )

        seen_keys: set[tuple[str, str]] = set(done_keys)
        for item in items:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            itype = str(item.get("item_type") or "todo").strip().lower()
            if itype not in ("todo", "schedule", "milestone"):
                itype = "todo"
            key = (itype, title)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            item_date = str(item.get("report_date") or "").strip() or default_date
            conn.execute(
                """
                INSERT INTO todos
                    (id, report_date, recording_id, title, assignee, is_mine, priority, due_hint, status,
                     source_quote, item_type, scheduled_time, source_recording_title, source_start_sec, source_end_sec,
                     auto_extracted, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    new_id("todo_"),
                    item_date,
                    recording_id,
                    title,
                    str(item.get("assignee") or "我").strip() or "我",
                    1 if item.get("is_mine", True) else 0,
                    str(item.get("priority") or "medium").strip() or "medium",
                    str(item.get("due_hint") or "").strip(),
                    str(item.get("source_quote") or "").strip(),
                    itype,
                    str(item.get("scheduled_time") or "").strip(),
                    recording_title,
                    item.get("source_start_sec"),
                    item.get("source_end_sec"),
                    now,
                    now,
                ),
            )
    return list_todos(db_path=db_path)


def replace_generated_todos(
    report_date: str,
    todos: list[dict[str, Any]],
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    now = now_iso()
    with get_conn(db_path) as conn:
        # Preserve manually completed todos and items auto-extracted from individual recordings if not being replaced
        conn.execute(
            "DELETE FROM todos WHERE report_date = ? AND status = 'pending' AND auto_extracted = 0",
            (report_date,),
        )
        existing_rows = conn.execute(
            "SELECT item_type, title FROM todos WHERE report_date = ?",
            (report_date,),
        ).fetchall()
        seen = {(r["item_type"] or "todo", (r["title"] or "").strip()) for r in existing_rows}

        for item in todos:
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            itype = str(item.get("item_type") or "todo").strip().lower()
            if itype not in ("todo", "schedule", "milestone"):
                itype = "todo"
            if (itype, title) in seen:
                continue
            seen.add((itype, title))
            conn.execute(
                """
                INSERT INTO todos
                    (id, report_date, recording_id, title, assignee, is_mine, priority, due_hint, status,
                     source_quote, item_type, scheduled_time, source_recording_title, source_start_sec, source_end_sec,
                     auto_extracted, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    new_id("todo_"),
                    str(item.get("report_date") or "").strip() or report_date,
                    item.get("recording_id"),
                    title,
                    item.get("assignee", "我"),
                    1 if item.get("is_mine", True) else 0,
                    item.get("priority", "medium"),
                    item.get("due_hint", ""),
                    item.get("source_quote", ""),
                    itype,
                    item.get("scheduled_time", ""),
                    item.get("source_recording_title", ""),
                    item.get("source_start_sec"),
                    item.get("source_end_sec"),
                    now,
                    now,
                ),
            )
    return list_todos(report_date=report_date, db_path=db_path)


def create_todo(
    report_date: str,
    title: str,
    assignee: str = "我",
    is_mine: bool = True,
    priority: str = "medium",
    due_hint: str = "",
    recording_id: str | None = None,
    source_quote: str = "",
    item_type: str = "todo",
    scheduled_time: str = "",
    source_recording_title: str = "",
    source_start_sec: float | None = None,
    source_end_sec: float | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    todo_id = new_id("todo_")
    now = now_iso()
    clean_type = item_type if item_type in ("todo", "schedule", "milestone") else "todo"
    with get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO todos
                (id, report_date, recording_id, title, assignee, is_mine, priority, due_hint, status,
                 source_quote, item_type, scheduled_time, source_recording_title, source_start_sec, source_end_sec,
                 auto_extracted, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                todo_id,
                report_date,
                recording_id,
                title.strip(),
                assignee,
                1 if is_mine else 0,
                priority,
                due_hint,
                source_quote,
                clean_type,
                scheduled_time,
                source_recording_title,
                source_start_sec,
                source_end_sec,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return _row_to_todo(row)


def update_todo(
    todo_id: str,
    *,
    title: str | None = None,
    assignee: str | None = None,
    is_mine: bool | None = None,
    priority: str | None = None,
    due_hint: str | None = None,
    status: str | None = None,
    item_type: str | None = None,
    scheduled_time: str | None = None,
    report_date: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    fields = ["updated_at = ?"]
    values: list[Any] = [now_iso()]
    if title is not None:
        fields.append("title = ?")
        values.append(title.strip())
    if assignee is not None:
        fields.append("assignee = ?")
        values.append(assignee)
    if is_mine is not None:
        fields.append("is_mine = ?")
        values.append(1 if is_mine else 0)
    if priority is not None:
        fields.append("priority = ?")
        values.append(priority)
    if due_hint is not None:
        fields.append("due_hint = ?")
        values.append(due_hint)
    if status is not None:
        fields.append("status = ?")
        values.append(status)
    if item_type is not None and item_type in ("todo", "schedule", "milestone"):
        fields.append("item_type = ?")
        values.append(item_type)
    if scheduled_time is not None:
        fields.append("scheduled_time = ?")
        values.append(scheduled_time)
    if report_date is not None:
        fields.append("report_date = ?")
        values.append(report_date)
    values.append(todo_id)
    with get_conn(db_path) as conn:
        conn.execute(f"UPDATE todos SET {', '.join(fields)} WHERE id = ?", values)
        row = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        return _row_to_todo(row) if row else None


def delete_todo(todo_id: str, db_path: Path = DB_PATH) -> None:
    with get_conn(db_path) as conn:
        conn.execute("DELETE FROM todos WHERE id = ?", (todo_id,))


def _row_to_todo(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["is_mine"] = bool(d["is_mine"])
    d["auto_extracted"] = bool(d.get("auto_extracted", 0))
    d["item_type"] = d.get("item_type") or "todo"
    d["scheduled_time"] = d.get("scheduled_time") or ""
    d["source_recording_title"] = d.get("source_recording_title") or ""
    return d


def list_todos(
    report_date: str | None = None,
    mine_only: bool = False,
    item_type: str | None = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if report_date:
        clauses.append("report_date = ?")
        params.append(report_date)
    if mine_only:
        clauses.append("is_mine = 1")
    if item_type and item_type in ("todo", "schedule", "milestone"):
        clauses.append("item_type = ?")
        params.append(item_type)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM todos
            {where}
            ORDER BY
                CASE status WHEN 'pending' THEN 0 ELSE 1 END,
                CASE item_type WHEN 'schedule' THEN 0 WHEN 'milestone' THEN 1 ELSE 2 END,
                CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                report_date DESC,
                created_at ASC
            """,
            params,
        ).fetchall()
        return [_row_to_todo(r) for r in rows]
