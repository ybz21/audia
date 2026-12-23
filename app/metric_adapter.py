from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from app import db
from app.config import MODEL_DIR

DEFAULT_ADAPTER_PATH = MODEL_DIR / "metric_adapter.pt"
DEFAULT_EMBEDDING_DIM = 704
DEFAULT_RANK = 64
MIN_SAMPLES_FOR_TRAINING = 40
MIN_SPEAKERS_FOR_TRAINING = 2
MIN_FEEDBACK_INTERVAL = 5
MIN_QUALITY_DURATION_SEC = 1.2


def _l2_normalize_np(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 1:
        norm = float(np.linalg.norm(x))
        return x / norm if norm > 1e-8 else x
    norms = np.linalg.norm(x, axis=-1, keepdims=True)
    norms = np.where(norms > 1e-8, norms, 1.0)
    return x / norms


def compute_eer(pos_scores: np.ndarray, neg_scores: np.ndarray) -> float:
    """Compute Equal Error Rate (EER) in [0, 1] from positive and negative similarity scores."""
    pos = np.asarray(pos_scores, dtype=np.float64).reshape(-1)
    neg = np.asarray(neg_scores, dtype=np.float64).reshape(-1)
    if pos.size == 0 or neg.size == 0:
        return 1.0

    scores = np.concatenate([pos, neg])
    labels = np.concatenate([np.ones(pos.size, dtype=np.int32), np.zeros(neg.size, dtype=np.int32)])

    # Sort descending by score
    order = np.argsort(-scores, kind="mergesort")
    sorted_labels = labels[order]

    cum_tp = np.cumsum(sorted_labels)
    cum_fp = np.cumsum(1 - sorted_labels)

    tpr = cum_tp / float(pos.size)
    fpr = cum_fp / float(neg.size)
    fnr = 1.0 - tpr

    # Prepend (fpr=0, fnr=1) and append (fpr=1, fnr=0)
    fpr = np.concatenate([[0.0], fpr, [1.0]])
    fnr = np.concatenate([[1.0], fnr, [0.0]])

    diff = fpr - fnr
    idx = int(np.argmin(np.abs(diff)))
    eer = 0.5 * (float(fpr[idx]) + float(fnr[idx]))

    # Linear interpolation if crossing exists
    cross = np.where(np.diff(np.sign(diff)) != 0)[0]
    if cross.size > 0:
        i = int(cross[0])
        denom = (fpr[i + 1] - fpr[i]) - (fnr[i + 1] - fnr[i])
        if abs(denom) > 1e-12:
            t = (fnr[i] - fpr[i]) / denom
            t = max(0.0, min(1.0, float(t)))
            eer = float(fpr[i] + t * (fpr[i + 1] - fpr[i]))

    return float(np.clip(eer, 0.0, 1.0))


class LowRankResidualAdapter(nn.Module):
    """
    Low-rank residual metric projection layer:
        z = Norm(e + U(V^T e))
    where e in R^D, V in R^{D x r}, U in R^{D x r}, r = 64.
    Initialized so U = 0 => initial projection is exact identity Norm(e).
    """

    def __init__(self, dim: int = DEFAULT_EMBEDDING_DIM, rank: int = DEFAULT_RANK):
        super().__init__()
        self.dim = int(dim)
        self.rank = int(rank)
        # V^T e: (N, D) @ (D, r) -> (N, r)
        self.V = nn.Parameter(torch.empty(self.dim, self.rank))
        # U (V^T e): (N, r) @ (r, D) -> (N, D)
        self.U = nn.Parameter(torch.zeros(self.dim, self.rank))
        nn.init.normal_(self.V, mean=0.0, std=0.02)

    def forward(self, e: torch.Tensor) -> torch.Tensor:
        e_norm = F.normalize(e, p=2, dim=-1)
        projected = (e_norm @ self.V) @ self.U.t()
        return F.normalize(e_norm + projected, p=2, dim=-1)

    def reg_loss(self) -> torch.Tensor:
        return torch.sum(self.U * self.U) + torch.sum(self.V * self.V)


@dataclass
class TrainingData:
    embeddings: np.ndarray  # (N, D) L2-normalized
    labels: np.ndarray      # (N,) integer speaker indices
    speaker_ids: list[str]
    must_link_pairs: list[tuple[np.ndarray, int]]   # (query_emb, target_spk_idx)
    cannot_link_pairs: list[tuple[np.ndarray, int]]  # (query_emb, wrong_spk_idx)


def _load_training_data(
    db_path: Path = db.DB_PATH,
    target_dim: int = DEFAULT_EMBEDDING_DIM,
) -> TrainingData | None:
    """Load historical speaker samples and voiceprint_feedback from SQLite."""
    enrolled = db.list_speakers_with_samples(
        enrolled_only=True,
        max_samples_per_speaker=120,
        db_path=db_path,
    )
    spk_to_idx: dict[str, int] = {}
    speaker_ids: list[str] = []
    embs: list[np.ndarray] = []
    labels: list[int] = []

    for spk in enrolled:
        valid_vecs: list[np.ndarray] = []
        for smp in spk.get("samples") or []:
            arr = np.asarray(smp, dtype=np.float32).reshape(-1)
            if arr.shape[0] == target_dim:
                norm = float(np.linalg.norm(arr))
                if norm > 1e-8:
                    valid_vecs.append(arr / norm)
        if not valid_vecs and spk.get("embedding"):
            arr = np.asarray(spk["embedding"], dtype=np.float32).reshape(-1)
            if arr.shape[0] == target_dim:
                norm = float(np.linalg.norm(arr))
                if norm > 1e-8:
                    valid_vecs.append(arr / norm)
        if len(valid_vecs) >= 2:
            idx = len(speaker_ids)
            spk_to_idx[spk["id"]] = idx
            speaker_ids.append(spk["id"])
            for v in valid_vecs:
                embs.append(v)
                labels.append(idx)

    if len(speaker_ids) < 2 or not embs:
        return None

    must_link: list[tuple[np.ndarray, int]] = []
    cannot_link: list[tuple[np.ndarray, int]] = []

    with db.get_conn(db_path) as conn:
        rows = conn.execute(
            """
            SELECT feedback_type, query_embedding, target_speaker_id, wrong_speaker_id, segment_duration
            FROM voiceprint_feedback
            ORDER BY created_at DESC
            LIMIT 500
            """
        ).fetchall()

    for r in rows:
        dur = float(r["segment_duration"] or 0.0)
        if 0.0 < dur < MIN_QUALITY_DURATION_SEC:
            continue
        if not r["query_embedding"]:
            continue
        arr = np.asarray(json.loads(r["query_embedding"]), dtype=np.float32).reshape(-1)
        if arr.shape[0] != target_dim:
            continue
        norm = float(np.linalg.norm(arr))
        if norm < 1e-8:
            continue
        vec = arr / norm

        fb_type = r["feedback_type"]
        if fb_type == "must_link" and r["target_speaker_id"] in spk_to_idx:
            t_idx = spk_to_idx[r["target_speaker_id"]]
            must_link.append((vec, t_idx))
            # Also include high-quality manual positive feedback in sample pool
            embs.append(vec)
            labels.append(t_idx)
        elif fb_type == "cannot_link" and r["wrong_speaker_id"] in spk_to_idx:
            w_idx = spk_to_idx[r["wrong_speaker_id"]]
            cannot_link.append((vec, w_idx))

    return TrainingData(
        embeddings=np.stack(embs, axis=0).astype(np.float32),
        labels=np.asarray(labels, dtype=np.int64),
        speaker_ids=speaker_ids,
        must_link_pairs=must_link,
        cannot_link_pairs=cannot_link,
    )


def _stratified_kfold_indices(labels: np.ndarray, n_splits: int = 5, seed: int = 42) -> list[tuple[np.ndarray, np.ndarray]]:
    """Deterministic stratified K-fold split without failing on small speaker counts."""
    rng = np.random.default_rng(seed)
    folds: list[list[int]] = [[] for _ in range(n_splits)]
    unique_labels = np.unique(labels)

    for lbl in unique_labels:
        idxs = np.where(labels == lbl)[0]
        rng.shuffle(idxs)
        for i, idx in enumerate(idxs):
            folds[i % n_splits].append(int(idx))

    all_idx = np.arange(len(labels))
    splits: list[tuple[np.ndarray, np.ndarray]] = []
    for f in range(n_splits):
        val_idx = np.asarray(sorted(folds[f]), dtype=np.int64)
        if val_idx.size == 0:
            continue
        train_mask = np.ones(len(labels), dtype=bool)
        train_mask[val_idx] = False
        train_idx = all_idx[train_mask]
        if train_idx.size == 0:
            continue
        splits.append((train_idx, val_idx))
    return splits


def _build_eval_pairs(
    embs: np.ndarray,
    labels: np.ndarray,
    max_pairs: int = 4000,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Build positive and negative pair index arrays for EER evaluation."""
    n = len(labels)
    pos_a, pos_b = [], []
    neg_a, neg_b = [], []
    for i in range(n):
        for j in range(i + 1, n):
            if labels[i] == labels[j]:
                pos_a.append(i)
                pos_b.append(j)
            else:
                neg_a.append(i)
                neg_b.append(j)

    rng = np.random.default_rng(seed)
    pos_a_arr = np.asarray(pos_a, dtype=np.int64)
    pos_b_arr = np.asarray(pos_b, dtype=np.int64)
    neg_a_arr = np.asarray(neg_a, dtype=np.int64)
    neg_b_arr = np.asarray(neg_b, dtype=np.int64)

    if pos_a_arr.size > max_pairs:
        sel = rng.choice(pos_a_arr.size, size=max_pairs, replace=False)
        pos_a_arr, pos_b_arr = pos_a_arr[sel], pos_b_arr[sel]
    if neg_a_arr.size > max_pairs:
        sel = rng.choice(neg_a_arr.size, size=max_pairs, replace=False)
        neg_a_arr, neg_b_arr = neg_a_arr[sel], neg_b_arr[sel]

    return pos_a_arr, pos_b_arr, neg_a_arr, neg_b_arr


def _eval_eer_on_embeddings(
    projected: np.ndarray,
    pos_a: np.ndarray,
    pos_b: np.ndarray,
    neg_a: np.ndarray,
    neg_b: np.ndarray,
) -> float:
    if pos_a.size == 0 or neg_a.size == 0:
        return 1.0
    pos_scores = np.sum(projected[pos_a] * projected[pos_b], axis=-1)
    neg_scores = np.sum(projected[neg_a] * projected[neg_b], axis=-1)
    return compute_eer(pos_scores, neg_scores)


def _train_single_model(
    train_embs: np.ndarray,
    train_labels: np.ndarray,
    must_link: list[tuple[np.ndarray, int]],
    cannot_link: list[tuple[np.ndarray, int]],
    dim: int,
    rank: int,
    device: torch.device,
    epochs: int = 80,
    lr: float = 1e-2,
    margin: float = 0.25,
    reg_lambda: float = 1e-3,
    init_state: dict[str, torch.Tensor] | None = None,
    seed: int = 42,
) -> LowRankResidualAdapter:
    torch.manual_seed(seed)
    model = LowRankResidualAdapter(dim=dim, rank=rank).to(device)
    if init_state is not None:
        model.load_state_dict(init_state)

    X = torch.from_numpy(train_embs).to(device=device, dtype=torch.float32)
    y = torch.from_numpy(train_labels).to(device=device, dtype=torch.long)

    # Precompute speaker index lists for batch-hard / semi-hard triplet mining
    same_mask = (y.unsqueeze(0) == y.unsqueeze(1)) & (~torch.eye(len(y), dtype=torch.bool, device=device))
    diff_mask = y.unsqueeze(0) != y.unsqueeze(1)

    # Prepare feedback tensors if present
    ml_q = None
    ml_lbl = None
    if must_link:
        ml_q = torch.from_numpy(np.stack([q for q, _ in must_link], axis=0)).to(device=device, dtype=torch.float32)
        ml_lbl = torch.tensor([lbl for _, lbl in must_link], device=device, dtype=torch.long)

    cl_q = None
    cl_lbl = None
    if cannot_link:
        cl_q = torch.from_numpy(np.stack([q for q, _ in cannot_link], axis=0)).to(device=device, dtype=torch.float32)
        cl_lbl = torch.tensor([lbl for _, lbl in cannot_link], device=device, dtype=torch.long)

    optimizer = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.0)
    unique_classes = torch.unique(y)

    model.train()
    for _ in range(epochs):
        optimizer.zero_grad()
        Z = model(X)
        sim = Z @ Z.t()  # (N, N) cosine similarity

        # All-pairs cosine margin triplet loss (hardest positive & hardest negative per anchor,
        # blended with mean valid triplets for smooth gradients)
        loss_terms: list[torch.Tensor] = []

        # Positive & negative similarity matrices
        pos_sim = sim.masked_fill(~same_mask, float("inf"))
        hardest_pos, _ = pos_sim.min(dim=1)
        valid_pos = same_mask.any(dim=1)

        neg_sim = sim.masked_fill(~diff_mask, float("-inf"))
        hardest_neg, _ = neg_sim.max(dim=1)
        valid_neg = diff_mask.any(dim=1)

        valid = valid_pos & valid_neg
        if valid.any():
            triplet_hard = F.relu(margin + hardest_neg[valid] - hardest_pos[valid]).mean()
            loss_terms.append(triplet_hard)

            # Soft all-pairs margin term for smoother optimization
            # For each anchor i: mean positive sim vs mean top-k negative sim
            pos_mean = (sim * same_mask.float()).sum(dim=1) / same_mask.float().sum(dim=1).clamp(min=1.0)
            neg_mean = (sim * diff_mask.float()).sum(dim=1) / diff_mask.float().sum(dim=1).clamp(min=1.0)
            triplet_mean = F.relu(margin + neg_mean[valid] - pos_mean[valid]).mean()
            loss_terms.append(0.5 * triplet_mean)

        # Incorporate explicit feedback against class centroids in projected space
        if (ml_q is not None or cl_q is not None) and unique_classes.numel() > 0:
            centroids: dict[int, torch.Tensor] = {}
            for c in unique_classes.tolist():
                c_vecs = Z[y == c]
                if c_vecs.size(0) > 0:
                    centroids[int(c)] = F.normalize(c_vecs.mean(dim=0, keepdim=True), p=2, dim=-1).squeeze(0)

            if ml_q is not None:
                z_ml = model(ml_q)
                ml_losses = []
                for idx_fb in range(z_ml.size(0)):
                    c_id = int(ml_lbl[idx_fb].item())
                    if c_id in centroids:
                        s_pos = torch.dot(z_ml[idx_fb], centroids[c_id])
                        ml_losses.append(F.relu(0.85 - s_pos))
                if ml_losses:
                    loss_terms.append(0.5 * torch.stack(ml_losses).mean())

            if cl_q is not None:
                z_cl = model(cl_q)
                cl_losses = []
                for idx_fb in range(z_cl.size(0)):
                    w_id = int(cl_lbl[idx_fb].item())
                    if w_id in centroids:
                        s_neg = torch.dot(z_cl[idx_fb], centroids[w_id])
                        cl_losses.append(F.relu(s_neg - 0.25))
                if cl_losses:
                    loss_terms.append(0.5 * torch.stack(cl_losses).mean())

        if not loss_terms:
            break

        loss = sum(loss_terms) + reg_lambda * model.reg_loss()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=2.0)
        optimizer.step()

    model.eval()
    return model


class MetricAdapterManager:
    """
    Manages the Phase 3 low-rank residual metric projection layer:
    - Loads/saves atomic checkpoints at data/models/metric_adapter.pt
    - Provides fast thread-safe numpy inference projection z = Norm(e + U(V^T e))
    - Runs 5-Fold shadow validation incremental training on GPU/CPU
    - Promotes new weights ONLY when validation EER is strictly better than current version
    """

    def __init__(
        self,
        model_path: Path = DEFAULT_ADAPTER_PATH,
        dim: int = DEFAULT_EMBEDDING_DIM,
        rank: int = DEFAULT_RANK,
    ):
        self.model_path = Path(model_path)
        self.dim = int(dim)
        self.rank = int(rank)
        self._lock = threading.RLock()
        self._train_lock = threading.Lock()
        self._U: np.ndarray | None = None  # (D, r)
        self._V: np.ndarray | None = None  # (D, r)
        self.metadata: dict[str, Any] = {}
        self.load()

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._U is not None and self._V is not None

    def load(self) -> bool:
        with self._lock:
            if not self.model_path.exists():
                self._U = None
                self._V = None
                self.metadata = {}
                return False
            try:
                ckpt = torch.load(str(self.model_path), map_location="cpu", weights_only=True)
                state = ckpt.get("state_dict") if isinstance(ckpt, dict) else None
                if not state or "U" not in state or "V" not in state:
                    return False
                u_arr = state["U"].detach().cpu().numpy().astype(np.float32)
                v_arr = state["V"].detach().cpu().numpy().astype(np.float32)
                if u_arr.ndim != 2 or v_arr.ndim != 2 or u_arr.shape != v_arr.shape:
                    return False
                self.dim, self.rank = int(u_arr.shape[0]), int(u_arr.shape[1])
                self._U = u_arr
                self._V = v_arr
                self.metadata = dict(ckpt.get("metadata") or {})
                return True
            except Exception as exc:
                print(f"[MetricAdapter] Failed to load {self.model_path}: {exc}")
                self._U = None
                self._V = None
                return False

    def clear(self) -> None:
        """Disable adapter in memory (does not delete checkpoint on disk unless removed)."""
        with self._lock:
            self._U = None
            self._V = None
            self.metadata = {}

    def project(self, embedding: np.ndarray | list[float]) -> np.ndarray:
        """
        Project a single 1D embedding e -> z = Norm(e + U(V^T e)).
        If adapter is inactive or dimension does not match, returns L2-normalized e unchanged.
        """
        arr = np.asarray(embedding, dtype=np.float32).reshape(-1)
        arr = _l2_normalize_np(arr)
        with self._lock:
            if self._U is None or self._V is None or arr.shape[0] != self.dim:
                return arr
            # (D,) @ (D, r) -> (r,), then (r,) @ (r, D) -> (D,)
            delta = (arr @ self._V) @ self._U.T
        return _l2_normalize_np(arr + delta)

    def project_batch(self, embeddings: np.ndarray) -> np.ndarray:
        """Project a 2D array (N, D) of embeddings."""
        arr = _l2_normalize_np(np.asarray(embeddings, dtype=np.float32))
        if arr.ndim == 1:
            return self.project(arr)
        with self._lock:
            if self._U is None or self._V is None or arr.shape[1] != self.dim:
                return arr
            delta = (arr @ self._V) @ self._U.T
        return _l2_normalize_np(arr + delta)

    def _current_state_dict(self) -> dict[str, torch.Tensor] | None:
        with self._lock:
            if self._U is None or self._V is None:
                return None
            return {
                "U": torch.from_numpy(self._U.copy()),
                "V": torch.from_numpy(self._V.copy()),
            }

    def _atomic_save_and_activate(
        self,
        model: LowRankResidualAdapter,
        metadata: dict[str, Any],
    ) -> None:
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.model_path.with_suffix(".pt.tmp")
        state_cpu = {
            "U": model.U.detach().cpu().clone(),
            "V": model.V.detach().cpu().clone(),
        }
        payload = {
            "dim": model.dim,
            "rank": model.rank,
            "state_dict": state_cpu,
            "metadata": metadata,
        }
        torch.save(payload, str(tmp_path))
        os.replace(str(tmp_path), str(self.model_path))

        with self._lock:
            self.dim = model.dim
            self.rank = model.rank
            self._U = state_cpu["U"].numpy().astype(np.float32)
            self._V = state_cpu["V"].numpy().astype(np.float32)
            self.metadata = dict(metadata)

    def train_and_validate(
        self,
        db_path: Path = db.DB_PATH,
        min_samples: int = MIN_SAMPLES_FOR_TRAINING,
        min_speakers: int = MIN_SPEAKERS_FOR_TRAINING,
        n_folds: int = 5,
        epochs: int = 80,
        lr: float = 1e-2,
        margin: float = 0.25,
        reg_lambda: float = 1e-3,
        min_improvement: float = 0.0,
        device_str: str | None = None,
        seed: int = 42,
    ) -> dict[str, Any]:
        """
        Incrementally train the low-rank residual adapter with 5-Fold shadow validation.
        Atomically saves to self.model_path and activates ONLY when new_eer < old_eer - min_improvement.
        """
        if not self._train_lock.acquire(blocking=False):
            return {"status": "busy", "promoted": False}

        try:
            data = _load_training_data(db_path=db_path, target_dim=self.dim)
            if data is None:
                return {
                    "status": "insufficient_data",
                    "promoted": False,
                    "reason": "fewer than 2 speakers with >=2 samples",
                }
            if len(data.speaker_ids) < min_speakers or len(data.labels) < min_samples:
                return {
                    "status": "insufficient_data",
                    "promoted": False,
                    "sample_count": int(len(data.labels)),
                    "speaker_count": int(len(data.speaker_ids)),
                }

            device = torch.device(
                device_str if device_str else ("cuda" if torch.cuda.is_available() else "cpu")
            )
            effective_folds = max(2, min(n_folds, int(len(data.labels) // max(2, len(data.speaker_ids)))))
            splits = _stratified_kfold_indices(data.labels, n_splits=effective_folds, seed=seed)
            if len(splits) < 2:
                return {"status": "insufficient_folds", "promoted": False}

            old_state = self._current_state_dict()
            old_eers: list[float] = []
            new_eers: list[float] = []

            for fold_i, (train_idx, val_idx) in enumerate(splits):
                val_embs = data.embeddings[val_idx]
                val_labels = data.labels[val_idx]
                pos_a, pos_b, neg_a, neg_b = _build_eval_pairs(val_embs, val_labels, seed=seed + fold_i)
                if pos_a.size == 0 or neg_a.size == 0:
                    continue

                # Evaluate existing model (or identity if none active) on validation fold
                old_proj = self.project_batch(val_embs)
                old_eer = _eval_eer_on_embeddings(old_proj, pos_a, pos_b, neg_a, neg_b)

                # Train shadow model on train fold
                fold_model = _train_single_model(
                    train_embs=data.embeddings[train_idx],
                    train_labels=data.labels[train_idx],
                    must_link=data.must_link_pairs,
                    cannot_link=data.cannot_link_pairs,
                    dim=self.dim,
                    rank=self.rank,
                    device=device,
                    epochs=epochs,
                    lr=lr,
                    margin=margin,
                    reg_lambda=reg_lambda,
                    init_state=old_state,
                    seed=seed + fold_i,
                )

                with torch.no_grad():
                    val_t = torch.from_numpy(val_embs).to(device=device, dtype=torch.float32)
                    new_proj = fold_model(val_t).cpu().numpy()
                new_eer = _eval_eer_on_embeddings(new_proj, pos_a, pos_b, neg_a, neg_b)

                old_eers.append(old_eer)
                new_eers.append(new_eer)

            if not old_eers:
                return {"status": "no_valid_eval_pairs", "promoted": False}

            mean_old_eer = float(np.mean(old_eers))
            mean_new_eer = float(np.mean(new_eers))
            improvement = mean_old_eer - mean_new_eer
            promoted = bool(mean_new_eer < mean_old_eer - min_improvement)

            result: dict[str, Any] = {
                "status": "promoted" if promoted else "rejected",
                "promoted": promoted,
                "old_eer": round(mean_old_eer, 6),
                "new_eer": round(mean_new_eer, 6),
                "improvement": round(improvement, 6),
                "folds": len(old_eers),
                "sample_count": int(len(data.labels)),
                "speaker_count": int(len(data.speaker_ids)),
                "feedback_count": len(data.must_link_pairs) + len(data.cannot_link_pairs),
                "device": str(device),
                "rank": self.rank,
            }

            if promoted:
                final_model = _train_single_model(
                    train_embs=data.embeddings,
                    train_labels=data.labels,
                    must_link=data.must_link_pairs,
                    cannot_link=data.cannot_link_pairs,
                    dim=self.dim,
                    rank=self.rank,
                    device=device,
                    epochs=epochs,
                    lr=lr,
                    margin=margin,
                    reg_lambda=reg_lambda,
                    init_state=old_state,
                    seed=seed,
                )
                meta = {
                    "old_eer": result["old_eer"],
                    "new_eer": result["new_eer"],
                    "improvement": result["improvement"],
                    "sample_count": result["sample_count"],
                    "speaker_count": result["speaker_count"],
                    "feedback_count": result["feedback_count"],
                    "updated_at": db.now_iso(),
                }
                self._atomic_save_and_activate(final_model, meta)

            return result
        finally:
            self._train_lock.release()


metric_adapter = MetricAdapterManager()
