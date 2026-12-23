import json
import re
from datetime import date, timedelta
from typing import Any

import httpx

from app import db


TODO_PATTERNS = [
    r"(?:我|咱们|我们|待会儿|一会儿|回头|明天|后天|下周|本周|今天下午|今晚|稍后|接下来|后面|记得|需要|得|要|必须|计划|准备|安排|打算)[^。！？\n]{2,60}?(?:完成|处理|跟进|确认|提交|修复|改|写|发|联系|沟通|对齐|整理|调研|测试|上线|部署|同步|核对|评审|review|fix|update|send|check|prepare)[^。！？\n]{0,40}",
    r"(?:待办|TODO|To\s*Do|todo|行动项|Action\s*Item)[:：]?\s*[^。！？\n]{3,80}",
    r"(?:帮我|请你|麻烦|你来|负责)[^。！？\n]{3,60}",
]

SCHEDULE_PATTERNS = [
    r"(?:今天|明天|后天|本周|下周|周[一二三四五六日天]|\d{1,2}月\d{1,2}[日号]|上午|下午|晚上|\d{1,2}点)[^。！？\n]{0,30}?(?:开会|会议|评审会|对齐会|碰头|讨论会|演示|汇报|拜访|出差|约|沟通会|面试|培训|例会|复盘会|沟通)[^。！？\n]{0,40}",
    r"(?:约一下|定在|安排在|时间定在)[^。！？\n]{2,60}",
]

MILESTONE_PATTERNS = [
    r"(?:节点|里程碑|截止|deadline|DDL|封板|提测|发版|上线|交付|验收|评审通过|正式发布|切换)[^。！？\n]{0,50}",
    r"(?:本周五|下周一|月底前|\d{1,2}月\d{1,2}[日号]|周[一二三四五六日天]前?)[^。！？\n]{1,30}?(?:之前|前必须|完成交付|上线|发布|验收|封板|提测|截止)[^。！？\n]{0,30}",
]

DONE_PATTERNS = [
    r"(?:我已经|我今天|我刚才|刚才|今天|刚刚|已经|完成了|做完了|搞定了|修好了|上线了|提交了|整理好了|写完了|跑通了|推进了|解决了|完成了)[^。！？\n]{3,80}",
    r"(?:已完成|已处理|已解决|已修复|已上线|已提交|已确认|done|finished|completed)[^。！？\n]{2,80}",
]

DUE_REGEX = re.compile(
    r"(今天上午|今天下午|今天下班前|今晚|今天内|明天上午|明天下午|明天|后天|本周五|本周内|这周|下周一|下周|月底前|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}月\d{1,2}[日号](?:上午|下午|晚上|\d{1,2}点\d{0,2}分?)?|周五前|周[一二三四五六日天](?:上午|下午|晚上|\d{1,2}点)?)"
)

HIGH_PRIORITY_WORDS = ("紧急", "尽快", "马上", "立刻", "今天内", "下班前", "阻塞", "线上", "故障", "bug", "BUG", "务必", "优先")


def _resolve_target_date(base_date_str: str, hint: str) -> str:
    """Resolve relative or explicit Chinese date hints into YYYY-MM-DD relative to base_date_str."""
    try:
        base = date.fromisoformat(base_date_str)
    except Exception:
        base = date.today()
    text = (hint or "").strip()
    if not text:
        return base.isoformat()
    m_iso = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m_iso:
        try:
            return date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))).isoformat()
        except Exception:
            pass
    m_cn = re.search(r"(\d{1,2})月(\d{1,2})[日号]", text)
    if m_cn:
        try:
            cand = date(base.year, int(m_cn.group(1)), int(m_cn.group(2)))
            return cand.isoformat()
        except Exception:
            pass
    if "后天" in text:
        return (base + timedelta(days=2)).isoformat()
    if "明天" in text:
        return (base + timedelta(days=1)).isoformat()
    if "今天" in text or "今晚" in text:
        return base.isoformat()
    return base.isoformat()


def _clean_sentence(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ，,。.;；:：-")
    return s


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"[。！？!?;\n]+", text)
    return [_clean_sentence(p) for p in parts if len(_clean_sentence(p)) >= 4]


def _detect_self_speaker_names() -> set[str]:
    speakers = db.list_speakers(enrolled_only=False)
    names = {s["name"] for s in speakers if s.get("is_self")}
    names.update({"我", "本人", "Me", "me"})
    return names


