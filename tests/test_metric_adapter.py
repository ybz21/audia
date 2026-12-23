import sys
import tempfile
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db, self_learning
from app.metric_adapter import (
    DEFAULT_EMBEDDING_DIM,
    DEFAULT_RANK,
    LowRankResidualAdapter,
    MetricAdapterManager,
    compute_eer,
)
from app.speaker_engine import SpeakerEngine


def _norm(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return (v / n).astype(np.float32) if n > 1e-8 else v.astype(np.float32)


def _populate_synthetic_db(
    db_path: Path,
    dim: int = DEFAULT_EMBEDDING_DIM,
    n_speakers: int = 4,
    samples_per_speaker: int = 14,
    corrupt_confusable: bool = True,
    seed: int = 123,
) -> list[str]:
    """
    Create a temporary DB with synthetic 704-d embeddings where speakers share a strong
    confounding channel direction (simulating room/mic bias) so raw cosine EER is high,
    and a low-rank residual projection can cleanly suppress the channel & separate speakers.
    """
    db.init_db(db_path)
    rng = np.random.default_rng(seed)

    # Shared confounding channel subspace (rank 8) + speaker-specific discriminative subspace
    channel_basis = rng.normal(0, 1, size=(8, dim)).astype(np.float32)
    channel_basis /= np.linalg.norm(channel_basis, axis=1, keepdims=True)

    speaker_dirs = rng.normal(0, 1, size=(n_speakers, dim)).astype(np.float32)
    speaker_dirs /= np.linalg.norm(speaker_dirs, axis=1, keepdims=True)

    speaker_ids: list[str] = []
    for spk_idx in range(n_speakers):
        # First sample to create speaker
        embs = []
        for s_idx in range(samples_per_speaker):
            if corrupt_confusable:
                # Strong shared channel + moderate speaker signal + noise
                ch_coeff = rng.normal(0, 1.35, size=(8,)).astype(np.float32)
                vec = 0.55 * speaker_dirs[spk_idx] + ch_coeff @ channel_basis + 0.12 * rng.normal(0, 1, size=(dim,)).astype(np.float32)
            else:
                # Pure random noise (unlearnable)
                vec = rng.normal(0, 1, size=(dim,)).astype(np.float32)
            embs.append(_norm(vec).tolist())

        spk = db.create_speaker(
            name=f"Speaker_{spk_idx}",
            is_enrolled=True,
            is_self=(spk_idx == 0),
            embedding=embs[0],
            db_path=db_path,
        )
        speaker_ids.append(spk["id"])
        db.add_speaker_samples(spk["id"], embs[1:], db_path=db_path)

    # Add synthetic voiceprint_feedback (must_link and cannot_link)
    for i in range(n_speakers):
        other = (i + 1) % n_speakers
        ch_coeff = rng.normal(0, 1.2, size=(8,)).astype(np.float32)
        fb_vec = _norm(0.55 * speaker_dirs[i] + ch_coeff @ channel_basis + 0.10 * rng.normal(0, 1, size=(dim,)).astype(np.float32))
        with db.get_conn(db_path) as conn:
            conn.execute(
                """
                INSERT INTO voiceprint_feedback
                    (id, feedback_type, query_embedding, target_speaker_id, wrong_speaker_id, original_score, segment_duration, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    db.new_id("fb_"),
                    "must_link",
                    db.json.dumps(fb_vec.tolist()),
                    speaker_ids[i],
                    None,
                    0.42,
                    2.5,
                    db.now_iso(),
                ),
            )
            conn.execute(
                """
                INSERT INTO voiceprint_feedback
                    (id, feedback_type, query_embedding, target_speaker_id, wrong_speaker_id, original_score, segment_duration, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    db.new_id("fb_"),
                    "cannot_link",
                    db.json.dumps(fb_vec.tolist()),
                    speaker_ids[i],
                    speaker_ids[other],
                    0.51,
                    2.5,
                    db.now_iso(),
                ),
            )

    return speaker_ids


def test_identity_initialization_and_eer() -> None:
    model = LowRankResidualAdapter(dim=DEFAULT_EMBEDDING_DIM, rank=DEFAULT_RANK)
    x = torch.randn(6, DEFAULT_EMBEDDING_DIM)
    with torch.no_grad():
        z = model(x)
        x_norm = torch.nn.functional.normalize(x, p=2, dim=-1)
    assert z.shape == x.shape
    assert torch.allclose(z, x_norm, atol=1e-6), "Initial residual adapter must equal exact L2-normalized identity"

    # EER sanity checks
    assert compute_eer(np.array([0.9, 0.85, 0.8]), np.array([0.1, 0.2, 0.15])) == 0.0
    eer_overlap = compute_eer(np.array([0.5, 0.4, 0.6]), np.array([0.5, 0.6, 0.4]))
    assert 0.3 <= eer_overlap <= 0.7


def test_training_shadow_validation_and_inference() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        db_path = tmp_dir / "test.db"
        model_path = tmp_dir / "metric_adapter.pt"

        speaker_ids = _populate_synthetic_db(
            db_path=db_path,
            dim=DEFAULT_EMBEDDING_DIM,
            n_speakers=4,
            samples_per_speaker=14,
            corrupt_confusable=True,
            seed=7,
        )

        adapter = MetricAdapterManager(model_path=model_path, dim=DEFAULT_EMBEDDING_DIM, rank=DEFAULT_RANK)
        assert not adapter.is_active
        assert not model_path.exists()

        res = adapter.train_and_validate(
            db_path=db_path,
            min_samples=40,
            min_speakers=2,
            n_folds=5,
            epochs=60,
            lr=1e-2,
            seed=42,
        )
        assert res["status"] == "promoted", f"Expected promotion on learnable data, got {res}"
        assert res["promoted"] is True
        assert res["new_eer"] < res["old_eer"], f"Expected strict EER drop: {res}"
        assert res["folds"] == 5
        assert model_path.exists(), "Checkpoint must be atomically saved on promotion"
        assert adapter.is_active

        # Reload into a fresh manager and verify torch/numpy parity
        reloaded = MetricAdapterManager(model_path=model_path, dim=DEFAULT_EMBEDDING_DIM, rank=DEFAULT_RANK)
        assert reloaded.is_active
        probe = np.random.default_rng(99).normal(0, 1, size=(DEFAULT_EMBEDDING_DIM,)).astype(np.float32)
        p_np = reloaded.project(probe)
        assert p_np.shape == (DEFAULT_EMBEDDING_DIM,)
        assert abs(float(np.linalg.norm(p_np)) - 1.0) < 1e-5

        ckpt = torch.load(str(model_path), map_location="cpu", weights_only=True)
        torch_mod = LowRankResidualAdapter(dim=DEFAULT_EMBEDDING_DIM, rank=DEFAULT_RANK)
        torch_mod.load_state_dict(ckpt["state_dict"])
        with torch.no_grad():
            p_torch = torch_mod(torch.from_numpy(probe).unsqueeze(0)).squeeze(0).numpy()
        assert np.allclose(p_np, p_torch, atol=1e-5), "NumPy inference and PyTorch forward must match"

        # Mismatched dimension graceful passthrough
        short_vec = _norm(np.ones(512, dtype=np.float32))
        assert np.allclose(reloaded.project(short_vec), short_vec, atol=1e-6)

        # Verify SpeakerEngine uses the metric adapter cleanly
        engine = SpeakerEngine()
        engine.metric_adapter = reloaded
        enrolled = db.list_speakers_with_samples(enrolled_only=True, db_path=db_path)
        query_sample = enrolled[0]["samples"][0]
        matched, score = engine.match_speaker_knn(query_sample, enrolled, threshold=0.3)
        assert matched is not None and matched["id"] == speaker_ids[0]
        assert score > 0.5


def test_shadow_validation_gating_rejects_non_improving() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        db_path = tmp_dir / "noise.db"
        model_path = tmp_dir / "metric_adapter.pt"

        # First create a dummy checkpoint with known sentinel bytes to ensure it is NOT overwritten
        dummy_model = LowRankResidualAdapter(dim=DEFAULT_EMBEDDING_DIM, rank=DEFAULT_RANK)
        torch.save(
            {
                "dim": DEFAULT_EMBEDDING_DIM,
                "rank": DEFAULT_RANK,
                "state_dict": {"U": dummy_model.U.detach(), "V": dummy_model.V.detach()},
                "metadata": {"sentinel": "keep_me"},
            },
            str(model_path),
        )
        old_bytes = model_path.read_bytes()

        # Populate pure random noise (unlearnable, new_eer will not strictly beat old_eer with high margin)
        _populate_synthetic_db(
            db_path=db_path,
            dim=DEFAULT_EMBEDDING_DIM,
            n_speakers=3,
            samples_per_speaker=15,
            corrupt_confusable=False,
            seed=2026,
        )

        adapter = MetricAdapterManager(model_path=model_path, dim=DEFAULT_EMBEDDING_DIM, rank=DEFAULT_RANK)
        assert adapter.metadata.get("sentinel") == "keep_me"

        # Require a positive improvement threshold so noise cannot promote
        res = adapter.train_and_validate(
            db_path=db_path,
            min_samples=40,
            min_speakers=2,
            n_folds=5,
            epochs=20,
            min_improvement=0.05,
            seed=42,
        )
        assert res["promoted"] is False, f"Expected rejection on unlearnable noise, got {res}"
        assert res["status"] == "rejected"
        assert model_path.read_bytes() == old_bytes, "Existing checkpoint must NOT be overwritten when rejected"
        assert adapter.metadata.get("sentinel") == "keep_me"


def test_self_learning_trigger_hook() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        db_path = tmp_dir / "trigger.db"
        model_path = tmp_dir / "metric_adapter.pt"

        _populate_synthetic_db(
            db_path=db_path,
            dim=DEFAULT_EMBEDDING_DIM,
            n_speakers=4,
            samples_per_speaker=12,
            corrupt_confusable=True,
            seed=11,
        )
        adapter = MetricAdapterManager(model_path=model_path, dim=DEFAULT_EMBEDDING_DIM, rank=DEFAULT_RANK)

        # Already has 8 feedback rows (>= 5), so synchronous call should trigger and promote
        res = self_learning.maybe_train_metric_adapter(
            db_path=db_path,
            async_run=False,
            force=False,
            adapter=adapter,
            epochs=50,
        )
        assert res is not None and res["promoted"] is True

        # Immediate second call without new feedback should skip
        res2 = self_learning.maybe_train_metric_adapter(
            db_path=db_path,
            async_run=False,
            force=False,
            adapter=adapter,
        )
        assert res2 is not None and res2["status"] == "skipped"


if __name__ == "__main__":
    test_identity_initialization_and_eer()
    print("[PASS] test_identity_initialization_and_eer")
    test_training_shadow_validation_and_inference()
    print("[PASS] test_training_shadow_validation_and_inference")
    test_shadow_validation_gating_rejects_non_improving()
    print("[PASS] test_shadow_validation_gating_rejects_non_improving")
    test_self_learning_trigger_hook()
    print("[PASS] test_self_learning_trigger_hook")
    print("ALL METRIC ADAPTER TESTS PASSED")
