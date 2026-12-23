import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.cluster import KMeans

from app import db
from app.metric_adapter import MIN_FEEDBACK_INTERVAL, MetricAdapterManager, metric_adapter
from app.speaker_engine import cosine_similarity, speaker_engine

MAX_PROTOTYPES_PER_SPEAKER = 5
PROTOTYPE_MERGE_SIM_THRESHOLD = 0.72
MIN_QUALITY_DURATION_SEC = 1.2
ADAPT_ALPHA = 0.25
SAFE_IMPOSTOR_MARGIN = 0.05
MIN_SPEAKER_THRESHOLD = 0.36
MAX_SPEAKER_THRESHOLD = 0.78


def record_feedback(
    feedback_type: str,
    query_embedding: list[float] | None,
    target_speaker_id: str | None,
    wrong_speaker_id: str | None,
    original_score: float,
    segment_duration: float = 0.0,
    db_path: Path = db.DB_PATH,
) -> None:
    if query_embedding is None:
        return
    with db.get_conn(db_path) as conn:
        conn.execute(
            """
            INSERT INTO voiceprint_feedback
                (id, feedback_type, query_embedding, target_speaker_id, wrong_speaker_id, original_score, segment_duration, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                db.new_id("fb_"),
                feedback_type,
                json.dumps(db.normalize_embedding(query_embedding)),
                target_speaker_id,
                wrong_speaker_id,
                float(original_score),
                float(segment_duration),
                db.now_iso(),
            ),
        )
    maybe_train_metric_adapter(db_path=db_path, async_run=True)


def _load_speaker_prototypes_conn(speaker_id: str, conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, prototype_index, embedding, weight, source FROM speaker_prototypes WHERE speaker_id = ? ORDER BY prototype_index ASC",
        (speaker_id,),
    ).fetchall()
    out = []
    for r in rows:
        if r["embedding"]:
            out.append(
                {
                    "id": r["id"],
                    "prototype_index": int(r["prototype_index"]),
                    "embedding": np.asarray(json.loads(r["embedding"]), dtype=np.float32).reshape(-1),
                    "weight": float(r["weight"]),
                    "source": r["source"],
                }
            )
    return out


def _save_speaker_prototypes_conn(
    speaker_id: str,
    prototypes: list[tuple[np.ndarray, float, str]],
    conn: sqlite3.Connection,
) -> int:
    now = db.now_iso()
    conn.execute("DELETE FROM speaker_prototypes WHERE speaker_id = ?", (speaker_id,))
    for idx, (vec, weight, src) in enumerate(prototypes):
        norm_vec = db.normalize_embedding(vec)
        conn.execute(
            """
            INSERT INTO speaker_prototypes
                (id, speaker_id, prototype_index, embedding, weight, source, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (db.new_id("prt_"), speaker_id, idx, json.dumps(norm_vec), float(weight), src, now),
        )
    conn.execute(
        "UPDATE speakers SET prototype_count = ?, updated_at = ? WHERE id = ?",
        (len(prototypes), now, speaker_id),
    )
    return len(prototypes)


def update_speaker_prototypes(
    speaker_id: str,
    incoming_embeddings: list[tuple[list[float], float]] | None = None,
    db_path: Path = db.DB_PATH,
) -> int:
    """
    Maintain up to K=5 multi-condition sub-prototypes per speaker:
    - Quality gate: prefer segments with duration >= 1.2s (fallback to longest if none yet).
    - If incoming vector is similar (>= 0.72) to an existing sub-prototype, merge weighted.
    - If distinct (< 0.72) and K < 5, append as a new sub-prototype (non-diluting!).
    - If K >= 5, consolidate all valid samples via KMeans(n_clusters=5).
    """
    with db.get_conn(db_path) as conn:
        existing = _load_speaker_prototypes_conn(speaker_id, conn)

        # Determine target embedding dimension from latest samples or incoming
        target_dim: int | None = None
        if incoming_embeddings:
            target_dim = len(incoming_embeddings[0][0])
        elif existing:
            target_dim = existing[0]["embedding"].shape[0]
        else:
            row = conn.execute(
                "SELECT embedding FROM speaker_samples WHERE speaker_id = ? ORDER BY created_at DESC LIMIT 1",
                (speaker_id,),
            ).fetchone()
            if row and row["embedding"]:
                target_dim = len(json.loads(row["embedding"]))

        if target_dim is None:
            return 0

        # Filter existing prototypes to matching dimension
        protos: list[tuple[np.ndarray, float, str]] = [
            (p["embedding"], p["weight"], p["source"])
            for p in existing
            if p["embedding"].shape[0] == target_dim
        ]

        # Collect quality-gated incoming vectors
        candidates: list[np.ndarray] = []
        if incoming_embeddings:
            high_q = [e for e, dur in incoming_embeddings if len(e) == target_dim and (dur <= 0.0 or dur >= MIN_QUALITY_DURATION_SEC)]
            if not high_q and not protos:
                # Fallback to longest available clip if speaker has no prototype yet
                sorted_in = sorted(
                    [(e, dur) for e, dur in incoming_embeddings if len(e) == target_dim],
                    key=lambda x: -x[1],
                )
                if sorted_in:
                    high_q = [sorted_in[0][0]]
            candidates = [np.asarray(e, dtype=np.float32).reshape(-1) for e in high_q]

        if not protos and not candidates:
            # Bootstrap prototypes from speaker_samples
            s_rows = conn.execute(
                "SELECT embedding, duration_sec FROM speaker_samples WHERE speaker_id = ? ORDER BY CASE source WHEN 'manual' THEN 0 ELSE 1 END, duration_sec DESC LIMIT 30",
                (speaker_id,),
            ).fetchall()
            for r in s_rows:
                if not r["embedding"]:
                    continue
                arr = np.asarray(json.loads(r["embedding"]), dtype=np.float32).reshape(-1)
                if arr.shape[0] == target_dim:
                    candidates.append(arr)

        need_kmeans = False
        for vec in candidates:
            norm = float(np.linalg.norm(vec))
            if norm < 1e-8:
                continue
            vec = vec / norm

            if not protos:
                protos.append((vec, 1.0, "manual"))
                continue

            sims = [cosine_similarity(vec, p_vec) for p_vec, _, _ in protos]
            best_idx = int(np.argmax(sims))
            if sims[best_idx] >= PROTOTYPE_MERGE_SIM_THRESHOLD:
                old_vec, old_w, src = protos[best_idx]
                merged = old_vec * old_w + vec
                m_norm = float(np.linalg.norm(merged))
                if m_norm > 1e-8:
                    merged = merged / m_norm
                protos[best_idx] = (merged, old_w + 1.0, src)
            elif len(protos) < MAX_PROTOTYPES_PER_SPEAKER:
                protos.append((vec, 1.0, "manual"))
            else:
                need_kmeans = True

        if need_kmeans:
            # Consolidate all speaker_samples of matching dim into K=5 sub-prototypes
            s_rows = conn.execute(
                "SELECT embedding, source, duration_sec FROM speaker_samples WHERE speaker_id = ? ORDER BY created_at DESC LIMIT 60",
                (speaker_id,),
            ).fetchall()
            pool = []
            for r in s_rows:
                if not r["embedding"]:
                    continue
                arr = np.asarray(json.loads(r["embedding"]), dtype=np.float32).reshape(-1)
                if arr.shape[0] == target_dim:
                    n = float(np.linalg.norm(arr))
                    if n > 1e-8:
                        pool.append(arr / n)
            for p_vec, _, _ in protos:
                pool.append(p_vec)
            if len(pool) >= MAX_PROTOTYPES_PER_SPEAKER:
                X = np.stack(pool, axis=0)
                km = KMeans(n_clusters=MAX_PROTOTYPES_PER_SPEAKER, n_init=5, random_state=42)
                labels = km.fit_predict(X)
                new_protos: list[tuple[np.ndarray, float, str]] = []
                for c_idx in range(MAX_PROTOTYPES_PER_SPEAKER):
                    members = X[labels == c_idx]
                    if len(members) == 0:
                        continue
                    c_vec = np.mean(members, axis=0)
                    cn = float(np.linalg.norm(c_vec))
                    if cn > 1e-8:
                        c_vec = c_vec / cn
                    new_protos.append((c_vec, float(len(members)), "clustered"))
                if new_protos:
                    protos = new_protos

        if not protos:
            return 0
        return _save_speaker_prototypes_conn(speaker_id, protos, conn)


def compute_impostor_upper_bound(speaker_id: str, db_path: Path = db.DB_PATH) -> float:
    """
    Compute the highest cosine similarity between this speaker's prototypes and
    any other enrolled speaker's prototypes (plus any recorded cannot_link scores).
    """
    all_enrolled = db.list_speakers_with_samples(enrolled_only=True, db_path=db_path)
    target = next((s for s in all_enrolled if s["id"] == speaker_id), None)
    if not target:
        return 0.0

    my_vecs: list[np.ndarray] = []
    for p in target.get("prototypes") or []:
        my_vecs.append(np.asarray(p["embedding"], dtype=np.float32).reshape(-1))
    if not my_vecs and target.get("embedding"):
        my_vecs.append(np.asarray(target["embedding"], dtype=np.float32).reshape(-1))
    if not my_vecs:
        return 0.0

    max_neg = 0.0
    for other in all_enrolled:
        if other["id"] == speaker_id:
            continue
        other_vecs: list[np.ndarray] = [
            np.asarray(p["embedding"], dtype=np.float32).reshape(-1)
            for p in (other.get("prototypes") or [])
        ]
        if not other_vecs and other.get("embedding"):
            other_vecs.append(np.asarray(other["embedding"], dtype=np.float32).reshape(-1))
        for mv in my_vecs:
            for ov in other_vecs:
                if mv.shape == ov.shape:
                    max_neg = max(max_neg, cosine_similarity(mv, ov))

    # Also incorporate historical cannot_link scores for this speaker
    with db.get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT MAX(original_score) AS mx FROM voiceprint_feedback WHERE feedback_type = 'cannot_link' AND wrong_speaker_id = ?",
            (speaker_id,),
        ).fetchone()
        if row and row["mx"] is not None:
            max_neg = max(max_neg, float(row["mx"]))

    return float(max_neg)