def _build_transcript_context(report_date: str) -> tuple[list[dict[str, Any]], str, set[str]]:
    recordings = db.list_recordings(recorded_date=report_date)
    self_names = _detect_self_speaker_names()
    detailed_recs: list[dict[str, Any]] = []
    lines: list[str] = []

    for rec in reversed(recordings):
        full_rec = db.get_recording(rec["id"], include_segments=True)
        if not full_rec or not full_rec.get("segments"):
            continue
        detailed_recs.append(full_rec)
        lines.append(f"### 录音：{full_rec['title']}（{full_rec['created_at'][11:16]}）")
        for seg in full_rec["segments"]:
            spk = seg.get("speaker_name") or seg.get("speaker_label") or "说话人"
            tag = f"{spk}(本人)" if (seg.get("speaker_is_self") or spk in self_names) else spk
            lines.append(f"- [{tag}] {seg['text']}")
        lines.append("")

    return detailed_recs, "\n".join(lines).strip(), self_names


def _render_markdown(
    report_date: str,
    summary: str,
    completed_work: list[dict[str, Any]],
    key_discussions: list[dict[str, Any]],
    todos: list[dict[str, Any]],
) -> str:
    md = [f"# 工作日报（{report_date}）", ""]
    md.append("## 一、今日概述")
    md.append(summary or "今日暂无足够录音内容生成概述。")
    md.append("")

    md.append("## 二、我今天完成了什么")
    if completed_work:
        for item in completed_work:
            src = f" *（来源：{item['source']}）*" if item.get("source") else ""
            md.append(f"- {item['content']}{src}")
    else:
        md.append("- 暂无明确记录的已完成事项。")
    md.append("")

    md.append("## 三、重要讨论与会议要点")
    if key_discussions:
        for item in key_discussions:
            spks = f"（参与：{item['speakers']}）" if item.get("speakers") else ""
            md.append(f"- **{item.get('topic', '讨论')}**{spks}：{item['content']}")
    else:
        md.append("- 暂无记录。")
    md.append("")

    md.append("## 四、我的待办事项（To Do）")
    my_todos = [t for t in todos if t.get("is_mine", True)]
    other_todos = [t for t in todos if not t.get("is_mine", True)]
    if my_todos:
        for t in my_todos:
            pri = {"high": "高", "medium": "中", "low": "低"}.get(t.get("priority", "medium"), "中")
            due = f" | 截止：{t['due_hint']}" if t.get("due_hint") else ""
            md.append(f"- [ ] [{pri}] {t['title']}{due}")
    else:
        md.append("- 暂无待办事项。")

    if other_todos:
        md.append("")
        md.append("## 五、他人跟进事项")
        for t in other_todos:
            due = f" | 截止：{t['due_hint']}" if t.get("due_hint") else ""
            md.append(f"- [ ] @{t.get('assignee', '同事')}：{t['title']}{due}")

    return "\n".join(md).strip() + "\n"


