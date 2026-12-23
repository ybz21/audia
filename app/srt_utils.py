from typing import Any, Iterable


def format_srt_timestamp(seconds: float) -> str:
    if seconds < 0:
        seconds = 0.0
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"


def format_srt_block(
    index: int,
    start_sec: float,
    end_sec: float,
    text: str,
    speaker_name: str | None = None,
) -> str:
    start_ts = format_srt_timestamp(start_sec)
    end_ts = format_srt_timestamp(end_sec)
    clean_text = (text or "").strip()
    if speaker_name:
        line = f"[{speaker_name}] {clean_text}"
    else:
        line = clean_text
    return f"{index}\n{start_ts} --> {end_ts}\n{line}\n"


def segments_to_srt(segments: Iterable[dict[str, Any]], include_speaker: bool = True) -> str:
    blocks = []
    for idx, seg in enumerate(segments, start=1):
        speaker_name = seg.get("speaker_name") if include_speaker else None
        blocks.append(
            format_srt_block(
                index=idx,
                start_sec=float(seg.get("start_sec", 0.0)),
                end_sec=float(seg.get("end_sec", 0.0)),
                text=str(seg.get("text", "")),
                speaker_name=speaker_name,
            )
        )
    return "\n".join(blocks).strip() + ("\n" if blocks else "")