def adapt_speaker_threshold(
    speaker_id: str,
    feedback_type: str,
    observed_score: float,
    db_path: Path = db.DB_PATH,
) -> float:
    """
    Update per-speaker adaptive threshold tau_i with impostor safety margin guard.
    - must_link (false split merged): gently lower tau_i toward observed_score - 0.02,
      clamped above max(0.36, impostor_upper_bound + 0.05).
    - cannot_link (false merge split): immediately tighten tau_i >= observed_score + 0.03.
    """
    settings = db.get_settings(db_path)
    global_thresh = float(settings.get("speaker_match_threshold", "0.48"))
    spk = db.get_speaker(speaker_id, db_path=db_path)
    if not spk:
        return global_thresh

    cur_tau = float(spk["match_threshold"]) if spk.get("match_threshold") is not None else global_thresh
    s_neg = compute_impostor_upper_bound(speaker_id, db_path=db_path)
    safe_floor = max(MIN_SPEAKER_THRESHOLD, s_neg + SAFE_IMPOSTOR_MARGIN)

    if feedback_type == "must_link":
        if observed_score > 0.05:
            raw = (1.0 - ADAPT_ALPHA) * cur_tau + ADAPT_ALPHA * (observed_score - 0.02)
            new_tau = float(np.clip(raw, safe_floor, MAX_SPEAKER_THRESHOLD))
        else:
            new_tau = cur_tau
    elif feedback_type == "cannot_link":
        new_tau = float(np.clip(max(cur_tau, observed_score + 0.03), MIN_SPEAKER_THRESHOLD, MAX_SPEAKER_THRESHOLD))
    else:
        new_tau = cur_tau

    with db.get_conn(db_path) as conn:
        conn.execute(
            """
            UPDATE speakers
            SET match_threshold = ?, feedback_count = feedback_count + 1, updated_at = ?
            WHERE id = ?
            """,
            (round(new_tau, 4), db.now_iso(), speaker_id),
        )
    return round(new_tau, 4)