def _generate_local(report_date: str, detailed_recs: list[dict[str, Any]], self_names: set[str]) -> dict[str, Any]:
    completed_work: list[dict[str, Any]] = []
    key_discussions: list[dict[str, Any]] = []
    todos: list[dict[str, Any]] = []

    seen_done: set[str] = set()
    seen_todos: set[str] = set()

    total_segs = 0
    all_speakers: set[str] = set()

    for rec in detailed_recs:
        rec_speakers: list[str] = []
        rec_highlights: list[str] = []

        for seg in rec["segments"]:
            total_segs += 1
            spk = seg.get("speaker_name") or seg.get("speaker_label") or "说话人"
            is_self = bool(seg.get("speaker_is_self")) or spk in self_names
            all_speakers.add(spk)
            if spk not in rec_speakers:
                rec_speakers.append(spk)

            for sent in _split_sentences(seg["text"]):
                # 1. Check To-Do patterns
                matched_todo = False
                for pat in TODO_PATTERNS:
                    m = re.search(pat, sent, re.IGNORECASE)
                    if m:
                        candidate = _clean_sentence(m.group(0))
                        # Normalize prefix
                        candidate = re.sub(r"^(?:待办|TODO|To\s*Do|行动项)[:：]?\s*", "", candidate, flags=re.I)
                        if len(candidate) >= 4 and candidate not in seen_todos:
                            seen_todos.add(candidate)
                            due_m = DUE_REGEX.search(sent)
                            due_hint = due_m.group(1) if due_m else ""
                            priority = "high" if any(w in sent for w in HIGH_PRIORITY_WORDS) else "medium"

                            # Infer assignee: if spoken by self or addressed to self ("我来/帮我/你来" from other)
                            is_mine = is_self
                            assignee = spk if is_self else spk
                            if not is_self and re.search(r"(?:你来|请你|麻烦你|交给你|你负责|你这边)", sent):
                                is_mine = True
                                assignee = "我"
                            elif is_self and re.search(r"(?:你来|请你|麻烦你|交给你|你负责)", sent):
                                is_mine = False
                                others = [x for x in rec_speakers if x not in self_names]
                                assignee = others[0] if others else "同事"
                            elif is_self:
                                is_mine = True
                                assignee = spk

                            todos.append(
                                {
                                    "item_type": "todo",
                                    "recording_id": rec["id"],
                                    "source_recording_title": rec["title"],
                                    "source_start_sec": round(float(seg.get("start_sec", 0.0)), 2),
                                    "source_end_sec": round(float(seg.get("end_sec", 0.0)), 2),
                                    "report_date": _resolve_target_date(report_date, due_hint),
                                    "title": candidate,
                                    "assignee": assignee,
                                    "is_mine": is_mine,
                                    "priority": priority,
                                    "due_hint": due_hint,
                                    "source_quote": f"[{spk}] {sent}",
                                }
                            )
                            matched_todo = True
                        break

                # 1b. Check Schedule patterns
                for pat in SCHEDULE_PATTERNS:
                    m = re.search(pat, sent, re.IGNORECASE)
                    if m:
                        candidate = _clean_sentence(m.group(0))
                        if len(candidate) >= 4 and f"sch:{candidate}" not in seen_todos:
                            seen_todos.add(f"sch:{candidate}")
                            due_m = DUE_REGEX.search(sent)
                            due_hint = due_m.group(1) if due_m else ""
                            todos.append(
                                {
                                    "item_type": "schedule",
                                    "recording_id": rec["id"],
                                    "source_recording_title": rec["title"],
                                    "source_start_sec": round(float(seg.get("start_sec", 0.0)), 2),
                                    "source_end_sec": round(float(seg.get("end_sec", 0.0)), 2),
                                    "report_date": _resolve_target_date(report_date, due_hint),
                                    "title": candidate,
                                    "assignee": "、".join(rec_speakers[:4]) or spk,
                                    "is_mine": True,
                                    "priority": "medium",
                                    "due_hint": due_hint,
                                    "scheduled_time": due_hint,
                                    "source_quote": f"[{spk}] {sent}",
                                }
                            )
                        break

                # 1c. Check Milestone patterns
                for pat in MILESTONE_PATTERNS:
                    m = re.search(pat, sent, re.IGNORECASE)
                    if m:
                        candidate = _clean_sentence(sent)[:60]
                        if len(candidate) >= 5 and f"ms:{candidate}" not in seen_todos:
                            seen_todos.add(f"ms:{candidate}")
                            due_m = DUE_REGEX.search(sent)
                            due_hint = due_m.group(1) if due_m else ""
                            todos.append(
                                {
                                    "item_type": "milestone",
                                    "recording_id": rec["id"],
                                    "source_recording_title": rec["title"],
                                    "source_start_sec": round(float(seg.get("start_sec", 0.0)), 2),
                                    "source_end_sec": round(float(seg.get("end_sec", 0.0)), 2),
                                    "report_date": _resolve_target_date(report_date, due_hint),
                                    "title": candidate,
                                    "assignee": "我" if is_self else spk,
                                    "is_mine": is_self,
                                    "priority": "high",
                                    "due_hint": due_hint,
                                    "scheduled_time": due_hint,
                                    "source_quote": f"[{spk}] {sent}",
                                }
                            )
                        break

                # 2. Check Completed Work patterns (prioritize self or general progress)
                if not matched_todo:
                    for pat in DONE_PATTERNS:
                        m = re.search(pat, sent, re.IGNORECASE)
                        if m:
                            content = _clean_sentence(sent)
                            if content not in seen_done:
                                seen_done.add(content)
                                completed_work.append(
                                    {
                                        "content": f"{content}" if is_self else f"[{spk}] {content}",
                                        "source": rec["title"],
                                        "is_mine": is_self,
                                    }
                                )
                            break

                if len(rec_highlights) < 3 and len(sent) >= 8:
                    rec_highlights.append(f"[{spk}] {sent}")

        if rec_highlights:
            key_discussions.append(
                {
                    "topic": rec["title"],
                    "speakers": "、".join(rec_speakers),
                    "content": "；".join(rec_highlights),
                }
            )

    # If no explicit completed work matched, summarize self-spoken key sentences
    if not completed_work and detailed_recs:
        for rec in detailed_recs:
            for seg in rec["segments"]:
                spk = seg.get("speaker_name") or seg.get("speaker_label") or "说话人"
                is_self = bool(seg.get("speaker_is_self")) or spk in self_names
                if is_self and len(seg["text"].strip()) >= 8:
                    completed_work.append(
                        {"content": seg["text"].strip(), "source": rec["title"], "is_mine": True}
                    )
                    if len(completed_work) >= 5:
                        break

    summary = (
        f"{report_date} 共处理 {len(detailed_recs)} 段录音、{total_segs} 条语音字幕，"
        f"涉及说话人：{'、'.join(sorted(all_speakers)) or '无'}；"
        f"整理出 {len(completed_work)} 项工作进展与 {len(todos)} 项待办事项。"
    )
    markdown = _render_markdown(report_date, summary, completed_work, key_discussions, todos)
    return {
        "summary": summary,
        "completed_work": completed_work,
        "key_discussions": key_discussions,
        "todos": todos,
        "markdown": markdown,
        "generator_mode": "local",
    }


