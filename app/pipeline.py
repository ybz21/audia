from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

from app import db
from app.asr_engine import asr_engine
from app.audio_enhance import audio_enhancer
from app.audio_utils import TARGET_SR, convert_to_wav_16k, load_audio_16k, save_audio_snippet
from app.config import SNIPPET_DIR, UPLOAD_DIR
from app.speaker_engine import speaker_engine


def process_uploaded_audio(
    raw_file_path: Path,
    title: str,
    recorded_date: str | None = None,
    recording_id: str | None = None,
) -> dict[str, Any]:
    """
    Full offline pipeline for an uploaded audio file:
    1. Convert to 16kHz mono WAV
    2. Apply audio denoising & speech enhancement (GTCRN + HPF + AGC) when enabled
    3. Run Qwen3-ASR-0.6B (or Whisper fallback) to get timestamped segments
    4. Extract 704-dim dual-model voiceprint embeddings (ERes2Net-Large + CAM++ Advanced)
    5. Global Top-K KNN matching:
       a) Match enrolled (identified) speakers across all recordings first
       b) Match existing global unidentified speakers ('说话人 N') from earlier recordings
       c) Cluster remaining unseen speakers and assign globally sequential '说话人 M'
    6. Save preview audio snippets & persist all segments to SQLite
    """
    rec_id = recording_id or db.new_id("rec_")
    wav_path = UPLOAD_DIR / f"{rec_id}.wav"

    db.create_recording(
        title=title,
        source_type="upload",
        audio_path=str(wav_path),
        duration_sec=0.0,
        status="processing",
        recorded_date=recorded_date,
        recording_id=rec_id,
    )

    try:
        duration = convert_to_wav_16k(raw_file_path, wav_path)
        audio, sr = load_audio_16k(wav_path)

        settings = db.get_settings()
        match_threshold = float(settings.get("speaker_match_threshold", "0.56"))
        cluster_threshold = float(settings.get("cluster_distance_threshold", "0.46"))
        enable_enhance = settings.get("enable_audio_enhancement", "true").lower() != "false"
        language = settings.get("whisper_language", "")

        if enable_enhance:
            audio = audio_enhancer.enhance(audio, sr=sr)
            sf.write(str(wav_path), audio, sr, subtype="PCM_16")

        asr_segments, meta = asr_engine.transcribe_array(audio, language=language, vad_filter=True)

        # Global speaker pools with multi-sample KNN vectors
        enrolled_speakers = db.list_speakers_with_samples(enrolled_only=True)
        global_unknown_speakers = db.list_speakers_with_samples(enrolled_only=False)
        global_unknown_threshold = max(match_threshold, 1.0 - cluster_threshold)

        seg_records: list[dict[str, Any]] = []
        unknown_indices: list[int] = []
        unknown_embeddings: list[list[float]] = []

        for idx, seg in enumerate(asr_segments):
            s_idx = max(0, int(seg.start * sr))
            e_idx = min(len(audio), int(seg.end * sr))
            clip = audio[s_idx:e_idx]
            emb = speaker_engine.extract_embedding(clip, sr=sr)

            # 1) Try global enrolled speakers via Top-K KNN
            matched_spk, score = speaker_engine.match_speaker_knn(
                emb, enrolled_speakers, threshold=match_threshold, top_k=5
            )

            # 2) If not enrolled, try matching existing global unidentified speakers across past recordings!
            if matched_spk is None and emb is not None and global_unknown_speakers:
                matched_spk, score = speaker_engine.match_speaker_knn(
                    emb, global_unknown_speakers, threshold=global_unknown_threshold, top_k=5
                )
                if matched_spk is not None and score >= global_unknown_threshold + 0.04:
                    # Enrich that global speaker's sample bank
                    db.add_speaker_samples(
                        matched_spk["id"], [emb], source_recording_id=rec_id
                    )

            seg_info = {
                "seq_index": idx + 1,
                "start_sec": seg.start,
                "end_sec": seg.end,
                "text": seg.text,
                "embedding": emb,
                "speaker_id": matched_spk["id"] if matched_spk else None,
                "speaker_label": matched_spk["name"] if matched_spk else "",
                "confidence": score if matched_spk else 0.0,
                "cluster_idx": None,
            }
            if matched_spk is None and emb is not None:
                unknown_indices.append(idx)
                unknown_embeddings.append(emb)
            seg_records.append(seg_info)

        # 3) Cluster genuinely unseen speakers and assign globally sequential speaker numbers
        if unknown_embeddings:
            cluster_labels = speaker_engine.cluster_unknown_embeddings(
                unknown_embeddings, distance_threshold=cluster_threshold
            )
            cluster_to_seg_indices: dict[int, list[int]] = {}
            for seg_idx, clbl in zip(unknown_indices, cluster_labels):
                seg_records[seg_idx]["cluster_idx"] = clbl
                cluster_to_seg_indices.setdefault(clbl, []).append(seg_idx)

            next_global_num = db.next_global_unknown_speaker_index()
            for offset, clbl in enumerate(sorted(cluster_to_seg_indices.keys())):
                seg_idxs = cluster_to_seg_indices[clbl]
                embs = [seg_records[i]["embedding"] for i in seg_idxs if seg_records[i]["embedding"] is not None]
                centroid = np.mean(np.asarray(embs, dtype=np.float32), axis=0).tolist()

                best_seg = max(
                    (seg_records[i] for i in seg_idxs),
                    key=lambda x: x["end_sec"] - x["start_sec"],
                )
                spk_num = next_global_num + offset
                snippet_path = SNIPPET_DIR / f"{rec_id}_spk{spk_num}.wav"
                save_audio_snippet(
                    audio,
                    sr,
                    best_seg["start_sec"],
                    best_seg["end_sec"],
                    snippet_path,
                )

                spk = db.create_speaker(
                    name=f"说话人 {spk_num}",
                    is_enrolled=False,
                    is_self=False,
                    embedding=centroid,
                    sample_audio_path=str(snippet_path),
                    source_recording_id=rec_id,
                )
                # Store individual segment embeddings as samples for better future KNN
                if len(embs) > 1:
                    db.add_speaker_samples(
                        spk["id"], embs[:10], audio_path=str(snippet_path), source_recording_id=rec_id
                    )

                for i in seg_idxs:
                    seg_records[i]["speaker_id"] = spk["id"]
                    seg_records[i]["speaker_label"] = spk["name"]

        # 4) Handle very short segments whose embedding was None (inherit neighbor speaker)
        fallback_spk: dict[str, Any] | None = None
        for i, item in enumerate(seg_records):
            if item["speaker_id"] is None:
                neighbor = None
                for j in range(i - 1, -1, -1):
                    if seg_records[j]["speaker_id"] is not None:
                        neighbor = seg_records[j]
                        break
                if neighbor is None:
                    for j in range(i + 1, len(seg_records)):
                        if seg_records[j]["speaker_id"] is not None:
                            neighbor = seg_records[j]
                            break
                if neighbor is not None:
                    item["speaker_id"] = neighbor["speaker_id"]
                    item["speaker_label"] = neighbor["speaker_label"]
                else:
                    if fallback_spk is None:
                        num = db.next_global_unknown_speaker_index()
                        fallback_spk = db.create_speaker(
                            name=f"说话人 {num}",
                            is_enrolled=False,
                            is_self=False,
                            source_recording_id=rec_id,
                        )
                    item["speaker_id"] = fallback_spk["id"]
                    item["speaker_label"] = fallback_spk["name"]

        # 5) Persist all segments
        for item in seg_records:
            db.add_segment(
                recording_id=rec_id,
                seq_index=item["seq_index"],
                start_sec=item["start_sec"],
                end_sec=item["end_sec"],
                text=item["text"],
                speaker_id=item["speaker_id"],
                speaker_label=item["speaker_label"],
                confidence=item["confidence"],
                embedding=item["embedding"],
            )

        # 6) Time-proximity speaker smoothing & adjacent same-speaker turn merging
        db.smooth_and_merge_recording_segments(rec_id)

        db.update_recording(
            rec_id,
            duration_sec=duration,
            status="ready",
            language=meta.get("language", "zh"),
        )
        return db.get_recording(rec_id, include_segments=True)

    except Exception as exc:
        db.update_recording(rec_id, status="error", error_message=str(exc))
        raise