def calibrate_dual_model_weights(db_path: Path = db.DB_PATH) -> dict[str, float] | None:
    """
    Phase 2: Auto-calibrate ERes2Net-Large (first 512d) vs CAM++ Advanced (last 192d)
    fusion weights from enrolled speakers' 704-dim samples to maximize pos/neg separation margin.
    """
    enrolled = db.list_speakers_with_samples(enrolled_only=True, max_samples_per_speaker=20, db_path=db_path)
    per_spk_parts: list[tuple[str, list[tuple[np.ndarray, np.ndarray]]]] = []

    for spk in enrolled:
        pairs: list[tuple[np.ndarray, np.ndarray]] = []
        for smp in spk.get("samples") or []:
            arr = np.asarray(smp, dtype=np.float32).reshape(-1)
            if arr.shape[0] != 704:
                continue
            p1 = arr[:512]
            p2 = arr[512:]
            n1 = float(np.linalg.norm(p1))
            n2 = float(np.linalg.norm(p2))
            if n1 > 1e-8 and n2 > 1e-8:
                pairs.append((p1 / n1, p2 / n2))
        if pairs:
            per_spk_parts.append((spk["id"], pairs))

    if len(per_spk_parts) < 2:
        return None

    pos_s1, pos_s2 = [], []
    neg_s1, neg_s2 = [], []

    for i, (_sid_i, list_i) in enumerate(per_spk_parts):
        # Intra-speaker positive pairs
        for a in range(len(list_i)):
            for b in range(a + 1, min(len(list_i), a + 6)):
                pos_s1.append(float(np.dot(list_i[a][0], list_i[b][0])))
                pos_s2.append(float(np.dot(list_i[a][1], list_i[b][1])))
        # Cross-speaker negative pairs
        for j in range(i + 1, len(per_spk_parts)):
            list_j = per_spk_parts[j][1]
            for a in range(min(len(list_i), 8)):
                for b in range(min(len(list_j), 8)):
                    neg_s1.append(float(np.dot(list_i[a][0], list_j[b][0])))
                    neg_s2.append(float(np.dot(list_i[a][1], list_j[b][1])))

    if len(pos_s1) < 3 or len(neg_s1) < 3:
        return None

    p1_arr = np.asarray(pos_s1, dtype=np.float32)
    p2_arr = np.asarray(pos_s2, dtype=np.float32)
    n1_arr = np.asarray(neg_s1, dtype=np.float32)
    n2_arr = np.asarray(neg_s2, dtype=np.float32)

    best_w1 = 0.62
    best_margin = -1e9
    for w1 in np.linspace(0.25, 0.80, 12):
        w2 = 1.0 - w1
        # Effective cosine of concatenated [w1*e1, w2*e2] is (w1^2 * s1 + w2^2 * s2) / (w1^2 + w2^2)
        denom = w1 * w1 + w2 * w2
        pos_fused = (w1 * w1 * p1_arr + w2 * w2 * p2_arr) / denom
        neg_fused = (w1 * w1 * n1_arr + w2 * w2 * n2_arr) / denom
        # Maximize gap between 25th percentile of positives and 90th percentile of negatives
        margin = float(np.percentile(pos_fused, 25) - np.percentile(neg_fused, 90))
        if margin > best_margin:
            best_margin = margin
            best_w1 = float(round(w1, 2))

    best_w2 = round(1.0 - best_w1, 2)
    db.update_settings(
        {
            "fusion_weight_primary": str(best_w1),
            "fusion_weight_secondary": str(best_w2),
        },
        db_path=db_path,
    )
    speaker_engine.set_fusion_weights(best_w1, best_w2)
    return {
        "fusion_weight_primary": best_w1,
        "fusion_weight_secondary": best_w2,
        "separation_margin": round(best_margin, 4),
    }