def _generate_with_llm(
    report_date: str,
    transcript_text: str,
    base_url: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"

    system_prompt = (
        "你是一位高效的中文个人工作助理。请根据用户今天的多段录音转写内容（含说话人标识，带(本人)标记的即为用户本人），"
        "整理出清晰、准确、可直接使用的工作日报、待办事项、日程安排与关键时间节点。\n"
        "请严格返回合法 JSON，不要输出多余说明文字，JSON 格式如下：\n"
        "{\n"
        '  "summary": "2-3句话概括今天整体工作情况",\n'
        '  "completed_work": [{"content": "具体完成了什么", "source": "来源录音名", "is_mine": true}],\n'
        '  "key_discussions": [{"topic": "讨论主题", "speakers": "参与人", "content": "核心结论与要点"}],\n'
        '  "todos": [\n'
        '    {"item_type": "todo|schedule|milestone", "title": "清晰可执行的待办/日程/关键节点", "assignee": "我或具体人名", "is_mine": true, '
        '"priority": "high|medium|low", "due_hint": "时间或截止提示", "scheduled_time": "日程或节点时间", "target_date": "YYYY-MM-DD或空字符串", "source_quote": "原话摘要"}\n'
        "  ]\n"
        "}"
    )

    payload = {
        "model": model or "gpt-4o-mini",
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"日期：{report_date}\n\n以下是今日全部录音转写：\n\n{transcript_text}"},
        ],
    }

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    with httpx.Client(timeout=60.0) as client:
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()

    content = data["choices"][0]["message"]["content"].strip()
    # Strip <think>...</think> reasoning blocks if present (e.g. Qwen reasoning models)
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
    # Strip markdown code fences if present
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    # Extract outermost JSON object if surrounded by prose
    first_brace = content.find("{")
    last_brace = content.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        content = content[first_brace : last_brace + 1]
    parsed = json.loads(content)

    summary = str(parsed.get("summary", ""))
    completed_work = list(parsed.get("completed_work", []))
    key_discussions = list(parsed.get("key_discussions", []))
    raw_todos = list(parsed.get("todos", []))
    todos: list[dict[str, Any]] = []
    for item in raw_todos:
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            continue
        due_hint = str(item.get("due_hint") or "").strip()
        sched_time = str(item.get("scheduled_time") or due_hint).strip()
        t_date = str(item.get("target_date") or "").strip() or _resolve_target_date(report_date, due_hint or sched_time)
        todos.append(
            {
                **item,
                "item_type": str(item.get("item_type") or "todo").strip().lower(),
                "due_hint": due_hint,
                "scheduled_time": sched_time,
                "report_date": t_date,
            }
        )
    markdown = _render_markdown(report_date, summary, completed_work, key_discussions, todos)
    return {
        "summary": summary,
        "completed_work": completed_work,
        "key_discussions": key_discussions,
        "todos": todos,
        "markdown": markdown,
        "generator_mode": f"llm:{model}",
    }


