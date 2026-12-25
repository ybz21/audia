import os
import json
import base64

PROD_DIR = r"c:\Users\yanbi\Desktop\心力球\hardware\production"
SHOWCASE_ASSETS = r"c:\Users\yanbi\Desktop\心力球\showcase\assets"
PARTS_JSON = os.path.join(PROD_DIR, "lceda_native", "XinLiQiu_v3_2_parts_map.json")
HTML_OUT = os.path.join(PROD_DIR, "XinLiQiu_v3_2_Soldering_Manual.html")


def img_to_data_uri(path):
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def update_part_for_dual_hotplate(p):
    des = p["des"]
    layer = p["layer"]
    if layer == 1:
        if des in ("J2", "J4", "SW1"):
            p["stage"] = 3
            p["stageLabel"] = "收尾 · 顶层烙铁补焊座子"
            p["paste"] = "Sn63Pb37 焊锡丝 (烙铁 320℃)"
        else:
            p["stage"] = 1
            p["stageLabel"] = "第1次加热台 · 顶层 (220℃)"
            p["paste"] = "Sn63Pb37 中温锡膏 (183℃)"
    else:
        p["stage"] = 2
        if des in ("J1", "J3"):
            p["stageLabel"] = "第2次加热台(170℃) + 烙铁加固外壳"
            p["paste"] = "Sn42Bi58 低温锡膏 + 焊锡丝加固大脚"
        else:
            p["stageLabel"] = "第2次加热台 · 底层 (170℃)"
            p["paste"] = "Sn42Bi58 低温锡膏 (138℃)"
    return p