def reset_speaker_adaptation(speaker_id: str, db_path: Path = db.DB_PATH) -> dict[str, Any] | None:
    """Reset personalized threshold & feedback count and rebuild clean prototypes from samples."""
    with db.get_conn(db_path) as conn:
        conn.execute(
            "UPDATE speakers SET match_threshold = NULL, feedback_count = 0, updated_at = ? WHERE id = ?",
            (db.now_iso(), speaker_id),
        )
        conn.execute("DELETE FROM speaker_prototypes WHERE speaker_id = ?", (speaker_id,))
        conn.execute(
            "DELETE FROM voiceprint_feedback WHERE target_speaker_id = ? OR wrong_speaker_id = ?",
            (speaker_id, speaker_id),
        )
    update_speaker_prototypes(speaker_id, incoming_embeddings=None, db_path=db_path)
    return db.get_speaker(speaker_id, db_path=db_path)


def maybe_train_metric_adapter(
    db_path: Path = db.DB_PATH,
    async_run: bool = True,
    force: bool = False,
    adapter: MetricAdapterManager | None = None,
    **train_kwargs: Any,
) -> dict[str, Any] | None:
    """
    Phase 3 trigger: whenever >= MIN_FEEDBACK_INTERVAL (5) new feedback entries accumulate
    (or force=True), run 5-Fold shadow-validated training of the low-rank residual metric adapter.
    """
    target_adapter = adapter or metric_adapter
    with db.get_conn(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM voiceprint_feedback").fetchone()
        total_fb = int(row["cnt"]) if row else 0

    settings = db.get_settings(db_path)
    last_fb = int(settings.get("metric_adapter_last_feedback_count", "0") or 0)
    delta = total_fb - last_fb
    if not force and delta < MIN_FEEDBACK_INTERVAL:
        return {"status": "skipped", "promoted": False, "new_feedback": delta}

    db.update_settings({"metric_adapter_last_feedback_count": str(total_fb)}, db_path=db_path)

    def _run() -> dict[str, Any]:
        try:
            res = target_adapter.train_and_validate(db_path=db_path, **train_kwargs)
            if res.get("promoted"):
                print(
                    f"[MetricAdapter] Promoted new adapter: EER {res['old_eer']:.4f} -> {res['new_eer']:.4f} "
                    f"(samples={res['sample_count']}, speakers={res['speaker_count']}, device={res['device']})"
                )
            return res
        except Exception as exc:
            print(f"[MetricAdapter] Shadow training warning: {exc}")
            return {"status": "error", "promoted": False, "error": str(exc)}

    if async_run:
        threading.Thread(target=_run, daemon=True).start()
        return {"status": "scheduled", "promoted": False, "new_feedback": delta}
    return _run()