def generate_daily_report(report_date: str | None = None) -> dict[str, Any]:
    target_date = report_date or db.today_str()
    detailed_recs, transcript_text, self_names = _build_transcript_context(target_date)

    if not detailed_recs:
        empty_md = _render_markdown(target_date, f"{target_date} 暂无录音记录。", [], [], [])
        report = db.save_daily_report(
            report_date=target_date,
            summary=f"{target_date} 暂无录音记录，请先上传音频或进行实时录音。",
            completed_work=[],
            key_discussions=[],
            markdown=empty_md,
            generator_mode="local",
        )
        return {"report": report, "todos": db.list_todos(report_date=target_date)}

    settings = db.get_settings()
    llm_base_url = (settings.get("llm_base_url") or "").strip()
    llm_api_key = (settings.get("llm_api_key") or "").strip()
    llm_model = (settings.get("llm_model") or "gpt-4o-mini").strip()

    result: dict[str, Any] | None = None
    if llm_base_url:
        try:
            result = _generate_with_llm(target_date, transcript_text, llm_base_url, llm_api_key, llm_model)
        except Exception:
            result = None

    if result is None:
        result = _generate_local(target_date, detailed_recs, self_names)

    report = db.save_daily_report(
        report_date=target_date,
        summary=result["summary"],
        completed_work=result["completed_work"],
        key_discussions=result["key_discussions"],
        markdown=result["markdown"],
        generator_mode=result["generator_mode"],
    )
    todos = db.replace_generated_todos(target_date, result["todos"])
    return {"report": report, "todos": todos}


def _format_mmss(sec: float) -> str:
    s = max(0, int(sec or 0))
    m, r = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{r:02d}" if h > 0 else f"{m:02d}:{r:02d}"