def main():
    parts = json.load(open(PARTS_JSON, encoding="utf-8"))
    parts = [update_part_for_dual_hotplate(p) for p in parts]
    with open(PARTS_JSON, "w", encoding="utf-8") as f:
        json.dump(parts, f, ensure_ascii=False, indent=2)

    img_3d_full = img_to_data_uri(os.path.join(SHOWCASE_ASSETS, "lceda_native_pcb_3d.png"))
    img_3d_sig = img_to_data_uri(os.path.join(PROD_DIR, "lceda_native_pcb_3d.png"))
    img_top_2d = img_to_data_uri(os.path.join(PROD_DIR, "lceda_pcb_top_2d_sq.png"))
    img_bot_2d = img_to_data_uri(os.path.join(PROD_DIR, "lceda_pcb_bot_2d_realview.png"))

    parts_json_str = json.dumps(parts, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>心力球 XinLiQiu v3.2 — 双次加热台焊接演示手册 (design by ybz)</title>
<style>
  :root {{
    --bg: #080d17;
    --surface: #101828;
    --surface2: #172238;
    --border: #243452;
    --text: #eef4ff;
    --muted: #94a6c6;
    --accent: #38bdf8;
    --gold: #f59e0b;
    --green: #22c55e;
    --red: #ef4444;
    --purple: #a78bfa;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    background: radial-gradient(circle at 80% 0%, #142547 0%, var(--bg) 55%);
    color: var(--text);
    line-height: 1.55;
  }}
  .wrap {{ max-width: 1220px; margin: 0 auto; padding: 18px 18px 70px; }}

  /* Top Compact Bar */
  .topbar {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 12px; margin-bottom: 16px;
  }}
  .brand h1 {{ margin: 0; font-size: 21px; font-weight: 800; display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
  .brand .sub {{ font-size: 12.5px; color: var(--muted); margin-top: 2px; }}
  .chip {{
    font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 999px;
    background: rgba(56,189,248,0.14); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.35);
  }}
  .top-progress {{
    display: flex; align-items: center; gap: 10px;
    background: var(--surface); border: 1px solid var(--border);
    padding: 7px 14px; border-radius: 999px; font-size: 12.5px;
  }}
  .mini-bar {{ width: 90px; height: 7px; background: #1e293b; border-radius: 999px; overflow: hidden; }}
  .mini-fill {{ height: 100%; width: 0%; background: linear-gradient(90deg, var(--accent), var(--green)); transition: width .25s; }}

  /* ==================== PPT / VIDEO PLAYER ==================== */
  .player-shell {{
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 20px;
    overflow: hidden;
    box-shadow: 0 24px 60px rgba(0,0,0,0.48);
  }}

  /* Chapter strip */
  .chapter-strip {{
    display: flex; overflow-x: auto; gap: 6px; padding: 10px 14px;
    background: #0c1322; border-bottom: 1px solid var(--border);
  }}
  .chap-btn {{
    flex: 1; min-width: 112px;
    background: rgba(255,255,255,0.03);
    border: 1px solid transparent;
    color: var(--muted);
    border-radius: 10px;
    padding: 7px 10px;
    text-align: left;
    cursor: pointer;
    transition: all .18s;
    font-size: 12px;
  }}
  .chap-btn:hover {{ background: rgba(56,189,248,0.08); color: #fff; }}
  .chap-btn.active {{
    background: rgba(56,189,248,0.16);
    border-color: rgba(56,189,248,0.55);
    color: #fff;
  }}
  .chap-btn .cnum {{ font-size: 10.5px; font-weight: 800; color: var(--accent); display: block; }}
  .chap-btn .cname {{ font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display: block; }}

  /* Main Slide Stage */
  .slide-stage {{
    display: grid;
    grid-template-columns: minmax(0, 1.32fr) minmax(310px, 0.92fr);
    min-height: 490px;
  }}
  @media (max-width: 900px) {{
    .slide-stage {{ grid-template-columns: 1fr; }}
  }}
  .visual-box {{
    background: radial-gradient(circle at center, #0d1930 0%, #050912 85%);
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 20px;
    overflow: hidden;
  }}
  .visual-box img {{
    max-width: 100%;
    max-height: 430px;
    border-radius: 12px;
    box-shadow: 0 14px 36px rgba(0,0,0,0.65);
    cursor: zoom-in;
    transition: transform .25s ease;
  }}
  .visual-box img:hover {{ transform: scale(1.015); }}
  .visual-caption {{
    margin-top: 10px; font-size: 12px; color: var(--muted);
    background: rgba(8,13,23,0.75); padding: 4px 12px; border-radius: 999px;
    border: 1px solid rgba(56,189,248,0.22);
  }}

  /* Right Narration / Action Panel */
  .script-box {{
    padding: 26px 26px 22px;
    border-left: 1px solid var(--border);
    background: linear-gradient(180deg, #111b2e 0%, #0d1524 100%);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 14px;
  }}
  @media (max-width: 900px) {{
    .script-box {{ border-left: none; border-top: 1px solid var(--border); }}
  }}
  .slide-step-badge {{
    display: inline-flex; align-items: center; gap: 8px;
    font-size: 12px; font-weight: 800; letter-spacing: 0.04em;
    padding: 4px 11px; border-radius: 999px; width: fit-content;
  }}
  .b-gold {{ background: rgba(245,158,11,0.16); color: #fcd34d; border: 1px solid rgba(245,158,11,0.4); }}
  .b-green {{ background: rgba(34,197,94,0.16); color: #86efac; border: 1px solid rgba(34,197,94,0.4); }}
  .b-blue {{ background: rgba(56,189,248,0.16); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.4); }}
  .b-purple {{ background: rgba(167,139,250,0.16); color: #ddd6fe; border: 1px solid rgba(167,139,250,0.4); }}

  .slide-title {{ margin: 10px 0 6px; font-size: 22px; font-weight: 800; line-height: 1.3; }}
  .slide-lead {{ margin: 0 0 14px; font-size: 13.5px; color: var(--muted); }}

  .param-row {{
    display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 14px;
  }}
  .param-card {{
    background: rgba(8,13,23,0.7); border: 1px solid var(--border);
    border-radius: 10px; padding: 9px 12px;
  }}
  .param-card .pk {{ font-size: 11px; color: var(--muted); display: block; }}
  .param-card .pv {{ font-size: 14px; font-weight: 800; color: #fff; margin-top: 2px; display: block; }}

  .action-list {{
    list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 9px;
  }}
  .action-list li {{
    display: flex; gap: 10px; align-items: flex-start;
    background: rgba(23,34,56,0.65); border: 1px solid rgba(36,52,82,0.85);
    padding: 10px 12px; border-radius: 10px; font-size: 13.5px; color: #e2e8f0;
  }}
  .action-list .dot {{
    width: 22px; height: 22px; flex-shrink: 0; border-radius: 50%;
    background: rgba(56,189,248,0.18); color: var(--accent);
    font-size: 12px; font-weight: 800; display: inline-flex; align-items: center; justify-content: center;
    margin-top: 1px;
  }}
  .warn-strip {{
    background: rgba(239,68,68,0.12);
    border: 1px solid rgba(239,68,68,0.45);
    border-left: 4px solid var(--red);
    color: #fecaca;
    border-radius: 10px;
    padding: 10px 13px;
    font-size: 12.8px;
  }}

  /* Auto-play progress line */
  .autoplay-track {{ height: 3px; background: #162033; width: 100%; overflow: hidden; }}
  .autoplay-fill {{ height: 100%; width: 0%; background: linear-gradient(90deg, var(--accent), var(--green)); }}

  /* Bottom Player Controls */
  .player-controls {{
    display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
    gap: 12px; padding: 12px 18px;
    background: #0c1322; border-top: 1px solid var(--border);
  }}
  .ctrl-group {{ display: flex; align-items: center; gap: 8px; }}
  .pbtn {{
    background: var(--surface2); color: #fff; border: 1px solid var(--border);
    border-radius: 10px; padding: 8px 16px; font-size: 13.5px; font-weight: 700;
    cursor: pointer; transition: all .15s; display: inline-flex; align-items: center; gap: 6px;
  }}
  .pbtn:hover {{ border-color: var(--accent); background: #1e2d4a; }}
  .pbtn.primary {{
    background: linear-gradient(135deg, #0ea5e9, #2563eb); border-color: transparent;
  }}
  .pbtn.primary:hover {{ filter: brightness(1.1); }}
  .pbtn.playing {{
    background: linear-gradient(135deg, #16a34a, #059669); border-color: transparent;
  }}
  .speed-sel {{
    background: var(--surface2); color: var(--muted); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 10px; font-size: 12px; cursor: pointer;
  }}
  .kbd-hint {{ font-size: 12px; color: var(--muted); }}

  /* Pulse animations for SVG slides */
  @keyframes pulseRing {{
    0% {{ transform: scale(0.95); opacity: 0.95; }}
    50% {{ transform: scale(1.06); opacity: 0.45; }}
    100% {{ transform: scale(0.95); opacity: 0.95; }}
  }}
  @keyframes heatGlow {{
    0%, 100% {{ opacity: 0.55; }}
    50% {{ opacity: 1; }}
  }}
  @keyframes floatUp {{
    0% {{ transform: translateY(4px); opacity: 0.25; }}
    50% {{ transform: translateY(-6px); opacity: 0.9; }}
    100% {{ transform: translateY(-14px); opacity: 0; }}
  }}
  .anim-heat {{ animation: heatGlow 1.6s infinite ease-in-out; }}
  .anim-steam {{ animation: floatUp 2.0s infinite ease-out; }}

  /* ==================== LOWER WORKBENCH TABS ==================== */
  .workbench {{
    margin-top: 26px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 18px;
    overflow: hidden;
  }}
  .wb-tabs {{
    display: flex; flex-wrap: wrap; gap: 6px; padding: 12px 16px;
    background: var(--surface2); border-bottom: 1px solid var(--border);
  }}
  .wtab {{
    background: transparent; color: var(--muted); border: 1px solid transparent;
    padding: 8px 15px; border-radius: 9px; font-size: 13px; font-weight: 700; cursor: pointer;
  }}
  .wtab:hover {{ color: #fff; background: rgba(255,255,255,0.05); }}
  .wtab.active {{ background: rgba(56,189,248,0.18); color: #fff; border-color: rgba(56,189,248,0.45); }}
  .wb-pane {{ padding: 20px; display: none; }}
  .wb-pane.active {{ display: block; }}

  /* Interactive SVG Locator */
  .loc-grid {{ display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(280px, 0.9fr); gap: 18px; align-items: start; }}
  @media (max-width: 880px) {{ .loc-grid {{ grid-template-columns: 1fr; }} }}
  .pill-btn {{
    background: var(--surface2); color: var(--muted); border: 1px solid var(--border);
    border-radius: 999px; padding: 5px 12px; font-size: 12px; font-weight: 600; cursor: pointer;
  }}
  .pill-btn.active {{ background: var(--accent); color: #05111f; border-color: var(--accent); }}
  #pcbSvg {{ width: 100%; max-width: 540px; height: auto; display: block; margin: 10px auto 0; background: #060b14; border-radius: 14px; border: 1px solid var(--border); }}

  /* Gallery */
  .gal-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 14px; }}
  .gal-card {{
    background: #0a101d; border: 1px solid var(--border); border-radius: 12px; padding: 12px;
    display: flex; flex-direction: column; gap: 8px;
  }}
  .gal-card img {{ width: 100%; height: 220px; object-fit: contain; border-radius: 8px; cursor: zoom-in; background: #04070d; }}
  .gal-card .gt {{ font-weight: 700; font-size: 13.5px; }}
  .gal-card .gd {{ font-size: 12px; color: var(--muted); }}

  /* Checklist & Table */
  .check-card {{
    display: flex; align-items: flex-start; gap: 12px;
    background: #0c1424; border: 1px solid var(--border);
    border-radius: 11px; padding: 12px 15px; margin-bottom: 8px; cursor: pointer;
  }}
  .check-card input {{ margin-top: 3px; width: 17px; height: 17px; accent-color: var(--green); }}
  .check-card.done {{ opacity: 0.6; border-color: rgba(34,197,94,0.4); }}
  .check-card.done .ck-title {{ text-decoration: line-through; color: #86efac; }}

  .search-input {{
    flex: 1; min-width: 220px; background: #0b1220; color: var(--text);
    border: 1px solid var(--border); border-radius: 9px; padding: 8px 12px; font-size: 13px;
  }}
  .table-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 12px; margin-top: 10px; max-height: 520px; overflow-y: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.8px; }}
  th {{ text-align: left; background: var(--surface2); color: var(--muted); padding: 10px; position: sticky; top: 0; border-bottom: 1px solid var(--border); }}
  td {{ padding: 8px 10px; border-bottom: 1px solid rgba(36,52,82,0.5); }}
  tr.row-done td {{ opacity: 0.5; }}
  tr.row-selected td {{ background: rgba(56,189,248,0.16) !important; }}
  code {{
    background: rgba(15,23,42,0.85); padding: 2px 6px; border-radius: 5px;
    font-family: ui-monospace, Consolas, monospace; font-size: 12px; color: #93c5fd;
  }}
  .tag {{ font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; display: inline-block; }}
  .tag-gold {{ background: rgba(245,158,11,0.15); color: #fcd34d; }}
  .tag-green {{ background: rgba(34,197,94,0.15); color: #86efac; }}
  .tag-blue {{ background: rgba(56,189,248,0.15); color: #7dd3fc; }}

  /* Lightbox */
  .lightbox {{
    display: none; position: fixed; inset: 0; background: rgba(2,6,14,0.93);
    z-index: 9999; align-items: center; justify-content: center; padding: 20px; cursor: zoom-out;
  }}
  .lightbox.open {{ display: flex; }}
  .lightbox img {{ max-width: 96vw; max-height: 94vh; border-radius: 10px; }}
</style>
</head>
<body>
<div class="wrap">

  <!-- TOP BAR -->
  <div class="topbar">
    <div class="brand">
      <h1>🔥 心力球 XinLiQiu v3.2 · 双次加热台焊接演示 <span class="chip">design by ybz</span></h1>
      <div class="sub">像看 PPT / 视频一样一步步跟着焊 · 全程 2 次加热台 + 最后 5 分钟烙铁收尾（零掉件、零烤麦）</div>
    </div>
    <div class="top-progress">
      <span>焊接进度</span>
      <div class="mini-bar"><div class="mini-fill" id="progFill"></div></div>
      <strong id="progText">0/70</strong>
    </div>
  </div>

  <!-- ==================== PPT / DEMO VIDEO PLAYER ==================== -->
  <section class="player-shell">
    <div class="chapter-strip" id="chapterStrip"></div>

    <div class="slide-stage">
      <div class="visual-box" id="slideVisual"></div>
      <div class="script-box">
        <div>
          <div id="slideBadge" class="slide-step-badge b-gold"></div>
          <h2 id="slideTitle" class="slide-title"></h2>
          <p id="slideLead" class="slide-lead"></p>
          <div id="slideParams" class="param-row"></div>
          <ul id="slideActions" class="action-list"></ul>
        </div>
        <div id="slideWarn" class="warn-strip" style="display:none;"></div>
      </div>
    </div>

    <div class="autoplay-track"><div class="autoplay-fill" id="autoFill"></div></div>

    <div class="player-controls">
      <div class="ctrl-group">
        <button class="pbtn" onclick="prevSlide()">◀ 上一步</button>
        <button class="pbtn primary" id="btnPlay" onclick="togglePlay()">▶ 自动播放演示</button>
        <button class="pbtn" onclick="nextSlide()">下一步 ▶</button>
      </div>
      <div class="ctrl-group">
        <span id="slideCounter" style="font-weight:800; font-size:13.5px; color:#fff;">1 / 8</span>
        <select class="speed-sel" id="speedSel" onchange="restartTimerIfPlaying()">
          <option value="5000">每步 5 秒</option>
          <option value="8000" selected>每步 8 秒</option>
          <option value="12000">每步 12 秒</option>
        </select>
        <span class="kbd-hint">键盘 ← / → 翻页 · 空格播放</span>
      </div>
    </div>
  </section>

  <!-- ==================== WORKBENCH TOOLBOX BELOW ==================== -->
  <section class="workbench">
    <div class="wb-tabs">
      <button class="wtab active" onclick="switchWb('wb-loc', this)">🎯 70 颗交互式定位图</button>
      <button class="wtab" onclick="switchWb('wb-gal', this)">🖼️ 嘉立创 3D / 2D 高清图库（点图放大）</button>
      <button class="wtab" onclick="switchWb('wb-safe', this)">⚡ 首次上电前 5 步防烧板自检</button>
      <button class="wtab" onclick="switchWb('wb-list', this)">✅ 全板 70 颗焊接进度清单</button>
    </div>

    <!-- Tab 1: Interactive Locator -->
    <div class="wb-pane active" id="wb-loc">
      <div class="loc-grid">
        <div>
          <div style="display:flex; flex-wrap:wrap; gap:6px; justify-content:center;">
            <button class="pill-btn active" id="btnSideTop" onclick="setSvgSide(1)">顶层 Top (54颗)</button>
            <button class="pill-btn" id="btnSideBot" onclick="setSvgSide(2)">底层 Bottom 实物视角 (16颗)</button>
            <button class="pill-btn" onclick="setSvgStage(0)">全部</button>
            <button class="pill-btn" onclick="setSvgStage(1)">第1次加热台(51)</button>
            <button class="pill-btn" onclick="setSvgStage(2)">第2次加热台(16)</button>
            <button class="pill-btn" onclick="setSvgStage(3)">最后烙铁座子(3)</button>
          </div>
          <svg id="pcbSvg" viewBox="0 0 600 600"></svg>
        </div>
        <div style="display:flex; flex-direction:column; gap:12px;">
          <div id="partInspector" style="background:#0c1424; border:1px solid var(--border); border-radius:12px; padding:14px;">
            <div style="color:var(--accent); font-weight:700; font-size:13.5px;">👆 点击左侧圆板上的任意器件</div>
            <div style="color:var(--muted); font-size:12.5px; margin-top:4px;">马上显示该器件的立创编号、所用焊锡膏、所属加热台次序、1脚极性与避坑提示，也可以直接勾选「已焊」。</div>
          </div>
          <div style="font-size:12px; color:var(--muted); font-weight:700;">重点器件一键定位：</div>
          <div id="quickChips" style="display:flex; flex-wrap:wrap; gap:6px;"></div>
        </div>
      </div>
    </div>

    <!-- Tab 2: 3D/2D Gallery -->
    <div class="wb-pane" id="wb-gal">
      <div class="gal-grid">
        <div class="gal-card">
          <img src="{img_3d_full}" onclick="openLightbox(this.src)" />
          <div class="gt">🧊 顶层 3D 完整实景（含 TF 卡槽）</div>
          <div class="gd">对照摆件成品形态，核对 U2 / U5 / J2 / J4 / SW1 相对位置</div>
        </div>
        <div class="gal-card">
          <img src="{img_3d_sig}" onclick="openLightbox(this.src)" />
          <div class="gt">✨ 顶层 3D 丝印版（XinLiQiu v3.2 / design by ybz）</div>
          <div class="gd">核对 12 点钟丝印、PWR 标识及 D2 旁 + / - 极性</div>
        </div>
        <div class="gal-card">
          <img src="{img_top_2d}" onclick="openLightbox(this.src)" />
          <div class="gt">📐 顶层 2D 高清装配图（Top · 54 颗）</div>
          <div class="gd">第 1 次加热台摆件专用对照，全部位号与 1 脚圆点清晰可见</div>
        </div>
        <div class="gal-card">
          <img src="{img_bot_2d}" onclick="openLightbox(this.src)" />
          <div class="gt">🔄 底层 2D 实物图（Bottom · 已翻转正向可读 · 16 颗）</div>
          <div class="gd">第 2 次翻面加热台专用对照，U1 / MK1–4 / J1 / J3(+/-) 正向直视</div>
        </div>
      </div>
    </div>

    <!-- Tab 3: Safety Checks -->
    <div class="wb-pane" id="wb-safe">
      <div id="safetyChecks"></div>
    </div>

    <!-- Tab 4: 70-Part Table -->
    <div class="wb-pane" id="wb-list">
      <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
        <input class="search-input" id="searchBox" placeholder="搜索位号 / 规格 / 立创编号（如 U2、5.1k、MK1、C15849）..." oninput="renderTable()" />
        <button class="pill-btn active" data-filter="all" onclick="setTableFilter('all', this)">全部 (70)</button>
        <button class="pill-btn" data-filter="s1" onclick="setTableFilter('s1', this)">第1次加热台 (51)</button>
        <button class="pill-btn" data-filter="s2" onclick="setTableFilter('s2', this)">第2次加热台 (16)</button>
        <button class="pill-btn" data-filter="s3" onclick="setTableFilter('s3', this)">烙铁收尾 (3)</button>
        <button class="pill-btn" data-filter="todo" onclick="setTableFilter('todo', this)">未焊</button>
        <button class="pill-btn" onclick="resetProgress()" style="color:#fca5a5;">重置进度</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr><th style="width:42px;">已焊</th><th>位号</th><th>焊接阶段</th><th>型号 / 规格</th><th>立创编号</th><th>推荐焊料</th><th>极性与要点</th></tr>
          </thead>
          <tbody id="partsTbody"></tbody>
        </table>
      </div>
    </div>
  </section>

</div>

<!-- Lightbox -->
<div class="lightbox" id="lightbox" onclick="this.classList.remove('open')">
  <img id="lightboxImg" src="" alt="Zoom" />
</div>

<script>
const PARTS = {parts_json_str};
const IMG = {{
  d3full: "{img_3d_full}",
  d3sig: "{img_3d_sig}",
  top2d: "{img_top_2d}",
  bot2d: "{img_bot_2d}"
}};

/* ==================== 8 PPT / DEMO VIDEO SLIDES ==================== */
const SLIDES = [
  {{
    short: "备齐 3 样耗材",
    badge: "STEP 1 / 8 · 采购清单",
    badgeClass: "b-blue",
    title: "只需买这 2 种锡膏 + 1 片导热硅胶垫",
    lead: "用 45℃ 高低温差实现「两次加热台」：第二次 170℃ 焊背面时，第一次 183℃ 焊好的正面连软都不会软！",
    params: [
      {{ k: "① 中温锡膏（先焊顶层）", v: "Sn63Pb37 · 183℃ (4号粉)" }},
      {{ k: "② 低温锡膏（后焊底层）", v: "Sn42Bi58 · 138℃ (4号粉)" }}
    ],
    actions: [
      "<strong>买两种针筒锡膏（各 30–50g）</strong>：淘宝搜 <code>Sn63Pb37 183度 4号粉</code> 和 <code>Sn42Bi58 138度 4号粉</code>。",
      "<strong>必买一片 2.0mm 软导热硅胶垫（~¥5）</strong>：淘宝搜 <code>导热硅胶垫 2mm 6W</code>，翻面第二次放加热台垫平防压坏芯片！",
      "<strong>加购顶层 0.12mm 钢网（~¥15）+ 0.5mm Sn63Pb37 焊锡丝</strong>：最后 5 分钟手焊 3 个塑胶座 + 加固 USB-C 大脚。"
    ],
    warn: "",
    visual: () => `
      <svg viewBox="0 0 640 380" style="width:100%;max-width:620px;">
        <defs>
          <linearGradient id="gGold" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f59e0b"/><stop offset="100%" stop-color="#d97706"/></linearGradient>
          <linearGradient id="gGreen" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#22c55e"/><stop offset="100%" stop-color="#059669"/></linearGradient>
          <linearGradient id="gBlue" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#2563eb"/></linearGradient>
        </defs>
        <!-- Card 1 -->
        <rect x="20" y="30" width="185" height="315" rx="16" fill="#111c33" stroke="#f59e0b" stroke-width="2"/>
        <rect x="78" y="65" width="70" height="22" rx="6" fill="#475569"/>
        <rect x="92" y="87" width="42" height="115" rx="8" fill="url(#gGold)"/>
        <polygon points="103,202 123,202 113,234" fill="#cbd5e1"/>
        <text x="112" y="150" text-anchor="middle" fill="#0b101b" font-weight="900" font-size="14">183℃</text>
        <text x="112" y="266" text-anchor="middle" fill="#fcd34d" font-weight="800" font-size="16">Sn63Pb37</text>
        <text x="112" y="289" text-anchor="middle" fill="#e2e8f0" font-size="13">中温有铅 · 4号粉</text>
        <text x="112" y="314" text-anchor="middle" fill="#94a6c6" font-size="12">第1次加热台 · 顶层51颗</text>
        <!-- Card 2 -->
        <rect x="228" y="30" width="185" height="315" rx="16" fill="#111c33" stroke="#22c55e" stroke-width="2"/>
        <rect x="286" y="65" width="70" height="22" rx="6" fill="#475569"/>
        <rect x="300" y="87" width="42" height="115" rx="8" fill="url(#gGreen)"/>
        <polygon points="311,202 331,202 321,234" fill="#cbd5e1"/>
        <text x="320" y="150" text-anchor="middle" fill="#052e16" font-weight="900" font-size="14">138℃</text>
        <text x="320" y="266" text-anchor="middle" fill="#86efac" font-weight="800" font-size="16">Sn42Bi58</text>
        <text x="320" y="289" text-anchor="middle" fill="#e2e8f0" font-size="13">低温无铅 · 4号粉</text>
        <text x="320" y="314" text-anchor="middle" fill="#94a6c6" font-size="12">第2次加热台 · 底层16颗</text>
        <!-- Card 3 -->
        <rect x="436" y="30" width="185" height="315" rx="16" fill="#111c33" stroke="#38bdf8" stroke-width="2"/>
        <rect x="466" y="115" width="125" height="72" rx="10" fill="url(#gBlue)" fill-opacity="0.82"/>
        <text x="528" y="156" text-anchor="middle" fill="#fff" font-weight="800" font-size="15">2.0 mm 软硅胶</text>
        <text x="528" y="266" text-anchor="middle" fill="#7dd3fc" font-weight="800" font-size="16">导热硅胶垫</text>
        <text x="528" y="289" text-anchor="middle" fill="#e2e8f0" font-size="13">¥5 · 耐温 200℃+</text>
        <text x="528" y="314" text-anchor="middle" fill="#94a6c6" font-size="12">翻面垫平不压坏顶层</text>
      </svg>
      <div class="visual-caption">高低温差 45℃（183℃ vs 138℃）= 两次全加热台的秘密武器</div>
    `
  }},
  {{
    short: "先顶层后底层",
    badge: "STEP 2 / 8 · 总流程一览",
    badgeClass: "b-green",
    title: "先焊顶层 Top (51颗) → 再翻面焊底层 Bottom (16颗)",
    lead: "总共只需 3 个大动作，全程不用热风枪，20 分钟搞定双面 70 颗贴片！",
    params: [
      {{ k: "第 1 次加热台", v: "顶层 51 颗 · 220℃" }},
      {{ k: "第 2 次加热台", v: "底层 16 颗 · 170℃" }}
    ],
    actions: [
      "<strong>先顶层 (Top)</strong>：此时背面是纯平光板，直接贴加热台，把最精密的 <code>U2 (ES7210)</code>、<code>U5 (QMI8658A)</code> 和 43 颗 0603 一次焊好。",
      "<strong>再翻面焊底层 (Bottom)</strong>：加热台铺 <code>2mm 导热硅胶垫</code>，把焊好的顶层温柔扣下去，<code>170℃</code> 一次回流 <code>U1 + 4麦 + USB-C + 9颗0603</code>！",
      "<strong>最后 5 分钟烙铁收尾</strong>：补焊顶层 3 个大塑胶座（<code>J2/J4/SW1</code>）并给 <code>J1 USB-C</code> 4 个外壳大脚补焊锡丝。"
    ],
    warn: "切记：第 1 次先不要放 J2 / J4 / SW1！否则翻面时会被高出来的 TF 卡槽顶斜，板子贴不到加热台。",
    visual: () => `
      <svg viewBox="0 0 640 370" style="width:100%;max-width:620px;">
        <!-- Pass 1 -->
        <rect x="20" y="25" width="180" height="310" rx="14" fill="#101b30" stroke="#f59e0b" stroke-width="2"/>
        <text x="110" y="56" text-anchor="middle" fill="#fcd34d" font-weight="800" font-size="15">① 第1次加热台</text>
        <text x="110" y="76" text-anchor="middle" fill="#94a6c6" font-size="12">顶层朝上 · 51颗</text>
        <!-- tiny components on top -->
        <rect x="48" y="160" width="18" height="10" rx="2" fill="#f59e0b"/>
        <rect x="74" y="156" width="26" height="14" rx="2" fill="#94a3b8"/>
        <rect x="108" y="160" width="18" height="10" rx="2" fill="#f59e0b"/>
        <rect x="134" y="160" width="18" height="10" rx="2" fill="#f59e0b"/>
        <!-- PCB -->
        <rect x="38" y="170" width="144" height="16" rx="3" fill="#1d4ed8"/>
        <text x="110" y="182" text-anchor="middle" fill="#fff" font-size="10" font-weight="700">PCB (底面纯平)</text>
        <!-- Hotplate -->
        <rect x="32" y="188" width="156" height="34" rx="6" fill="#b91c1c" class="anim-heat"/>
        <text x="110" y="209" text-anchor="middle" fill="#fff" font-weight="800" font-size="13">加热台 220℃</text>
        <text x="110" y="255" text-anchor="middle" fill="#fcd34d" font-size="13" font-weight="700">Sn63Pb37 (183℃)</text>
        <text x="110" y="278" text-anchor="middle" fill="#cbd5e1" font-size="12">冷却固化后焊点</text>
        <text x="110" y="296" text-anchor="middle" fill="#cbd5e1" font-size="12">可耐受 180℃ 不化</text>

        <!-- Arrow 1->2 -->
        <text x="215" y="185" text-anchor="middle" fill="#38bdf8" font-size="22" font-weight="900">→</text>

        <!-- Pass 2 -->
        <rect x="230" y="25" width="180" height="310" rx="14" fill="#101b30" stroke="#22c55e" stroke-width="2"/>
        <text x="320" y="56" text-anchor="middle" fill="#86efac" font-weight="800" font-size="15">② 第2次加热台</text>
        <text x="320" y="76" text-anchor="middle" fill="#94a6c6" font-size="12">翻面底层朝上 · 16颗</text>
        <!-- Bottom parts on top -->
        <rect x="255" y="140" width="22" height="12" rx="2" fill="#22c55e"/>
        <rect x="285" y="132" width="68" height="20" rx="3" fill="#cbd5e1"/>
        <text x="319" y="146" text-anchor="middle" fill="#0f172a" font-size="9" font-weight="800">ESP32-S3</text>
        <rect x="360" y="140" width="22" height="12" rx="2" fill="#22c55e"/>
        <!-- PCB -->
        <rect x="248" y="152" width="144" height="16" rx="3" fill="#1d4ed8"/>
        <text x="320" y="164" text-anchor="middle" fill="#fff" font-size="10" font-weight="700">PCB (顶层已焊朝下)</text>
        <!-- Soft silicone pad absorbing top parts -->
        <rect x="244" y="168" width="152" height="20" rx="4" fill="#0284c7" fill-opacity="0.75"/>
        <text x="320" y="182" text-anchor="middle" fill="#e0f2fe" font-size="10.5" font-weight="700">2mm 导热硅胶垫</text>
        <!-- Hotplate -->
        <rect x="242" y="190" width="156" height="34" rx="6" fill="#c2410c" class="anim-heat"/>
        <text x="320" y="211" text-anchor="middle" fill="#fff" font-weight="800" font-size="13">加热台 170℃</text>
        <text x="320" y="255" text-anchor="middle" fill="#86efac" font-size="13" font-weight="700">Sn42Bi58 (138℃)</text>
        <text x="320" y="278" text-anchor="middle" fill="#86efac" font-size="12">🔒 顶层183℃绝不融化</text>
        <text x="320" y="296" text-anchor="middle" fill="#cbd5e1" font-size="12">无风吹不伤麦克风</text>

        <!-- Arrow 2->3 -->
        <text x="425" y="185" text-anchor="middle" fill="#38bdf8" font-size="22" font-weight="900">→</text>

        <!-- Pass 3 -->
        <rect x="440" y="25" width="180" height="310" rx="14" fill="#101b30" stroke="#38bdf8" stroke-width="2"/>
        <text x="530" y="56" text-anchor="middle" fill="#7dd3fc" font-weight="800" font-size="15">③ 烙铁 5 分钟收尾</text>
        <text x="530" y="76" text-anchor="middle" fill="#94a6c6" font-size="12">补焊 3 座子 + 加固槽</text>
        <rect x="468" y="122" width="124" height="32" rx="8" fill="#1e293b" stroke="#38bdf8"/>
        <text x="530" y="142" text-anchor="middle" fill="#7dd3fc" font-size="12.5" font-weight="700">顶层 J2 / J4 / SW1</text>
        <rect x="468" y="168" width="124" height="32" rx="8" fill="#1e293b" stroke="#a78bfa"/>
        <text x="530" y="188" text-anchor="middle" fill="#ddd6fe" font-size="12.5" font-weight="700">加固 J1 USB-C 4槽</text>
        <text x="530" y="248" text-anchor="middle" fill="#7dd3fc" font-size="13" font-weight="700">Sn63Pb37 焊锡丝</text>
        <text x="530" y="274" text-anchor="middle" fill="#cbd5e1" font-size="12">零烤化白色 FPC 翻盖</text>
        <text x="530" y="294" text-anchor="middle" fill="#cbd5e1" font-size="12">USB-C 拔插超牢固</text>
      </svg>
      <div class="visual-caption">双次加热台核心原理：顶层 183℃ 高温锁死 + 2mm 软硅胶垫平 + 底层 138℃ 低温回流</div>
    `
  }},
  {{
    short: "顶层刷中温膏",
    badge: "STEP 3 / 8 · 第 1 次加热台准备",
    badgeClass: "b-gold",
    title: "顶层 Top：对齐钢网，刷 Sn63Pb37 (183℃)",
    lead: "点击左侧 2D 高清图可全屏放大，照着对齐 U2 和 U5 焊盘。",
    params: [
      {{ k: "使用焊料", v: "Sn63Pb37 (183℃ 中温)" }},
      {{ k: "跳过位置", v: "擦净 J2 / J4 / SW1 焊盘" }}
    ],
    actions: [
      "用 3~4 块废板卡紧 Ø44mm 圆板边缘，盖上 <code>0.12mm</code> 顶层钢网，重点核对正中央 <code>U2 (ES7210)</code> 32 脚与 <code>U5 (QMI8658A)</code> 14 脚开口 100% 重合。",
      "刮刀 45° 角<strong>一刀均匀刮平</strong> <code>Sn63Pb37</code> 锡膏，垂直向上抬起钢网（不要来回反复刮，避免 0.4mm 脚位糊锡）。",
      "用棉签把右侧 <code>J4 (TF卡槽)</code>、下方 <code>J2 (FPC座)</code>、最左 <code>SW1</code> 这 3 处的锡膏擦掉——这 3 个最后再用烙铁焊。"
    ],
    warn: "如果没买钢网：用针筒沿着 U2/U5 四周引脚轻轻拉一条极细的线（靠表面张力自动分开），0603 每焊盘点小米粒 1/3 大小即可。",
    visual: () => `
      <img src="${{IMG.top2d}}" onclick="openLightbox(this.src)" alt="顶层 2D 装配图" />
      <div class="visual-caption">📐 嘉立创 EDA 顶层 2D 高清焊盘图（点击放大）· 重点核对中央 U2 / U5 对齐</div>
    `
  }},
  {{
    short: "顶层 220℃ 回流",
    badge: "STEP 4 / 8 · 第 1 次加热台",
    badgeClass: "b-gold",
    title: "摆好顶层 51 颗 → 加热台 220℃ 一次回流！",
    lead: "对照左侧嘉立创 3D 实景图核对每颗芯片方向，加热完一定要自然凉透再碰板子。",
    params: [
      {{ k: "加热台温度", v: "215 – 225℃ (回流 15s)" }},
      {{ k: "本批数量", v: "顶层 51 颗 (不含 J2/J4/SW1)" }}
    ],
    actions: [
      "<strong>按顺序摆件</strong>：先摆 43 颗 0603 阻容和磁珠 <code>FB1</code> → 再摆 <code>D1/D2/Q1/Q2/U3/U4</code> → 最后轻放 <code>U2 (ES7210)</code> 和 <code>U5 (QMI8658A)</code>。",
      "<strong>核对 4 个必查极性</strong>：<code>U2</code> 圆点朝左上、<code>U5</code> 圆点朝左下、<code>D1</code> 竖杠(-)朝下、<code>D2</code> 绿点(-)朝下（对照板边 <code>+ / -</code>）。",
      "<strong>上加热台 220℃</strong>：看到锡膏瞬间变银亮、所有 0603 自动拉正后保持 <code>15 秒</code>，立即关机/平移至隔热垫自然冷却。"
    ],
    warn: "冷却后用手机微距拍一圈 U2 (0.4mm QFN-32) 四边：若有 2 脚连锡，趁现在最方便，涂点助焊膏用刀头烙铁一拖即开！",
    visual: () => `
      <img src="${{IMG.d3full}}" onclick="openLightbox(this.src)" alt="顶层 3D 实景图" />
      <div class="visual-caption">🧊 嘉立创 EDA 顶层 3D 实景参考图（点击放大）· 第 1 次暂不放右侧银色 J4、底部白色 J2、左侧 SW1</div>
    `
  }},
  {{
    short: "铺硅胶垫翻面",
    badge: "STEP 5 / 8 · 翻面防压绝招",
    badgeClass: "b-blue",
    title: "加热台铺 2mm 导热硅胶垫 → 翻面让底层朝上",
    lead: "因为还没焊 J2/J4/SW1，顶层最高只有 1.1mm，铺一张 2mm 软硅胶垫就能完美贴平导热！",
    params: [
      {{ k: "垫平方案", v: "2.0 mm 软质导热硅胶垫" }},
      {{ k: "加热台预检", v: "务必先调低设定温度到 170℃！" }}
    ],
    actions: [
      "<strong>先把加热台设定温度从 220℃ 降到 170℃</strong>（非常重要！防止忘调温度把顶层烤化）。",
      "撕掉 <code>2.0 mm 导热硅胶垫</code> 两面保护膜，平整铺在已冷却的加热台中心。",
      "把焊好顶层的板子翻过来（<strong>顶层 51 颗朝下、底层光板朝上</strong>）轻轻放在硅胶垫上，让顶层器件自然陷进软硅胶里。"
    ],
    warn: "千万不要直接把焊好的顶层扣在裸露的硬铝板上！没有硅胶垫缓冲会压歪芯片且导热极不均匀。",
    visual: () => `
      <svg viewBox="0 0 640 360" style="width:100%;max-width:610px;">
        <!-- Title -->
        <text x="320" y="36" text-anchor="middle" fill="#7dd3fc" font-weight="800" font-size="16">翻面截面示意图：顶层 51 颗温柔陷进 2mm 软硅胶垫</text>
        <!-- Bottom components ready on upper face -->
        <rect x="135" y="122" width="44" height="18" rx="3" fill="#22c55e" fill-opacity="0.85"/>
        <text x="157" y="135" text-anchor="middle" fill="#052e16" font-weight="800" font-size="10">MK2</text>
        <rect x="225" y="110" width="190" height="30" rx="4" fill="#cbd5e1"/>
        <text x="320" y="129" text-anchor="middle" fill="#0f172a" font-weight="800" font-size="13">U1 · ESP32-S3-WROOM-1</text>
        <rect x="460" y="122" width="44" height="18" rx="3" fill="#22c55e" fill-opacity="0.85"/>
        <text x="482" y="135" text-anchor="middle" fill="#052e16" font-weight="800" font-size="10">MK1</text>
        <!-- Low temp paste dots -->
        <text x="320" y="96" text-anchor="middle" fill="#86efac" font-size="12" font-weight="700">▲ 底层 Bottom 朝上：Sn42Bi58 低温锡膏 (138℃ 化锡)</text>

        <!-- PCB -->
        <rect x="100" y="142" width="440" height="22" rx="4" fill="#1d4ed8" stroke="#60a5fa" stroke-width="1.5"/>
        <text x="320" y="157" text-anchor="middle" fill="#fff" font-size="12" font-weight="800">4 层 PCB (1.6mm，内部整面铜皮横向快速均温)</text>

        <!-- Soft Silicone Pad -->
        <rect x="85" y="164" width="470" height="44" rx="8" fill="#0284c7" fill-opacity="0.55" stroke="#38bdf8" stroke-width="2" stroke-dasharray="6,4"/>
        <!-- Top soldered components nestled inside soft pad -->
        <rect x="145" y="164" width="32" height="14" rx="2" fill="#f59e0b"/>
        <rect x="200" y="164" width="46" height="16" rx="2" fill="#f59e0b"/>
        <rect x="275" y="164" width="58" height="18" rx="2" fill="#f59e0b"/>
        <rect x="355" y="164" width="38" height="15" rx="2" fill="#f59e0b"/>
        <rect x="430" y="164" width="80" height="10" rx="2" fill="rgba(255,255,255,0.12)" stroke="#7dd3fc" stroke-dasharray="3,2"/>
        <text x="470" y="196" text-anchor="middle" fill="#bae6fd" font-size="11">J4 空区纯平紧贴</text>
        <text x="275" y="198" text-anchor="middle" fill="#e0f2fe" font-size="12" font-weight="700">2.0mm 软导热硅胶垫（温和包裹顶层 1.1mm 器件）</text>

        <!-- Hotplate -->
        <rect x="65" y="210" width="510" height="58" rx="10" fill="#7c2d12" stroke="#fb923c" stroke-width="2"/>
        <text x="320" y="245" text-anchor="middle" fill="#fed7aa" font-weight="900" font-size="18">🔥 加热台恒温设定：170℃（上限 ≤ 175℃）</text>

        <!-- Heat arrows -->
        <text x="160" y="305" text-anchor="middle" fill="#86efac" font-size="13" font-weight="700">✓ 170℃ &lt; 183℃ → 顶层焊点锁死不掉件</text>
        <text x="470" y="305" text-anchor="middle" fill="#86efac" font-size="13" font-weight="700">✓ 170℃ &gt; 138℃ → 底层 16 颗全融化归位</text>
      </svg>
      <div class="visual-caption">导热硅胶垫（6W/m·K）既保护顶层芯片不受压，又让热量均匀传到整个 4 层板</div>
    `
  }},
  {{
    short: "底层点低温膏",
    badge: "STEP 6 / 8 · 底层 16 颗一次摆齐",
    badgeClass: "b-green",
    title: "底层 Bottom：点涂 Sn42Bi58 (138℃) + 摆齐 16 颗",
    lead: "左侧图已为你水平镜像为「真实直视背面视角」，所有绿色丝印正向可读！",
    params: [
      {{ k: "使用焊料", v: "Sn42Bi58 (138℃ 低温)" }},
      {{ k: "本批数量", v: "底层全部 16 颗一次上齐" }}
    ],
    actions: [
      "<strong>四角麦克风 MK1–MK4（最关键！）</strong>：针筒给外圈 5 个方焊盘点薄锡膏，<strong>Pin 6 环形圈只在外环点极薄一圈，严禁挤进中间 0.60mm 圆孔！</strong> 麦的金属进音孔对准板孔放下。",
      "<strong>9 颗底层 0603</strong>：四角 4 颗 <code>C32–C35 (1uF)</code> + 下方一排 5 颗（从左到右：<code>C1(10uF) · R1(5.1k) · C3(10uF) · R5(5.1k) · R2(5.1k)</code>）。",
      "<strong>3 个大件</strong>：<code>U1 (ESP32-S3)</code> 天线端朝 12 点钟、<code>J1 (USB-C)</code> 插进 6 点钟双定位孔、<code>J3 (电池座)</code> 开口朝右并确认丝印 <code>+ / -</code>。"
    ],
    warn: "🚨 歌尔麦克风绝对红线：永远不要用洗板水或酒精清洗已经装上 MK1–MK4 的板子！液体流入拾音孔会直接报废麦克风。",
    visual: () => `
      <img src="${{IMG.bot2d}}" onclick="openLightbox(this.src)" alt="底层 2D 实物镜像图" />
      <div class="visual-caption">🔄 嘉立创 EDA 底层 2D 实物视角（已水平翻转，绿色丝印正向可读，点击放大！）</div>
    `
  }},
  {{
    short: "底层 170℃ 回流",
    badge: "STEP 7 / 8 · 第 2 次加热台",
    badgeClass: "b-green",
    title: "第 2 次加热台：170℃ 低温回流底层全部 16 颗！",
    lead: "全程无风流，麦克风振膜零损伤；顶层 183℃ 焊点纹丝不动！",
    params: [
      {{ k: "加热台温度", v: "170℃（硅胶垫热阻大可到 175℃）" }},
      {{ k: "保持时间", v: "看到 16 颗全化锡发亮后保持 20 秒" }}
    ],
    actions: [
      "开机升温至 <code>170℃</code>，因为中间隔了 <code>2mm</code> 导热硅胶垫，升温会比第一次慢约 20–30 秒——<strong>耐心等，切勿心急把温度拧到 190℃ 以上！</strong>",
      "观察 <code>C32–C35</code>、<code>MK1–MK4</code> 和 <code>U1</code> 四周邮票孔的 <code>Sn42Bi58</code> 低温锡膏全部化亮融平（板面实测约 150–160℃ 即全融）。",
      "保持 <code>20 秒</code> 后立即关机，等自然降温至 <code>&lt; 60℃</code> 再轻轻拿起（低温锡冷却凝固比中温锡略慢，没凉透前别碰 <code>U1</code> 和 <code>MK1–4</code>！）。"
    ],
    warn: "如果 U1 邮票孔个别脚吃锡不够饱满，别调高加热台温度！下台后用烙铁沾一点焊锡丝顺手补一下就非常完美。",
    visual: () => `
      <svg viewBox="0 0 640 360" style="width:100%;max-width:610px;">
        <!-- Temperature Curve Graph -->
        <rect x="35" y="25" width="570" height="295" rx="14" fill="#0b1322" stroke="#243452" stroke-width="1.5"/>
        <text x="320" y="55" text-anchor="middle" fill="#fff" font-weight="800" font-size="16">第 2 次加热台安全温控曲线（安全窗口：138℃ ~ 175℃）</text>

        <!-- Axes -->
        <line x1="85" y1="280" x2="575" y2="280" stroke="#475569" stroke-width="1.5"/>
        <line x1="85" y1="80" x2="85" y2="280" stroke="#475569" stroke-width="1.5"/>

        <!-- Danger Zone > 183C -->
        <rect x="86" y="80" width="488" height="44" fill="rgba(239,68,68,0.16)"/>
        <line x1="85" y1="124" x2="575" y2="124" stroke="#ef4444" stroke-width="2" stroke-dasharray="6,4"/>
        <text x="568" y="106" text-anchor="end" fill="#fca5a5" font-weight="800" font-size="12">🚫 183℃ 红线：顶层 Sn63Pb37 熔点（绝对禁止越线！）</text>

        <!-- Safe Reflow Window 138C..175C -->
        <rect x="86" y="135" width="488" height="48" fill="rgba(34,197,94,0.14)"/>
        <line x1="85" y1="183" x2="575" y2="183" stroke="#22c55e" stroke-width="1.5" stroke-dasharray="5,4"/>
        <text x="568" y="177" text-anchor="end" fill="#86efac" font-weight="700" font-size="11.5">✅ 138℃：底层 Sn42Bi58 开始融化</text>

        <!-- Actual Curve -->
        <path d="M 85 270 Q 170 250 230 183 T 330 144 L 410 144 Q 470 155 555 255" fill="none" stroke="#38bdf8" stroke-width="4" stroke-linecap="round"/>
        <!-- Peak marker -->
        <circle cx="370" cy="144" r="7" fill="#38bdf8" class="anim-heat"/>
        <rect x="285" y="148" width="170" height="24" rx="6" fill="#0f172a" stroke="#38bdf8"/>
        <text x="370" y="164" text-anchor="middle" fill="#7dd3fc" font-size="11.5" font-weight="800">保温 165–170℃ × 20秒</text>

        <!-- Y labels -->
        <text x="76" y="128" text-anchor="end" fill="#fca5a5" font-size="11" font-weight="700">183℃</text>
        <text x="76" y="150" text-anchor="end" fill="#7dd3fc" font-size="11" font-weight="700">170℃</text>
        <text x="76" y="187" text-anchor="end" fill="#86efac" font-size="11" font-weight="700">138℃</text>
        <text x="76" y="275" text-anchor="end" fill="#94a6c6" font-size="11">25℃</text>

        <!-- X labels -->
        <text x="150" y="298" text-anchor="middle" fill="#94a6c6" font-size="11">预热爬坡</text>
        <text x="370" y="298" text-anchor="middle" fill="#86efac" font-size="11" font-weight="700">底层 16 颗全融归位</text>
        <text x="515" y="298" text-anchor="middle" fill="#94a6c6" font-size="11">关机自然冷却</text>
      </svg>
      <div class="visual-caption">只要加热台不超 175℃，顶层 51 颗焊点全程处于 183℃ 固态安全区，绝不掉件！</div>
    `
  }},
  {{
    short: "收尾与首次上电",
    badge: "STEP 8 / 8 · 5 分钟收尾 + 点亮",
    badgeClass: "b-purple",
    title: "烙铁补焊 3 座子 + 加固 USB-C → 测无短路即可上电！",
    lead: "最后 5 分钟决定整机拔插寿命与一次点亮成功率。",
    params: [
      {{ k: "烙铁温度", v: "320 – 330℃ (Sn63Pb37 锡丝)" }},
      {{ k: "首电原则", v: "先测阻值 → 单插 USB → 再接屏和电池" }}
    ],
    actions: [
      "<strong>顶层烙铁手焊 3 个座子</strong>：<code>J2 (16P FPC座)</code> 涂助焊膏拖焊 16 脚（Pin 1 在右、Pin 16 在左）、<code>J4 (TF-01A)</code> 焊 8 信号脚 + 4 外壳脚、<code>SW1</code> 焊 4 脚（别进助焊膏）。",
      "<strong>底层加固 USB-C</strong>：给 <code>J1</code> 的 <strong>4 个镀铜椭圆固定槽</strong> 补满 <code>Sn63Pb37</code> 焊锡丝，再顺手给 <code>J3</code> 两个固定耳补锡，拔插超牢！",
      "<strong>防烧板 3 连测</strong>：① 万用表测 <code>+5V / VSYS / +3V3</code> 对地无短路 → ② <strong>不插电池不插屏</strong>单插 USB-C 测 <code>+3V3 = 3.30V</code> 且电脑识别 ESP32-S3 → ③ 断电再插屏幕与锂电池（核对板背 <code>+ / -</code>）！"
    ],
    warn: "⚡ 电池插 J3 前务必肉眼确认：红线 (+) 接 Pin 1「+」，黑线 (-) 接 Pin 2「-」！反接会瞬间烧毁 TP4057 和 LDO。",
    visual: () => `
      <img src="${{IMG.d3sig}}" onclick="openLightbox(this.src)" alt="顶层 3D 丝印完成图" />
      <div class="visual-caption">🎉 完工！XinLiQiu v3.2 · design by ybz —— 去下方「首次上电前 5 步自检」逐项打钩即可点亮！</div>
    `
  }}
];

const SAFETY_ITEMS = [
  {{ id: "s1", title: "1. 万用表蜂鸣档测 4 路电源对地（断电、不插电池）", desc: "分别测 +5V、VSYS、+3V3、3V3_ANA 对 GND：无持续蜂鸣短路，正向阻值 > 1kΩ。" }},
  {{ id: "s2", title: "2. 手机微距复检 U2 (ES7210)、U5 (QMI8658A)、J1 (USB-C) 与 J2 (16P FPC)", desc: "确认密脚无连锡/立碑；核对 D1 阴极(-)朝下(VSYS)、D2 绿点(-)朝下(-)。" }},
  {{ id: "s3", title: "3. 单插 USB-C 上电（先不插电池、不插屏幕！）", desc: "测 U4 Pin 5 (+3V3) 为 3.28–3.33V，芯片不发烫，D2 红色充电指示灯亮或微闪。" }},
  {{ id: "s4", title: "4. 电脑 USB 识别 ESP32-S3", desc: "设备管理器直接出现 USB JTAG/serial debug unit (COM口)，代表主控供电/复位/USB 全通！" }},
  {{ id: "s5", title: "5. 断电后接屏幕与锂电池（最后一步）", desc: "电池红线(+)对准底层丝印「+」(Pin 1)，黑线(-)对准「-」(Pin 2)；16P 屏幕排线折弯插入 J2 扣紧翻盖。" }}
];

/* ==================== STATE & PLAYER LOGIC ==================== */
const LS_PARTS = "xinliqiu_v32_soldered_parts_v1";
const LS_SAFETY = "xinliqiu_v32_safety_checks_v1";
let doneParts = new Set(JSON.parse(localStorage.getItem(LS_PARTS) || "[]"));
let doneSafety = new Set(JSON.parse(localStorage.getItem(LS_SAFETY) || "[]"));

let curSlide = 0;
let isPlaying = false;
let playTimer = null;
let svgSide = 1;
let svgStage = 0;
let selectedDes = null;
let tableFilter = "all";

function renderChapters() {{
  document.getElementById("chapterStrip").innerHTML = SLIDES.map((s, i) => `
    <button class="chap-btn ${{i===curSlide?'active':''}}" onclick="goSlide(${{i}}, true)">
      <span class="cnum">STEP ${{i+1}}</span>
      <span class="cname">${{s.short}}</span>
    </button>
  `).join("");
}}

function renderSlide() {{
  const s = SLIDES[curSlide];
  renderChapters();
  document.getElementById("slideVisual").innerHTML = s.visual();
  const badge = document.getElementById("slideBadge");
  badge.className = "slide-step-badge " + s.badgeClass;
  badge.textContent = s.badge;
  document.getElementById("slideTitle").textContent = s.title;
  document.getElementById("slideLead").textContent = s.lead;
  document.getElementById("slideParams").innerHTML = s.params.map(p => `
    <div class="param-card"><span class="pk">${{p.k}}</span><span class="pv">${{p.v}}</span></div>
  `).join("");
  document.getElementById("slideActions").innerHTML = s.actions.map((a, idx) => `
    <li><span class="dot">${{idx+1}}</span><div>${{a}}</div></li>
  `).join("");
  const warn = document.getElementById("slideWarn");
  if (s.warn) {{
    warn.style.display = "block";
    warn.innerHTML = s.warn;
  }} else {{
    warn.style.display = "none";
  }}
  document.getElementById("slideCounter").textContent = `${{curSlide + 1}} / ${{SLIDES.length}}`;
  animateAutoBar();
}}

function animateAutoBar() {{
  const fill = document.getElementById("autoFill");
  fill.style.transition = "none";
  fill.style.width = "0%";
  if (isPlaying) {{
    const ms = Number(document.getElementById("speedSel").value || 8000);
    requestAnimationFrame(() => {{
      requestAnimationFrame(() => {{
        fill.style.transition = `width ${{ms}}ms linear`;
        fill.style.width = "100%";
      }});
    }});
  }}
}}

function goSlide(idx, userAction = false) {{
  curSlide = (idx + SLIDES.length) % SLIDES.length;
  renderSlide();
  if (userAction && isPlaying) restartTimerIfPlaying();
}}

function nextSlide() {{ goSlide(curSlide + 1, true); }}
function prevSlide() {{ goSlide(curSlide - 1, true); }}

function togglePlay() {{
  isPlaying = !isPlaying;
  const btn = document.getElementById("btnPlay");
  if (isPlaying) {{
    btn.textContent = "⏸ 暂停演示";
    btn.classList.remove("primary");
    btn.classList.add("playing");
    startTimer();
  }} else {{
    btn.textContent = "▶ 自动播放演示";
    btn.classList.remove("playing");
    btn.classList.add("primary");
    stopTimer();
  }}
  animateAutoBar();
}}

function startTimer() {{
  stopTimer();
  const ms = Number(document.getElementById("speedSel").value || 8000);
  playTimer = setInterval(() => {{
    if (curSlide < SLIDES.length - 1) {{
      curSlide++;
      renderSlide();
    }} else {{
      // Stop cleanly on final slide
      togglePlay();
    }}
  }}, ms);
}}

function stopTimer() {{
  if (playTimer) {{ clearInterval(playTimer); playTimer = null; }}
}}

function restartTimerIfPlaying() {{
  if (isPlaying) {{ startTimer(); animateAutoBar(); }}
}}

document.addEventListener("keydown", e => {{
  if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "SELECT")) return;
  if (e.key === "ArrowRight") nextSlide();
  else if (e.key === "ArrowLeft") prevSlide();
  else if (e.key === " ") {{ e.preventDefault(); togglePlay(); }}
}});

/* ==================== WORKBENCH TABS & LOCATOR ==================== */
function switchWb(id, btn) {{
  document.querySelectorAll(".wtab").forEach(b => b.classList.remove("active"));
  document.querySelectorAll(".wb-pane").forEach(p => p.classList.remove("active"));
  if (btn) btn.classList.add("active");
  document.getElementById(id).classList.add("active");
  if (id === "wb-loc") renderSvg();
}}

function openLightbox(src) {{
  document.getElementById("lightboxImg").src = src;
  document.getElementById("lightbox").classList.add("open");
}}

function saveState() {{
  localStorage.setItem(LS_PARTS, JSON.stringify([...doneParts]));
  localStorage.setItem(LS_SAFETY, JSON.stringify([...doneSafety]));
}}

function updateProgress() {{
  const cnt = doneParts.size;
  const pct = Math.round((cnt / PARTS.length) * 100);
  document.getElementById("progText").textContent = `${{cnt}}/${{PARTS.length}} (${{pct}}%)`;
  document.getElementById("progFill").style.width = `${{pct}}%`;
}}

function resetProgress() {{
  if (!confirm("确定清空全部勾选进度？")) return;
  doneParts.clear(); doneSafety.clear();
  saveState(); updateProgress(); renderSafety(); renderTable(); renderSvg();
}}

function setSvgSide(side) {{
  svgSide = side;
  document.getElementById("btnSideTop").classList.toggle("active", side === 1);
  document.getElementById("btnSideBot").classList.toggle("active", side === 2);
  renderSvg();
}}

function setSvgStage(st) {{ svgStage = st; renderSvg(); }}

function stageColor(st) {{ return st === 1 ? "#f59e0b" : st === 2 ? "#22c55e" : "#38bdf8"; }}

function renderSvg() {{
  const svg = document.getElementById("pcbSvg");
  const scale = 250 / 866.14;
  const mapPt = (x, y) => {{
    let dx = x - 2000, dy = y - 2000;
    if (svgSide === 2) dx = -dx;
    return [300 + dx * scale, 300 - dy * scale];
  }};
  let h = `
    <circle cx="300" cy="300" r="250" fill="#0f2342" stroke="#38bdf8" stroke-width="2.5"/>
    <rect x="200" y="65" width="200" height="78" rx="8" fill="rgba(56,189,248,0.06)" stroke="rgba(56,189,248,0.3)" stroke-dasharray="5,4"/>
    <text x="300" y="92" text-anchor="middle" fill="#7dd3fc" font-size="11" font-weight="700">12点钟 · 天线净空 / 丝印区</text>
    <text x="300" y="575" text-anchor="middle" fill="#93a4c3" font-size="11">6点钟 USB-C (${{svgSide===1?'顶层 Top 正视':'底层 Bottom 翻转直视'}})</text>
  `;
  for (const [hx, hy, lbl] of [[16.8,-8.8,"H1"],[-18.4,-0.4,"H2"],[-8.4,-17.2,"H3"],[8.4,-17.2,"H4"]]) {{
    const [sx, sy] = mapPt(2000 + hx*39.37, 2000 + hy*39.37);
    h += `<circle cx="${{sx.toFixed(1)}}" cy="${{sy.toFixed(1)}}" r="12" fill="#05080f" stroke="#475569" stroke-width="1.5"/>`;
    h += `<text x="${{sx.toFixed(1)}}" y="${{(sy+3.5).toFixed(1)}}" text-anchor="middle" fill="#64748b" font-size="9">${{lbl}}</text>`;
  }}
  for (const [mx, my] of [[13.8,14.55],[-13.8,14.55],[-13.8,-14.55],[13.8,-14.55]]) {{
    const [sx, sy] = mapPt(2000 + mx*39.37, 2000 + my*39.37);
    h += `<circle cx="${{sx.toFixed(1)}}" cy="${{sy.toFixed(1)}}" r="5" fill="#05080f" stroke="#22c55e" stroke-width="1.5"/>`;
  }}
  const vis = PARTS.filter(p => p.layer === svgSide && (svgStage === 0 || p.stage === svgStage));
  for (const p of vis) {{
    const [sx, sy] = mapPt(p.x, p.y);
    const isSel = p.des === selectedDes;
    const isDone = doneParts.has(p.des);
    const col = isDone ? "#475569" : stageColor(p.stage);
    const r = p.polarized ? (isSel ? 12 : 9) : (isSel ? 9.5 : 6.5);
    h += `<g style="cursor:pointer" onclick="selectPart('${{p.des}}')">`;
    if (isSel) h += `<circle cx="${{sx.toFixed(1)}}" cy="${{sy.toFixed(1)}}" r="${{r+6}}" fill="none" stroke="#fff" stroke-width="2" stroke-dasharray="3,2"/>`;
    h += `<circle cx="${{sx.toFixed(1)}}" cy="${{sy.toFixed(1)}}" r="${{r}}" fill="${{col}}" fill-opacity="${{isDone?0.45:0.9}}" stroke="${{isSel?'#fff':'#080d17'}}" stroke-width="1.5"/>`;
    h += `<text x="${{sx.toFixed(1)}}" y="${{(sy-r-3).toFixed(1)}}" text-anchor="middle" fill="${{isSel?'#fff':'#e2e8f0'}}" font-size="${{isSel?11:9}}" font-weight="${{p.polarized||isSel?700:500}}">${{p.des}}</text></g>`;
  }}
  svg.innerHTML = h;
}}

function selectPart(des) {{
  selectedDes = des;
  const p = PARTS.find(x => x.des === des);
  if (!p) return;
  setSvgSide(p.layer);
  const isDone = doneParts.has(p.des);
  document.getElementById("partInspector").innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
      <strong style="font-size:17px; color:#fff;">${{p.des}} · ${{p.val}}</strong>
      <label style="font-size:12.5px; cursor:pointer; color:#86efac; display:flex; align-items:center; gap:5px;">
        <input type="checkbox" ${{isDone?'checked':''}} onchange="togglePart('${{p.des}}')" style="accent-color:#22c55e;width:15px;height:15px;"/> 已焊
      </label>
    </div>
    <div style="font-size:12px; color:#93c5fd; margin:6px 0;">立创编号：<code>${{p.supId}}</code> · 封装：<code>${{p.fp}}</code></div>
    <div style="font-size:12.5px; color:#fcd34d; margin:4px 0;"><strong>${{p.stageLabel}}</strong> · ${{p.paste}}</div>
    <div style="font-size:13px; color:#e2e8f0; margin-top:8px; line-height:1.55;">💡 ${{p.tip}}</div>
  `;
  renderTable();
}}

function renderQuickChips() {{
  const keys = ["U2","U5","U3","U4","D1","D2","J2","J4","SW1","U1","MK1","MK2","MK3","MK4","J1","J3"];
  document.getElementById("quickChips").innerHTML = keys.map(k => `
    <button class="pill-btn" onclick="selectPart('${{k}}')">${{k}}</button>
  `).join("");
}}

function togglePart(des) {{
  if (doneParts.has(des)) doneParts.delete(des); else doneParts.add(des);
  saveState(); updateProgress(); renderTable(); renderSvg();
  if (selectedDes === des) selectPart(des);
}}

function renderSafety() {{
  document.getElementById("safetyChecks").innerHTML = SAFETY_ITEMS.map(it => {{
    const ck = doneSafety.has(it.id);
    return `
      <label class="check-card ${{ck?'done':''}}">
        <input type="checkbox" ${{ck?'checked':''}} onchange="toggleSafety('${{it.id}}')" />
        <div>
          <div class="ck-title" style="font-weight:700; font-size:14px;">${{it.title}}</div>
          <div style="font-size:13px; color:var(--muted); margin-top:2px;">${{it.desc}}</div>
        </div>
      </label>
    `;
  }}).join("");
}}

function toggleSafety(id) {{
  if (doneSafety.has(id)) doneSafety.delete(id); else doneSafety.add(id);
  saveState(); renderSafety();
}}

function setTableFilter(f, btn) {{
  tableFilter = f;
  document.querySelectorAll("[data-filter]").forEach(b => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  renderTable();
}}

function renderTable() {{
  const q = (document.getElementById("searchBox").value || "").trim().toLowerCase();
  const list = PARTS.filter(p => {{
    if (tableFilter === "s1" && p.stage !== 1) return false;
    if (tableFilter === "s2" && p.stage !== 2) return false;
    if (tableFilter === "s3" && p.stage !== 3) return false;
    if (tableFilter === "todo" && doneParts.has(p.des)) return false;
    if (q && !`${{p.des}} ${{p.val}} ${{p.supId}} ${{p.fp}} ${{p.paste}} ${{p.tip}}`.toLowerCase().includes(q)) return false;
    return true;
  }}).sort((a,b) => a.stage - b.stage || a.des.localeCompare(b.des, undefined, {{numeric:true}}));

  document.getElementById("partsTbody").innerHTML = list.map(p => {{
    const isDone = doneParts.has(p.des);
    const badge = p.stage===1 ? "tag-gold" : p.stage===2 ? "tag-green" : "tag-blue";
    return `
      <tr class="${{isDone?'row-done':''}} ${{p.des===selectedDes?'row-selected':''}}">
        <td><input type="checkbox" ${{isDone?'checked':''}} onchange="togglePart('${{p.des}}')" style="width:16px;height:16px;accent-color:#22c55e;cursor:pointer;" /></td>
        <td><a href="#wb-loc" onclick="switchWb('wb-loc', document.querySelectorAll('.wtab')[0]); selectPart('${{p.des}}');" style="color:#7dd3fc;font-weight:800;text-decoration:none;">${{p.des}}</a>${{p.polarized?' ⚠️':''}}</td>
        <td><span class="tag ${{badge}}">${{p.stageLabel}}</span></td>
        <td><strong>${{p.val}}</strong><div style="font-size:11px;color:var(--muted);">${{p.fp}}</div></td>
        <td><code>${{p.supId}}</code></td>
        <td style="font-size:12px;">${{p.paste}}</td>
        <td style="font-size:12px;color:#cbd5e1;max-width:340px;">${{p.tip}}</td>
      </tr>
    `;
  }}).join("");
}}

// Init
renderSlide();
renderQuickChips();
renderSvg();
renderSafety();
renderTable();
updateProgress();
</script>
</body>
</html>
"""
    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Upgraded PPT-style HTML manual: {HTML_OUT} ({os.path.getsize(HTML_OUT)//1024} KB)")


if __name__ == "__main__":
    main()
