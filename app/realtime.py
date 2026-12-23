from dataclasses import dataclass, field
import wave
from pathlib import Path
from typing import Any

import numpy as np

from app import db
from app.asr_engine import asr_engine
from app.audio_enhance import audio_enhancer
from app.audio_utils import TARGET_SR, save_audio_snippet
from app.config import SNIPPET_DIR, UPLOAD_DIR
from app.speaker_engine import speaker_engine
from app.srt_utils import format_srt_block

CHANNEL_LOCAL = 0   # 0x00: 本地麦克风轨 (Mic / Self)
CHANNEL_REMOTE = 1  # 0x01: 系统/会议远端轨 (System / Loopback)


@dataclass
class _ChannelState:
    """Independent VAD, timestamp, speaker continuity, and PCM capture state for one audio track."""

    channel: int
    total_samples: int = 0
    buffer: list[np.ndarray] = field(default_factory=list)
    buffer_start_sample: int = 0
    in_speech: bool = False
    silence_samples: int = 0
    last_speaker: dict[str, Any] | None = None
    pcm_path: Path | None = None
    pcm_file: Any = None


class RealtimeSession:
    """
    Manages a live recording session over WebSocket:
    - Legacy single-channel mode (dual_channel=False): accepts raw 16kHz Int16 mono PCM frames
    - Dual-channel mode (dual_channel=True): accepts binary frames prefixed with 1-byte channel ID
      (0x00 = local mic track, 0x01 = system/meeting remote track), maintaining independent
      VAD buffers, timestamps, and channel-aware speaker attribution:
        * Channel 0 prioritizes enrolled speaker with is_self=1 (falls back to normal recognition)
        * Channel 1 matches & clusters strictly within remote speaker pool (excluding is_self=1)
    - Appends continuously to a persistent WAV file
    - Denoises & enhances speech chunks (GTCRN + HPF + AGC) when enabled
    - Runs Qwen3-ASR-0.6B + 704-dim dual-model voiceprint KNN matching
    - Emits real-time SRT subtitle events
    """

    def __init__(
        self,
        title: str | None = None,
        recorded_date: str | None = None,
        dual_channel: bool = False,
    ):
        self.recording_id = db.new_id("rec_")
        self.wav_path: Path = UPLOAD_DIR / f"{self.recording_id}.wav"
        self.title = (title or "").strip() or db.now_iso().replace("T", " ")
        self.recorded_date = recorded_date or db.today_str()
        self.dual_channel = bool(dual_channel)

        db.create_recording(
            title=self.title,
            source_type="realtime",
            audio_path=str(self.wav_path),
            duration_sec=0.0,
            status="recording",
            recorded_date=self.recorded_date,
            recording_id=self.recording_id,
        )

        self.wav_path.parent.mkdir(parents=True, exist_ok=True)
        self._wf: wave.Wave_write | None = None
        self._channels: dict[int, _ChannelState] = {}

        if self.dual_channel:
            for ch in (CHANNEL_LOCAL, CHANNEL_REMOTE):
                pcm_path = UPLOAD_DIR / f"{self.recording_id}_ch{ch}.pcm"
                self._channels[ch] = _ChannelState(
                    channel=ch,
                    pcm_path=pcm_path,
                    pcm_file=open(pcm_path, "wb"),
                )
        else:
            self._wf = wave.open(str(self.wav_path), "wb")
            self._wf.setnchannels(1)
            self._wf.setsampwidth(2)  # int16
            self._wf.setframerate(TARGET_SR)

        settings = db.get_settings()
        self.match_threshold = float(settings.get("speaker_match_threshold", "0.56"))
        self.cluster_distance_threshold = float(settings.get("cluster_distance_threshold", "0.46"))
        self.enable_enhance = settings.get("enable_audio_enhancement", "true").lower() != "false"
        self.language = settings.get("whisper_language", "")

        # Load global speaker pools with multi-sample KNN vectors
        self.enrolled_speakers: list[dict[str, Any]] = []
        self.global_unknown_speakers: list[dict[str, Any]] = []
        self.refresh_enrolled_speakers()

        self.total_samples = 0
        self.seq_index = 0
        self._last_speaker: dict[str, Any] | None = None

        # Speech buffering state (used in legacy single-channel mode)
        self.buffer: list[np.ndarray] = []
        self.buffer_start_sample = 0
        self.in_speech = False
        self.silence_samples = 0

        # VAD parameters
        self.rms_threshold = 0.012
        self.min_speech_sec = 0.7
        self.silence_commit_sec = 0.85
        self.max_chunk_sec = 7.0

    def refresh_enrolled_speakers(self) -> None:
        self.enrolled_speakers = db.list_speakers_with_samples(enrolled_only=True)
        self.global_unknown_speakers = db.list_speakers_with_samples(enrolled_only=False)

    def _get_self_speaker(self) -> dict[str, Any] | None:
        for spk in self.enrolled_speakers:
            if spk.get("is_self"):
                return spk
        return None

    def _assign_speaker(
        self, audio_chunk: np.ndarray, channel: int | None = None
    ) -> tuple[dict[str, Any], float, list[float] | None, bool]:
        emb = speaker_engine.extract_embedding(audio_chunk, sr=TARGET_SR)
        ch_state = self._channels.get(channel) if channel is not None else None

        # Channel 0 (Local Mic): prioritize enrolled speaker marked is_self=1
        if channel == CHANNEL_LOCAL:
            self_spk = self._get_self_speaker()
            if self_spk is not None:
                score = 1.0
                if emb is not None:
                    _, sim = speaker_engine.match_speaker_knn(
                        emb, [self_spk], threshold=-1.0, top_k=5
                    )
                    if sim > 0.0:
                        score = float(sim)
                if ch_state is not None:
                    ch_state.last_speaker = self_spk
                return self_spk, score, emb, True
            # No is_self speaker enrolled -> fall through to normal recognition

        # Select candidate pools: Channel 1 (Remote) excludes is_self=1 to prevent local/remote bleed
        if channel == CHANNEL_REMOTE:
            enrolled_pool = [s for s in self.enrolled_speakers if not s.get("is_self")]
            unknown_pool = [s for s in self.global_unknown_speakers if not s.get("is_self")]
        else:
            enrolled_pool = self.enrolled_speakers
            unknown_pool = self.global_unknown_speakers

        # 1. Match against enrolled (identified) speakers via Top-K KNN
        matched, score = speaker_engine.match_speaker_knn(
            emb, enrolled_pool, threshold=self.match_threshold, top_k=5
        )
        if matched is not None:
            if ch_state is not None:
                ch_state.last_speaker = matched
            else:
                self._last_speaker = matched
            return matched, score, emb, True

        # 2. Match against existing global unidentified speakers (including prior recordings & this session!)
        global_unk_thresh = max(self.match_threshold, 1.0 - self.cluster_distance_threshold)
        if emb is not None and unknown_pool:
            matched_unk, unk_score = speaker_engine.match_speaker_knn(
                emb, unknown_pool, threshold=global_unk_thresh, top_k=5
            )
            if matched_unk is not None:
                matched_unk.setdefault("samples", []).append(emb)
                if unk_score >= global_unk_thresh + 0.03:
                    db.add_speaker_samples(matched_unk["id"], [emb], source_recording_id=self.recording_id)
                if ch_state is not None:
                    ch_state.last_speaker = matched_unk
                else:
                    self._last_speaker = matched_unk
                return matched_unk, unk_score, emb, False

        # 3. Fallback for very short unembeddable utterance
        last_spk = ch_state.last_speaker if ch_state is not None else self._last_speaker
        if emb is None and last_spk is not None:
            if channel != CHANNEL_REMOTE or not last_spk.get("is_self"):
                return last_spk, 0.0, None, bool(last_spk.get("is_enrolled"))

        # 4. Create a new globally sequential speaker '说话人 N'
        spk_num = db.next_global_unknown_speaker_index()
        snippet_path = SNIPPET_DIR / f"{self.recording_id}_live_spk{spk_num}.wav"
        save_audio_snippet(
            audio_chunk, TARGET_SR, 0.0, min(6.0, len(audio_chunk) / TARGET_SR), snippet_path
        )
        spk = db.create_speaker(
            name=f"说话人 {spk_num}",
            is_enrolled=False,
            is_self=False,
            embedding=emb,
            sample_audio_path=str(snippet_path),
            source_recording_id=self.recording_id,
        )
        spk["samples"] = [emb] if emb is not None else []
        self.global_unknown_speakers.append(spk)
        if ch_state is not None:
            ch_state.last_speaker = spk
        else:
            self._last_speaker = spk
        return spk, 0.0, emb, False

    def _process_chunk(
        self, chunk: np.ndarray, start_sample: int, channel: int | None = None
    ) -> list[dict[str, Any]]:
        if len(chunk) < int(TARGET_SR * 0.4):
            return []
        chunk_start_sec = start_sample / TARGET_SR

        if self.enable_enhance:
            chunk = audio_enhancer.enhance(chunk, sr=TARGET_SR)

        asr_segs, _ = asr_engine.transcribe_array(
            chunk, language=self.language, vad_filter=True, beam_size=3
        )
        emitted: list[dict[str, Any]] = []
        for seg in asr_segs:
            abs_start = chunk_start_sec + seg.start
            abs_end = chunk_start_sec + seg.end
            s_i = max(0, int(seg.start * TARGET_SR))
            e_i = min(len(chunk), int(seg.end * TARGET_SR))
            sub_clip = chunk[s_i:e_i] if (e_i - s_i) >= int(TARGET_SR * 0.4) else chunk

            spk, conf, emb, is_known = self._assign_speaker(sub_clip, channel=channel)
            self.seq_index += 1
            saved = db.add_segment(
                recording_id=self.recording_id,
                seq_index=self.seq_index,
                start_sec=abs_start,
                end_sec=abs_end,
                text=seg.text,
                speaker_id=spk["id"],
                speaker_label=spk["name"],
                confidence=conf,
                embedding=emb,
            )
            srt_block = format_srt_block(
                index=self.seq_index,
                start_sec=abs_start,
                end_sec=abs_end,
                text=seg.text,
                speaker_name=spk["name"],
            )
            seg_payload: dict[str, Any] = {
                **saved,
                "speaker_name": spk["name"],
                "speaker_color": spk["color"],
                "speaker_is_enrolled": bool(spk["is_enrolled"]),
                "speaker_is_self": bool(spk["is_self"]),
                "is_known": is_known,
                "srt_block": srt_block,
            }
            if channel is not None:
                seg_payload["channel"] = channel
                seg_payload["channel_role"] = "local" if channel == CHANNEL_LOCAL else "remote"
            emitted.append({"type": "segment", "segment": seg_payload})
        return emitted

    def feed_channel_pcm16(self, channel: int, pcm_bytes: bytes) -> list[dict[str, Any]]:
        """Feed raw 16kHz mono int16 PCM bytes into a specific channel (0=local mic, 1=remote system)."""
        if channel not in self._channels or not pcm_bytes:
            return []
        if len(pcm_bytes) % 2 == 1:
            pcm_bytes = pcm_bytes[:-1]
        if not pcm_bytes:
            return []

        state = self._channels[channel]
        if state.pcm_file is not None:
            state.pcm_file.write(pcm_bytes)

        int16_arr = np.frombuffer(pcm_bytes, dtype=np.int16)
        float_arr = int16_arr.astype(np.float32) / 32768.0
        n = len(float_arr)
        rms = float(np.sqrt(np.mean(float_arr * float_arr))) if n > 0 else 0.0

        chunk_start_sample = state.total_samples
        state.total_samples += n
        self.total_samples = max(s.total_samples for s in self._channels.values())

        events: list[dict[str, Any]] = []
        if rms >= self.rms_threshold:
            if not state.in_speech:
                state.in_speech = True
                state.buffer = [float_arr]
                state.buffer_start_sample = chunk_start_sample
                state.silence_samples = 0
            else:
                state.buffer.append(float_arr)
                state.silence_samples = 0
        else:
            if state.in_speech:
                state.buffer.append(float_arr)
                state.silence_samples += n

        if state.in_speech:
            buf_samples = sum(len(b) for b in state.buffer)
            buf_sec = buf_samples / TARGET_SR
            sil_sec = state.silence_samples / TARGET_SR

            should_commit = (
                (sil_sec >= self.silence_commit_sec and buf_sec >= self.min_speech_sec)
                or buf_sec >= self.max_chunk_sec
            )
            if should_commit:
                full_chunk = np.concatenate(state.buffer, axis=0)
                start_smp = state.buffer_start_sample
                state.buffer = []
                state.in_speech = False
                state.silence_samples = 0
                events.extend(self._process_chunk(full_chunk, start_smp, channel=channel))

        return events

    def feed_pcm16(self, pcm_bytes: bytes) -> list[dict[str, Any]]:
        """
        Feed binary frame from WebSocket:
        - If dual_channel=True: first byte is channel ID (0x00=local mic, 0x01=remote system),
          remaining bytes are 16kHz mono int16 PCM.
        - If dual_channel=False: entire payload is raw 16kHz mono int16 PCM (legacy mode).
        """
        if not pcm_bytes:
            return []
        if self.dual_channel:
            if len(pcm_bytes) < 3:
                return []
            channel = pcm_bytes[0]
            return self.feed_channel_pcm16(channel, pcm_bytes[1:])

        if len(pcm_bytes) % 2 == 1:
            pcm_bytes = pcm_bytes[:-1]
        if not pcm_bytes:
            return []

        if self._wf is not None:
            self._wf.writeframes(pcm_bytes)
        int16_arr = np.frombuffer(pcm_bytes, dtype=np.int16)
        float_arr = int16_arr.astype(np.float32) / 32768.0
        n = len(float_arr)
        rms = float(np.sqrt(np.mean(float_arr * float_arr))) if n > 0 else 0.0

        chunk_start_sample = self.total_samples
        self.total_samples += n

        events: list[dict[str, Any]] = []
        if rms >= self.rms_threshold:
            if not self.in_speech:
                self.in_speech = True
                self.buffer = [float_arr]
                self.buffer_start_sample = chunk_start_sample
                self.silence_samples = 0
            else:
                self.buffer.append(float_arr)
                self.silence_samples = 0
        else:
            if self.in_speech:
                self.buffer.append(float_arr)
                self.silence_samples += n

        if self.in_speech:
            buf_samples = sum(len(b) for b in self.buffer)
            buf_sec = buf_samples / TARGET_SR
            sil_sec = self.silence_samples / TARGET_SR

            should_commit = (
                (sil_sec >= self.silence_commit_sec and buf_sec >= self.min_speech_sec)
                or buf_sec >= self.max_chunk_sec
            )
            if should_commit:
                full_chunk = np.concatenate(self.buffer, axis=0)
                start_smp = self.buffer_start_sample
                self.buffer = []
                self.in_speech = False
                self.silence_samples = 0
                events.extend(self._process_chunk(full_chunk, start_smp))

        return events

    def _mix_dual_channels_to_wav(self) -> None:
        """Mix per-channel temp PCM files into a single persistent 16kHz mono WAV and clean up."""
        pcm_paths: list[Path] = []
        for ch in (CHANNEL_LOCAL, CHANNEL_REMOTE):
            state = self._channels.get(ch)
            if state is None:
                continue
            if state.pcm_file is not None:
                try:
                    state.pcm_file.close()
                except Exception:
                    pass
                state.pcm_file = None
            if state.pcm_path is not None:
                pcm_paths.append(state.pcm_path)

        chunk_samples = TARGET_SR * 10  # 10s streaming mix window to keep RAM bounded
        chunk_bytes = chunk_samples * 2
        readers = []
        try:
            for p in pcm_paths:
                if p.exists() and p.stat().st_size > 0:
                    readers.append(open(p, "rb"))

            with wave.open(str(self.wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(TARGET_SR)
                while readers:
                    arrays: list[np.ndarray] = []
                    max_len = 0
                    for r in readers:
                        raw = r.read(chunk_bytes)
                        if raw:
                            if len(raw) % 2 == 1:
                                raw = raw[:-1]
                            if raw:
                                arr = np.frombuffer(raw, dtype=np.int16).astype(np.int32)
                                arrays.append(arr)
                                if len(arr) > max_len:
                                    max_len = len(arr)
                    if not arrays or max_len == 0:
                        break
                    mixed = np.zeros(max_len, dtype=np.int32)
                    for arr in arrays:
                        mixed[: len(arr)] += arr
                    mixed = np.clip(mixed, -32768, 32767).astype(np.int16)
                    wf.writeframes(mixed.tobytes())
        finally:
            for r in readers:
                try:
                    r.close()
                except Exception:
                    pass
            for p in pcm_paths:
                try:
                    p.unlink(missing_ok=True)
                except Exception:
                    pass

    def finalize(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Flush remaining speech buffer(s), close WAV file, and mark recording ready."""
        events: list[dict[str, Any]] = []

        if self.dual_channel:
            pending = [
                (state.buffer_start_sample, ch, state)
                for ch, state in self._channels.items()
                if state.in_speech and state.buffer
            ]
            pending.sort(key=lambda x: x[0])
            for _, ch, state in pending:
                full_chunk = np.concatenate(state.buffer, axis=0)
                if len(full_chunk) >= int(TARGET_SR * 0.45):
                    events.extend(self._process_chunk(full_chunk, state.buffer_start_sample, channel=ch))
                state.buffer = []
                state.in_speech = False
            self._mix_dual_channels_to_wav()
            self.total_samples = max((s.total_samples for s in self._channels.values()), default=0)
        else:
            if self.in_speech and self.buffer:
                full_chunk = np.concatenate(self.buffer, axis=0)
                if len(full_chunk) >= int(TARGET_SR * 0.45):
                    events.extend(self._process_chunk(full_chunk, self.buffer_start_sample))
                self.buffer = []
                self.in_speech = False

            if self._wf is not None:
                try:
                    self._wf.close()
                except Exception:
                    pass

        duration_sec = self.total_samples / TARGET_SR
        db.smooth_and_merge_recording_segments(self.recording_id)
        db.update_recording(
            self.recording_id,
            duration_sec=duration_sec,
            status="ready",
            language=self.language or "zh",
        )
        rec = db.get_recording(self.recording_id, include_segments=True)
        return events, rec