def _resolve_citations(
    raw_refs: Any,
    seg_by_seq: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    if not isinstance(raw_refs, list):
        return []
    seen: set[int] = set()
    resolved: list[dict[str, Any]] = []
    for ref in raw_refs:
        seq: int | None = None
        if isinstance(ref, int):
            seq = ref
        elif isinstance(ref, str):
            m = re.search(r"\d+", ref)
            if m:
                seq = int(m.group(0))
        elif isinstance(ref, dict) and ref.get("seq_index") is not None:
            try:
                seq = int(ref["seq_index"])
            except Exception:
                seq = None
        if seq is None or seq in seen or seq not in seg_by_seq:
            continue
        seen.add(seq)
        seg = seg_by_seq[seq]
        resolved.append(
            {
                "seq_index": seq,
                "start_sec": round(float(seg.get("start_sec", 0.0)), 2),
                "end_sec": round(float(seg.get("end_sec", 0.0)), 2),
                "speaker_name": seg.get("speaker_name") or seg.get("speaker_label") or "说话人",
                "quote": (seg.get("text") or "").strip(),
            }
        )
    return resolved[:4]


def _normalize_cited_items(
    raw_items: Any,
    seg_by_seq: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in raw_items or []:
        if isinstance(item, str):
            txt = item.strip()
            if txt:
                out.append({"text": txt, "citations": []})
        elif isinstance(item, dict):
            txt = str(item.get("text") or item.get("content") or "").strip()
            if txt:
                cites = _resolve_citations(item.get("citations") or item.get("refs") or [], seg_by_seq)
                out.append({"text": txt, "citations": cites})
    return out


def _summarize_recording_local(rec: dict[str, Any], self_names: set[str]) -> dict[str, Any]:
    segs = rec.get("segments") or []
    rec_date = rec.get("recorded_date") or db.today_str()
    speakers: list[str] = []
    key_points: list[dict[str, Any]] = []
    action_items: list[dict[str, Any]] = []
    schedules: list[dict[str, Any]] = []
    milestones: list[dict[str, Any]] = []
    seen_actions: set[str] = set()
    seen_schedules: set[str] = set()
    seen_milestones: set[str] = set()

    for seg in segs:
        spk = seg.get("speaker_name") or seg.get("speaker_label") or "说话人"
        if spk not in speakers:
            speakers.append(spk)
        is_self = bool(seg.get("speaker_is_self")) or spk in self_names
        cite = {
            "seq_index": int(seg.get("seq_index", 0)),
            "start_sec": round(float(seg.get("start_sec", 0.0)), 2),
            "end_sec": round(float(seg.get("end_sec", 0.0)), 2),
            "speaker_name": spk,
            "quote": (seg.get("text") or "").strip(),
        }
        for sent in _split_sentences(seg.get("text", "")):
            if len(key_points) < 6 and len(sent) >= 6:
                key_points.append({"text": f"{sent}", "citations": [cite]})

            due_m = DUE_REGEX.search(sent)
            due_hint = due_m.group(1) if due_m else ""
            target_date = _resolve_target_date(rec_date, due_hint)

            # Extract schedules (meetings / appointments / demos)
            for pat in SCHEDULE_PATTERNS:
                m = re.search(pat, sent, re.IGNORECASE)
                if m:
                    cand = _clean_sentence(m.group(0))
                    if len(cand) >= 4 and cand not in seen_schedules:
                        seen_schedules.add(cand)
                        schedules.append(
                            {
                                "title": cand,
                                "time_hint": due_hint,
                                "target_date": target_date,
                                "participants": "、".join(speakers[:4]) if speakers else spk,
                                "citations": [cite],
                            }
                        )
                    break

            # Extract milestones (deadlines / releases / acceptance nodes)
            for pat in MILESTONE_PATTERNS:
                m = re.search(pat, sent, re.IGNORECASE)
                if m:
                    cand = _clean_sentence(sent)
                    if len(cand) >= 5 and cand not in seen_milestones:
                        seen_milestones.add(cand)
                        milestones.append(
                            {
                                "title": cand[:60],
                                "due_hint": due_hint,
                                "target_date": target_date,
                                "owner": "我" if is_self else spk,
                                "citations": [cite],
                            }
                        )
                    break

            # Extract action items (To-Do)
            for pat in TODO_PATTERNS:
                m = re.search(pat, sent, re.IGNORECASE)
                if m:
                    cand = _clean_sentence(m.group(0))
                    cand = re.sub(r"^(?:待办|TODO|To\s*Do|行动项)[:：]?\s*", "", cand, flags=re.I)
                    if len(cand) >= 4 and cand not in seen_actions:
                        seen_actions.add(cand)
                        action_items.append(
                            {
                                "title": cand,
                                "assignee": "我" if is_self else spk,
                                "due_hint": due_hint,
                                "target_date": target_date,
                                "priority": "high" if any(w in sent for w in HIGH_PRIORITY_WORDS) else "medium",
                                "citations": [cite],
                            }
                        )
                    break

    overview = (
        f"本录音共 {len(segs)} 条转写片段，参与说话人：{'、'.join(speakers) or '无'}。"
        + (f"核心围绕「{key_points[0]['text'][:40]}」等内容展开。" if key_points else "")
    )
    return {
        "overview": overview,
        "key_points": key_points,
        "decisions": [],
        "action_items": action_items,
        "schedules": schedules,
        "milestones": milestones,
        "generator_mode": "local",
    }


def _summarize_recording_llm(
    rec: dict[str, Any],
    transcript_text: str,
    seg_by_seq: dict[int, dict[str, Any]],
    base_url: str,
    api_key: str,
    model: str,
) -> dict[str, Any]:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"

    rec_date = rec.get("recorded_date") or db.today_str()
    system_prompt = (
        "你是一位严谨高效的会议纪要与语音内容分析专家。请针对单段录音的转写文本（每行以 [#序号 时间] [说话人] 开头），"
        "提炼清晰、客观、可直接复用的结构化摘要，并为每条要点、结论、待办、日程和关键节点标注来源片段的整数序号 citations。\n"
        "请严格返回合法 JSON，不要输出多余文字，格式如下：\n"
        "{\n"
        '  "overview": "2-3句话概括本段录音的核心主题与结论",\n'
        '  "key_points": [\n'
        '    {"text": "简洁明确的核心要点", "citations": [1, 2]}\n'
        "  ],\n"
        '  "decisions": [\n'
        '    {"text": "达成的明确结论或共识（无则返回空数组）", "citations": [3]}\n'
        "  ],\n"
        '  "action_items": [\n'
        '    {"title": "具体可执行待办事项", "assignee": "负责人姓名或我", "due_hint": "截止时间或空字符串", "target_date": "YYYY-MM-DD或空字符串", "priority": "high|medium|low", "citations": [4]}\n'
        "  ],\n"
        '  "schedules": [\n'
        '    {"title": "会议、评审、演示、约见等日程安排（无则返回空数组）", "time_hint": "具体时间描述如明天下午3点", "target_date": "YYYY-MM-DD或空字符串", "participants": "参与人或空字符串", "citations": [5]}\n'
        "  ],\n"
        '  "milestones": [\n'
        '    {"title": "交付、上线、发版、验收、封板等关键时间节点（无则返回空数组）", "due_hint": "节点时间描述", "target_date": "YYYY-MM-DD或空字符串", "owner": "负责人或空字符串", "citations": [6]}\n'
        "  ]\n"
        "}"
    )

    payload = {
        "model": model or "Qwen4-35B-A3B-FP8",
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"录音标题：{rec.get('title', '')}\n录音日期：{rec_date}\n\n带序号与时间戳的转写内容：\n{transcript_text}",
            },
        ],
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    with httpx.Client(timeout=90.0) as client:
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()

    content = data["choices"][0]["message"]["content"].strip()
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    first_brace = content.find("{")
    last_brace = content.rfind("}")
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        content = content[first_brace : last_brace + 1]
    parsed = json.loads(content)

    raw_actions = parsed.get("action_items") or []
    normalized_actions: list[dict[str, Any]] = []
    for act in raw_actions:
        if not isinstance(act, dict):
            continue
        title = str(act.get("title") or "").strip()
        if not title:
            continue
        due_hint = str(act.get("due_hint") or "").strip()
        target_date = str(act.get("target_date") or "").strip() or _resolve_target_date(rec_date, due_hint)
        normalized_actions.append(
            {
                "title": title,
                "assignee": str(act.get("assignee") or "").strip(),
                "due_hint": due_hint,
                "target_date": target_date,
                "priority": str(act.get("priority") or "medium").strip(),
                "citations": _resolve_citations(act.get("citations") or act.get("refs") or [], seg_by_seq),
            }
        )

    raw_schedules = parsed.get("schedules") or []
    normalized_schedules: list[dict[str, Any]] = []
    for sch in raw_schedules:
        if not isinstance(sch, dict):
            continue
        title = str(sch.get("title") or "").strip()
        if not title:
            continue
        time_hint = str(sch.get("time_hint") or sch.get("due_hint") or "").strip()
        target_date = str(sch.get("target_date") or "").strip() or _resolve_target_date(rec_date, time_hint)
        normalized_schedules.append(
            {
                "title": title,
                "time_hint": time_hint,
                "target_date": target_date,
                "participants": str(sch.get("participants") or "").strip(),
                "citations": _resolve_citations(sch.get("citations") or sch.get("refs") or [], seg_by_seq),
            }
        )

    raw_milestones = parsed.get("milestones") or []
    normalized_milestones: list[dict[str, Any]] = []
    for ms in raw_milestones:
        if not isinstance(ms, dict):
            continue
        title = str(ms.get("title") or "").strip()
        if not title:
            continue
        due_hint = str(ms.get("due_hint") or ms.get("time_hint") or "").strip()
        target_date = str(ms.get("target_date") or "").strip() or _resolve_target_date(rec_date, due_hint)
        normalized_milestones.append(
            {
                "title": title,
                "due_hint": due_hint,
                "target_date": target_date,
                "owner": str(ms.get("owner") or "").strip(),
                "citations": _resolve_citations(ms.get("citations") or ms.get("refs") or [], seg_by_seq),
            }
        )

    return {
        "overview": str(parsed.get("overview", "")).strip(),
        "key_points": _normalize_cited_items(parsed.get("key_points"), seg_by_seq),
        "decisions": _normalize_cited_items(parsed.get("decisions"), seg_by_seq),
        "action_items": normalized_actions,
        "schedules": normalized_schedules,
        "milestones": normalized_milestones,
        "generator_mode": f"llm:{model}",
    }


def _collect_syncable_items_from_summary(
    rec: dict[str, Any],
    summary: dict[str, Any],
    self_names: set[str],
) -> list[dict[str, Any]]:
    rec_date = rec.get("recorded_date") or db.today_str()
    rec_title = rec.get("title") or ""
    items: list[dict[str, Any]] = []

    def _first_cite_meta(cites: list[dict[str, Any]] | None) -> tuple[str, float | None, float | None]:
        if not cites:
            return f"来源录音：{rec_title}", None, None
        c = cites[0]
        quote = f"[{c.get('speaker_name', '说话人')}] {c.get('quote', '')}".strip()
        return quote, c.get("start_sec"), c.get("end_sec")

    for act in summary.get("action_items") or []:
        assignee = (act.get("assignee") or "我").strip() or "我"
        is_mine = assignee in self_names or assignee in ("我", "本人")
        quote, s_sec, e_sec = _first_cite_meta(act.get("citations"))
        due_hint = (act.get("due_hint") or "").strip()
        items.append(
            {
                "item_type": "todo",
                "title": act.get("title", ""),
                "assignee": assignee,
                "is_mine": is_mine,
                "priority": act.get("priority") or "medium",
                "due_hint": due_hint,
                "scheduled_time": "",
                "report_date": (act.get("target_date") or "").strip() or _resolve_target_date(rec_date, due_hint),
                "source_quote": quote,
                "source_start_sec": s_sec,
                "source_end_sec": e_sec,
            }
        )

    for sch in summary.get("schedules") or []:
        quote, s_sec, e_sec = _first_cite_meta(sch.get("citations"))
        time_hint = (sch.get("time_hint") or "").strip()
        items.append(
            {
                "item_type": "schedule",
                "title": sch.get("title", ""),
                "assignee": (sch.get("participants") or "我").strip() or "我",
                "is_mine": True,
                "priority": "medium",
                "due_hint": time_hint,
                "scheduled_time": time_hint,
                "report_date": (sch.get("target_date") or "").strip() or _resolve_target_date(rec_date, time_hint),
                "source_quote": quote,
                "source_start_sec": s_sec,
                "source_end_sec": e_sec,
            }
        )

    for ms in summary.get("milestones") or []:
        owner = (ms.get("owner") or "我").strip() or "我"
        is_mine = owner in self_names or owner in ("我", "本人")
        quote, s_sec, e_sec = _first_cite_meta(ms.get("citations"))
        due_hint = (ms.get("due_hint") or "").strip()
        items.append(
            {
                "item_type": "milestone",
                "title": ms.get("title", ""),
                "assignee": owner,
                "is_mine": is_mine,
                "priority": "high",
                "due_hint": due_hint,
                "scheduled_time": due_hint,
                "report_date": (ms.get("target_date") or "").strip() or _resolve_target_date(rec_date, due_hint),
                "source_quote": quote,
                "source_start_sec": s_sec,
                "source_end_sec": e_sec,
            }
        )

    return items


def summarize_recording(recording_id: str) -> dict[str, Any]:
    rec = db.get_recording(recording_id, include_segments=True)
    if not rec:
        raise ValueError(f"Recording not found: {recording_id}")

    segs = rec.get("segments") or []
    if not segs:
        empty = {
            "overview": "该录音暂无有效转写字幕，无法提取内容摘要。",
            "key_points": [],
            "decisions": [],
            "action_items": [],
            "schedules": [],
            "milestones": [],
            "generator_mode": "local",
        }
        return db.save_recording_summary(recording_id, empty)

    self_names = _detect_self_speaker_names()
    seg_by_seq: dict[int, dict[str, Any]] = {}
    lines = []
    for seg in segs:
        seq = int(seg.get("seq_index", 0))
        seg_by_seq[seq] = seg
        spk = seg.get("speaker_name") or seg.get("speaker_label") or "说话人"
        tag = f"{spk}(本人)" if (seg.get("speaker_is_self") or spk in self_names) else spk
        ts = _format_mmss(float(seg.get("start_sec", 0.0)))
        lines.append(f"[#{seq} {ts}] [{tag}] {seg['text']}")
    transcript_text = "\n".join(lines)

    settings = db.get_settings()
    llm_base_url = (settings.get("llm_base_url") or "").strip()
    llm_api_key = (settings.get("llm_api_key") or "").strip()
    llm_model = (settings.get("llm_model") or "Qwen4-35B-A3B-FP8").strip()

    result: dict[str, Any] | None = None
    if llm_base_url:
        try:
            result = _summarize_recording_llm(
                rec, transcript_text, seg_by_seq, llm_base_url, llm_api_key, llm_model
            )
        except Exception:
            result = None

    if result is None:
        result = _summarize_recording_local(rec, self_names)

    saved = db.save_recording_summary(recording_id, result)
    # Automatically sync extracted todos, schedules, and milestones into the open agenda table
    sync_items = _collect_syncable_items_from_summary(rec, saved, self_names)
    db.sync_recording_extracted_items(
        recording_id=recording_id,
        default_date=rec.get("recorded_date") or db.today_str(),
        recording_title=rec.get("title") or "",
        items=sync_items,
    )
    return saved
