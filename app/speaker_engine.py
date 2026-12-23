import threading
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from sklearn.cluster import AgglomerativeClustering

from app.config import (
    SPEAKER_PRIMARY_MODEL_PATH,
    SPEAKER_PRIMARY_MODEL_URL,
    SPEAKER_SECONDARY_MODEL_PATH,
    SPEAKER_SECONDARY_MODEL_URL,
)
from app.metric_adapter import metric_adapter


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    a = np.asarray(a, dtype=np.float32).reshape(-1)
    b = np.asarray(b, dtype=np.float32).reshape(-1)
    if a.shape != b.shape:
        return 0.0
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-8 or nb < 1e-8:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


class SpeakerEngine:
    """
    Dual-Model Ensemble Voiceprint Engine + Self-Learning Multi-Prototype & KNN Matcher:
    - Primary:   3D-Speaker ERes2Net-Large (111MB, 512-dim)
    - Secondary: 3D-Speaker CAM++ Zh+En Advanced (27MB, 192-dim)
    - Fused embedding: adaptive-weighted L2-normalized concatenation (704-dim)
    - Matching: Multi-Prototype Sub-Centroid + Top-K KNN + Global Centroid,
      evaluated against each speaker's personalized adaptive threshold.
    """

    def __init__(
        self,
        primary_path: Path = SPEAKER_PRIMARY_MODEL_PATH,
        secondary_path: Path = SPEAKER_SECONDARY_MODEL_PATH,
    ):
        self.model_path = primary_path
        self.primary_path = primary_path
        self.secondary_path = secondary_path
        self._primary_ext = None
        self._secondary_ext = None
        self._lock = threading.Lock()
        self.weight_primary: float = 0.62
        self.weight_secondary: float = 0.38
        self.model_description: str = "ERes2Net-Large + CAM++ Advanced (704d)"
        self.metric_adapter = metric_adapter

    def set_fusion_weights(self, w_primary: float, w_secondary: float) -> None:
        total = max(1e-6, float(w_primary) + float(w_secondary))
        self.weight_primary = float(w_primary) / total
        self.weight_secondary = float(w_secondary) / total

    @staticmethod
    def _ensure_file(path: Path, url: str) -> Path:
        if path.exists() and path.stat().st_size > 1_000_000:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".onnx.tmp")
        with httpx.stream("GET", url, follow_redirects=True, timeout=180.0) as resp:
            resp.raise_for_status()
            with open(tmp_path, "wb") as f:
                for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                    f.write(chunk)
        tmp_path.replace(path)
        return path

    def _load(self) -> None:
        if self._primary_ext is not None:
            return
        with self._lock:
            if self._primary_ext is not None:
                return
            import sherpa_onnx

            p_file = self._ensure_file(self.primary_path, SPEAKER_PRIMARY_MODEL_URL)
            self._primary_ext = sherpa_onnx.SpeakerEmbeddingExtractor(
                sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=str(p_file),
                    num_threads=4,
                    debug=False,
                    provider="cpu",
                )
            )
            try:
                s_file = self._ensure_file(self.secondary_path, SPEAKER_SECONDARY_MODEL_URL)
                self._secondary_ext = sherpa_onnx.SpeakerEmbeddingExtractor(
                    sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                        model=str(s_file),
                        num_threads=4,
                        debug=False,
                        provider="cpu",
                    )
                )
                self.model_description = "ERes2Net-Large + CAM++ Advanced (704d)"
            except Exception as exc:
                print(f"[SpeakerEngine] Secondary CAM++ load warning ({exc}), using ERes2Net-Large only")
                self._secondary_ext = None
                self.model_description = "ERes2Net-Large (512d)"

    @staticmethod
    def _run_extractor(ext, samples_list: list[float], sr: int) -> np.ndarray | None:
        stream = ext.create_stream()
        stream.accept_waveform(sr, samples_list)
        stream.input_finished()
        if not ext.is_ready(stream):
            return None
        emb = np.asarray(ext.compute(stream), dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(emb))
        if norm > 1e-8:
            emb = emb / norm
        return emb

    def extract_embedding(self, audio: np.ndarray, sr: int = 16000) -> list[float] | None:
        """Extract a 704-dim fused L2-normalized voiceprint embedding from a 16kHz float32 clip."""
        if audio is None or len(audio) < int(sr * 0.4):
            return None
        self._load()
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(samples * samples)))
        if rms < 1e-4:
            return None

        samples_list = samples.tolist()
        e1 = self._run_extractor(self._primary_ext, samples_list, sr)
        if e1 is None:
            return None

        if self._secondary_ext is not None:
            e2 = self._run_extractor(self._secondary_ext, samples_list, sr)
            if e2 is not None:
                fused = np.concatenate(
                    [e1 * self.weight_primary, e2 * self.weight_secondary], axis=0
                )
                norm = float(np.linalg.norm(fused))
                if norm > 1e-8:
                    fused = fused / norm
                return fused.tolist()

        return e1.tolist()

    def score_speaker(
        self,
        q: np.ndarray,
        spk: dict[str, Any],
        top_k: int = 5,
    ) -> float | None:
        """
        Compute hybrid similarity between query vector q and speaker profile:
        - 50% max sub-prototype cosine similarity (multi-condition coverage)
        - 35% distance-weighted Top-K KNN over stored samples
        - 15% global centroid cosine similarity
        """
        q_dim = q.shape[0]
        q_proj = self.metric_adapter.project(q)
        centroid = spk.get("embedding")
        samples = spk.get("samples") or []
        prototypes = spk.get("prototypes") or []

        proto_sims: list[float] = []
        for pr in prototypes:
            p_vec = pr.get("embedding") if isinstance(pr, dict) else pr
            if p_vec is None:
                continue
            arr = np.asarray(p_vec, dtype=np.float32).reshape(-1)
            if arr.shape[0] == q_dim:
                proto_sims.append(cosine_similarity(q_proj, self.metric_adapter.project(arr)))

        sample_sims: list[float] = []
        for smp in samples:
            arr = np.asarray(smp, dtype=np.float32).reshape(-1)
            if arr.shape[0] == q_dim:
                sample_sims.append(cosine_similarity(q_proj, self.metric_adapter.project(arr)))

        centroid_sim: float | None = None
        if centroid is not None:
            c_arr = np.asarray(centroid, dtype=np.float32).reshape(-1)
            if c_arr.shape[0] == q_dim:
                centroid_sim = cosine_similarity(q_proj, self.metric_adapter.project(c_arr))

        if not proto_sims and not sample_sims and centroid_sim is None:
            return None

        max_proto = max(proto_sims) if proto_sims else None
        knn_score: float | None = None
        if sample_sims:
            sample_sims.sort(reverse=True)
            k_sims = sample_sims[:top_k]
            weights = np.linspace(1.0, 0.5, num=len(k_sims), dtype=np.float32)
            knn_score = float(np.sum(np.asarray(k_sims, dtype=np.float32) * weights) / np.sum(weights))

        # Dynamically normalize weights across available signals
        parts: list[tuple[float, float]] = []
        if max_proto is not None:
            parts.append((0.50, max_proto))
        if knn_score is not None:
            parts.append((0.35, knn_score))
        if centroid_sim is not None:
            parts.append((0.15, centroid_sim))

        w_sum = sum(w for w, _ in parts)
        return float(sum(w * v for w, v in parts) / w_sum)

    def match_speaker_knn(
        self,
        embedding: list[float] | None,
        candidate_speakers: list[dict[str, Any]],
        threshold: float = 0.48,
        top_k: int = 5,
    ) -> tuple[dict[str, Any] | None, float]:
        """
        Global speaker matching via Multi-Prototype + Top-K KNN + Centroid,
        evaluating each speaker against its personalized adaptive threshold (if learned).
        """
        if embedding is None or not candidate_speakers:
            return None, 0.0

        q = np.asarray(embedding, dtype=np.float32).reshape(-1)
        best_spk = None
        best_score = -1.0
        best_margin = -1e9
        highest_raw_score = 0.0

        for spk in candidate_speakers:
            score = self.score_speaker(q, spk, top_k=top_k)
            if score is None:
                continue
            highest_raw_score = max(highest_raw_score, score)
            spk_thresh = spk.get("match_threshold")
            eff_thresh = float(spk_thresh) if spk_thresh is not None else float(threshold)
            if score >= eff_thresh:
                margin = score - eff_thresh
                # Prefer highest absolute score (tie-break by margin above adaptive threshold)
                if score > best_score or (abs(score - best_score) < 1e-4 and margin > best_margin):
                    best_score = score
                    best_margin = margin
                    best_spk = spk

        if best_spk is not None:
            return best_spk, float(best_score)
        return None, float(max(0.0, highest_raw_score))

    def match_enrolled_speaker(
        self,
        embedding: list[float] | None,
        enrolled_speakers: list[dict[str, Any]],
        threshold: float = 0.48,
    ) -> tuple[dict[str, Any] | None, float]:
        return self.match_speaker_knn(embedding, enrolled_speakers, threshold=threshold, top_k=5)

    def cluster_unknown_embeddings(
        self,
        embeddings: list[list[float]],
        distance_threshold: float = 0.52,
    ) -> list[int]:
        n = len(embeddings)
        if n == 0:
            return []
        if n == 1:
            return [0]

        X = np.asarray(embeddings, dtype=np.float32)
        X = self.metric_adapter.project_batch(X)

        clustering = AgglomerativeClustering(
            n_clusters=None,
            metric="cosine",
            linkage="average",
            distance_threshold=distance_threshold,
        )
        raw_labels = clustering.fit_predict(X).tolist()

        mapping: dict[int, int] = {}
        ordered: list[int] = []
        for lbl in raw_labels:
            if lbl not in mapping:
                mapping[lbl] = len(mapping)
            ordered.append(mapping[lbl])
        return ordered


speaker_engine = SpeakerEngine()
