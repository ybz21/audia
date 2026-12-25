"""
Zero-dependency Native OOXML PowerPoint (.pptx) Builder for XinLiQiu v3.2 Soldering Guide.
Generates a 100% Microsoft PowerPoint & WPS Office compatible 16:9 widescreen 8-slide deck
combining real EasyEDA Pro 3D/2D renders and crisp high-DPI process diagrams.
"""

import os
import zipfile
import struct
from xml.sax.saxutils import escape

EMU_PER_INCH = 914400
SLIDE_W = int(13.333333 * EMU_PER_INCH)  # 12192000 EMU (16:9 widescreen)
SLIDE_H = int(7.5 * EMU_PER_INCH)        # 6858000 EMU


def png_size(path):
    with open(path, "rb") as f:
        header = f.read(24)
    w, h = struct.unpack(">II", header[16:24])
    return w, h


def box_xml(shape_id, name, x, y, cx, cy, fill_hex=None, line_hex=None, line_pt=1.5, radius=18000):
    fill = f'<a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill>' if fill_hex else '<a:noFill/>'
    ln = (
        f'<a:ln w="{int(line_pt * 12700)}"><a:solidFill><a:srgbClr val="{line_hex}"/></a:solidFill></a:ln>'
        if line_hex
        else '<a:ln><a:noFill/></a:ln>'
    )
    prst = "roundRect" if radius else "rect"
    av = f'<a:avLst><a:gd name="adj" fmla="val {radius}"/></a:avLst>' if radius else "<a:avLst/>"
    return f"""
    <p:sp>
      <p:nvSpPr>
        <p:cNvPr id="{shape_id}" name="{escape(name)}"/>
        <p:cNvSpPr/>
        <p:nvPr/>
      </p:nvSpPr>
      <p:spPr>
        <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
        <a:prstGeom prst="{prst}">{av}</a:prstGeom>
        {fill}
        {ln}
      </p:spPr>
      <p:txBody><a:bodyPr/><a:lstStyle/><a:p/></p:txBody>
    </p:sp>"""


def text_xml(shape_id, name, x, y, cx, cy, paragraphs, fill_hex=None, line_hex=None, radius=0, pad_lr=91440, pad_tb=55000, v_anchor="t"):
    """paragraphs: list of (text, font_pt, color_hex, bold, align, space_after_pt)"""
    fill = f'<a:solidFill><a:srgbClr val="{fill_hex}"/></a:solidFill>' if fill_hex else '<a:noFill/>'
    ln = (
        f'<a:ln w="19050"><a:solidFill><a:srgbClr val="{line_hex}"/></a:solidFill></a:ln>'
        if line_hex
        else '<a:ln><a:noFill/></a:ln>'
    )
    prst = "roundRect" if radius else "rect"
    av = f'<a:avLst><a:gd name="adj" fmla="val {radius}"/></a:avLst>' if radius else "<a:avLst/>"
    p_xmls = []
    for text, pt, color, bold, align, spc in paragraphs:
        b_attr = ' b="1"' if bold else ""
        sz = int(pt * 100)
        spc_xml = f'<a:spcAft><a:spcPts val="{int(spc * 100)}"/></a:spcAft>' if spc else ""
        p_xmls.append(f"""
        <a:p>
          <a:pPr algn="{align}" marL="0" indent="0">{spc_xml}<a:lnSpc><a:spcPct val="118000"/></a:lnSpc></a:pPr>
          <a:r>
            <a:rPr lang="zh-CN" sz="{sz}"{b_attr} dirty="0">
              <a:solidFill><a:srgbClr val="{color}"/></a:solidFill>
              <a:latin typeface="Microsoft YaHei UI"/>
              <a:ea typeface="Microsoft YaHei UI"/>
            </a:rPr>
            <a:t>{escape(text)}</a:t>
          </a:r>
        </a:p>""")
    return f"""
    <p:sp>
      <p:nvSpPr>
        <p:cNvPr id="{shape_id}" name="{escape(name)}"/>
        <p:cNvSpPr txBox="1"/>
        <p:nvPr/>
      </p:nvSpPr>
      <p:spPr>
        <a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
        <a:prstGeom prst="{prst}">{av}</a:prstGeom>
        {fill}
        {ln}
      </p:spPr>
      <p:txBody>
        <a:bodyPr wrap="square" lIns="{pad_lr}" rIns="{pad_lr}" tIns="{pad_tb}" bIns="{pad_tb}" anchor="{v_anchor}"/>
        <a:lstStyle/>
        {''.join(p_xmls)}
      </p:txBody>
    </p:sp>"""


def pic_xml(shape_id, name, r_id, x, y, max_cx, max_cy, img_w, img_h):
    """Aspect-ratio preserving centered picture placement inside (x, y, max_cx, max_cy)."""
    scale = min(max_cx / img_w, max_cy / img_h)
    cx = int(img_w * scale)
    cy = int(img_h * scale)
    ox = x + (max_cx - cx) // 2
    oy = y + (max_cy - cy) // 2
    return f"""
    <p:pic>
      <p:nvPicPr>
        <p:cNvPr id="{shape_id}" name="{escape(name)}"/>
        <p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr>
        <p:nvPr/>
      </p:nvPicPr>
      <p:blipFill>
        <a:blip r:embed="{r_id}"/>
        <a:stretch><a:fillRect/></a:stretch>
      </p:blipFill>
      <p:spPr>
        <a:xfrm><a:off x="{ox}" y="{oy}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
        <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
      </p:spPr>
    </p:pic>"""


def build_slide_xml(idx, s, img_path):
    iw, ih = png_size(img_path)
    in_ = EMU_PER_INCH
    shapes = []
    sid = 2

    # Header bar
    shapes.append(box_xml(sid, "HeaderBg", 0, 0, SLIDE_W, int(0.88 * in_), fill_hex="0F172A", radius=0)); sid += 1
    shapes.append(box_xml(sid, "HeaderLine", 0, int(0.88 * in_), SLIDE_W, int(0.025 * in_), fill_hex="243452", radius=0)); sid += 1
    # Step badge pill
    shapes.append(text_xml(
        sid, "Badge", int(0.45 * in_), int(0.20 * in_), int(2.75 * in_), int(0.46 * in_),
        [(s["badge"], 12, s["accent"], True, "ctr", 0)],
        fill_hex="16243E", line_hex=s["accent"], radius=45000, pad_lr=35000, pad_tb=20000, v_anchor="ctr"
    )); sid += 1
    # Slide Title
    shapes.append(text_xml(
        sid, "Title", int(3.35 * in_), int(0.16 * in_), int(8.1 * in_), int(0.56 * in_),
        [(s["title"], 20.5, "FFFFFF", True, "l", 0)], v_anchor="ctr"
    )); sid += 1
    # Brand & Page num
    shapes.append(text_xml(
        sid, "PageNum", int(11.45 * in_), int(0.20 * in_), int(1.50 * in_), int(0.46 * in_),
        [(f"XinLiQiu v3.2  {idx}/8", 11.5, "94A6C6", True, "r", 0)], v_anchor="ctr"
    )); sid += 1

    # Left Visual Card
    lx, ly, lw, lh = int(0.45 * in_), int(1.12 * in_), int(7.25 * in_), int(5.95 * in_)
    shapes.append(box_xml(sid, "VisualCard", lx, ly, lw, lh, fill_hex="060B14", line_hex="243452", line_pt=1.5, radius=16000)); sid += 1
    shapes.append(pic_xml(sid, "VisualImg", "rId2", lx + int(0.18 * in_), ly + int(0.18 * in_), lw - int(0.36 * in_), lh - int(0.68 * in_), iw, ih)); sid += 1
    shapes.append(text_xml(
        sid, "Caption", lx + int(0.18 * in_), ly + lh - int(0.46 * in_), lw - int(0.36 * in_), int(0.38 * in_),
        [(s["caption"], 11, "93C5FD", False, "ctr", 0)], v_anchor="ctr"
    )); sid += 1

    # Right Action Column
    rx, rw = int(7.95 * in_), int(4.93 * in_)
    # 2 KPI Param Cards
    pw = int(2.38 * in_)
    ph = int(0.95 * in_)
    for pi, (pk, pv) in enumerate(s["params"]):
        px = rx + pi * int(2.55 * in_)
        shapes.append(text_xml(
            sid, f"Param{pi}", px, ly, pw, ph,
            [(pk, 10.5, "94A6C6", False, "l", 3), (pv, 13.5, s["accent"], True, "l", 0)],
            fill_hex="131E35", line_hex="253657", radius=16000, pad_lr=110000, pad_tb=70000, v_anchor="ctr"
        )); sid += 1

    # 3 Big Simple Steps
    cur_y = ly + ph + int(0.20 * in_)
    bullet_h = int(1.15 * in_) if s["warn"] else int(1.42 * in_)
    for bi, (b_head, b_body) in enumerate(s["bullets"]):
        shapes.append(text_xml(
            sid, f"Bullet{bi}", rx, cur_y, rw, bullet_h,
            [(f"{bi+1}. {b_head}", 14, "FFFFFF", True, "l", 4), (b_body, 12, "CBD5E1", False, "l", 0)],
            fill_hex="15223B", line_hex="26385A", radius=14000, pad_lr=125000, pad_tb=70000, v_anchor="ctr"
        )); sid += 1
        cur_y += bullet_h + int(0.14 * in_)

    # Optional Red Warning Box at bottom right
    if s["warn"]:
        wh = (ly + lh) - cur_y
        shapes.append(text_xml(
            sid, "WarnBox", rx, cur_y, rw, wh,
            [("⚠ 必看防踩坑提醒", 12, "FCA5A5", True, "l", 3), (s["warn"], 11.5, "FECACA", False, "l", 0)],
            fill_hex="2E1218", line_hex="EF4444", radius=14000, pad_lr=125000, pad_tb=60000, v_anchor="ctr"
        )); sid += 1

    # Footer micro strip
    shapes.append(text_xml(
        sid, "Footer", int(0.45 * in_), int(7.14 * in_), int(12.4 * in_), int(0.28 * in_),
        [("心力球 XinLiQiu v3.2 · 4层 Ø44.0mm · design by ybz   |   双次加热台焊接指南（按键盘 ← / → 翻页放映）", 9.5, "64748B", False, "ctr", 0)],
        v_anchor="ctr"
    ))

    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
       xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg>
      <p:bgPr>
        <a:solidFill><a:srgbClr val="080D17"/></a:solidFill>
        <a:effectLst/>
      </p:bgPr>
    </p:bg>
    <p:spTree>
      <p:nvGrpSpPr>
        <p:cNvPr id="1" name=""/>
        <p:cNvGrpSpPr/>
        <p:nvPr/>
      </p:nvGrpSpPr>
      <p:grpSpPr>
        <a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm>
      </p:grpSpPr>
      {''.join(shapes)}
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sld>"""


def create_pptx(out_path, slides, img_paths):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    n = len(slides)

    content_types_slides = "\n".join(
        f'  <Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        for i in range(1, n + 1)
    )
    content_types = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  <Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>
  <Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>
  <Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>
  <Override PartName="/ppt/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>
{content_types_slides}
</Types>"""

    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
</Relationships>"""

    sld_ids = "\n".join(f'    <p:sldId id="{255 + i}" r:id="rId{i + 1}"/>' for i in range(1, n + 1))
    presentation_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
                xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                saveSubsetFonts="1">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>
  <p:sldIdLst>
{sld_ids}
  </p:sldIdLst>
  <p:sldSz cx="{SLIDE_W}" cy="{SLIDE_H}"/>
  <p:notesSz cx="{SLIDE_H}" cy="{SLIDE_W}"/>
</p:presentation>"""

    pres_rels_slides = "\n".join(
        f'  <Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{i}.xml"/>'
        for i in range(1, n + 1)
    )
    pres_rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>
{pres_rels_slides}
</Relationships>"""

    slide_master_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="080D17"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
    </p:spTree>
  </p:cSld>
  <p:clrMap bg1="dk1" tx1="lt1" bg2="dk2" tx2="lt2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>
  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>
</p:sldMaster>"""

    slide_master_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="../theme/theme1.xml"/>
</Relationships>"""

    slide_layout_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
             type="blank" preserve="1">
  <p:cSld name="Blank">
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
    </p:spTree>
  </p:cSld>
  <p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>
</p:sldLayout>"""

    slide_layout_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>
</Relationships>"""

    theme_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="XinLiQiuDark">
  <a:themeElements>
    <a:clrScheme name="XinLiQiu">
      <a:dk1><a:srgbClr val="080D17"/></a:dk1><a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
      <a:dk2><a:srgbClr val="131E35"/></a:dk2><a:lt2><a:srgbClr val="CBD5E1"/></a:lt2>
      <a:accent1><a:srgbClr val="38BDF8"/></a:accent1><a:accent2><a:srgbClr val="F59E0B"/></a:accent2>
      <a:accent3><a:srgbClr val="22C55E"/></a:accent3><a:accent4><a:srgbClr val="A78BFA"/></a:accent4>
      <a:accent5><a:srgbClr val="EF4444"/></a:accent5><a:accent6><a:srgbClr val="06B6D4"/></a:accent6>
      <a:hlink><a:srgbClr val="38BDF8"/></a:hlink><a:folHlink><a:srgbClr val="A78BFA"/></a:folHlink>
    </a:clrScheme>
    <a:fontScheme name="YaHei">
      <a:majorFont><a:latin typeface="Microsoft YaHei UI"/><a:ea typeface="Microsoft YaHei UI"/><a:cs typeface=""/></a:majorFont>
      <a:minorFont><a:latin typeface="Microsoft YaHei UI"/><a:ea typeface="Microsoft YaHei UI"/><a:cs typeface=""/></a:minorFont>
    </a:fontScheme>
    <a:fmtScheme name="Default">
      <a:fillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:fillStyleLst>
      <a:lnStyleLst><a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="19050"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln><a:ln w="28575"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln></a:lnStyleLst>
      <a:effectStyleLst><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle><a:effectStyle><a:effectLst/></a:effectStyle></a:effectStyleLst>
      <a:bgFillStyleLst><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:bgFillStyleLst>
    </a:fmtScheme>
  </a:themeElements>
</a:theme>"""

    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("ppt/presentation.xml", presentation_xml)
        z.writestr("ppt/_rels/presentation.xml.rels", pres_rels)
        z.writestr("ppt/slideMasters/slideMaster1.xml", slide_master_xml)
        z.writestr("ppt/slideMasters/_rels/slideMaster1.xml.rels", slide_master_rels)
        z.writestr("ppt/slideLayouts/slideLayout1.xml", slide_layout_xml)
        z.writestr("ppt/slideLayouts/_rels/slideLayout1.xml.rels", slide_layout_rels)
        z.writestr("ppt/theme/theme1.xml", theme_xml)
        for i, (s, img_path) in enumerate(zip(slides, img_paths), start=1):
            z.write(img_path, f"ppt/media/image{i}.png")
            s_rels = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/image{i}.png"/>
</Relationships>"""
            z.writestr(f"ppt/slides/_rels/slide{i}.xml.rels", s_rels)
            z.writestr(f"ppt/slides/slide{i}.xml", build_slide_xml(i, s, img_path))
    print(f"Created {out_path} ({os.path.getsize(out_path)//1024} KB, {n} slides)")


def main():
    root = r"c:\Users\yanbi\Desktop\心力球"
    diag = r"C:\Users\yanbi\.gemini\antigravity\brain\439b5bd8-dd3f-4655-ac91-981bcd9a925e\scratch\ppt_imgs"
    render_dir = os.path.join(root, "04_效果图与仿真")
    out_pptx = os.path.join(root, "02_焊接与组装手册", "XinLiQiu_v3_2_焊接演示指南.pptx")

    # Fallback paths if run before folder move
    def pick(p1, p2):
        return p1 if os.path.exists(p1) else p2

    img_3d_full = pick(os.path.join(render_dir, "pcb_3d_top_full.png"), os.path.join(root, "showcase", "assets", "lceda_native_pcb_3d.png"))
    img_3d_sig  = pick(os.path.join(render_dir, "pcb_3d_top_signature.png"), os.path.join(root, "hardware", "production", "lceda_native_pcb_3d.png"))
    img_top_2d  = pick(os.path.join(render_dir, "pcb_2d_top.png"), os.path.join(root, "hardware", "production", "lceda_pcb_top_2d_sq.png"))
    img_bot_2d  = pick(os.path.join(render_dir, "pcb_2d_bottom_realview.png"), os.path.join(root, "hardware", "production", "lceda_pcb_bot_2d_realview.png"))

    slides = [
        {
            "badge": "STEP 1 / 8 · 准备耗材",
            "title": "只需买这 2 种锡膏 + 1 片导热硅胶垫",
            "accent": "38BDF8",
            "caption": "利用 45℃ 高低温差（183℃ vs 138℃），实现两次全加热台焊接零掉件",
            "params": [("① 中温锡膏（顶层）", "Sn63Pb37 · 183℃"), ("② 低温锡膏（底层）", "Sn42Bi58 · 138℃")],
            "bullets": [
                ("买两种 4 号粉针筒锡膏", "淘宝搜「Sn63Pb37 183度 4号粉」与「Sn42Bi58 138度 4号粉」，各 30–50g。"),
                ("买 1 片 2.0mm 软导热硅胶垫", "淘宝搜「导热硅胶垫 2mm 6W」（约 ¥5），第二次翻面垫在加热台上防压芯片。"),
                ("顺手备钢网与 0.5mm 焊锡丝", "嘉立创加购 0.12mm 顶层钢网（~¥15）；再备一卷 Sn63Pb37 焊锡丝做最后收尾。"),
            ],
            "warn": "",
        },
        {
            "badge": "STEP 2 / 8 · 总流程",
            "title": "先顶层 220℃ → 翻面底层 170℃ → 烙铁收尾",
            "accent": "22C55E",
            "caption": "3 步搞定双面 70 颗器件，全程无需热风枪，20 分钟轻松上手",
            "params": [("第 1 次加热台", "顶层 51 颗 · 220℃"), ("第 2 次加热台", "底层 16 颗 · 170℃")],
            "bullets": [
                ("先焊顶层 Top（51 颗）", "背面纯平直接贴加热台，把最精密的 U2(ES7210) 与 U5(QMI8658A) 一次焊好。"),
                ("垫硅胶翻面焊底层（16 颗）", "用 138℃ 低温锡膏 + 170℃ 加热台一次焊齐 ESP32、4 颗麦、USB-C 和 9 颗 0603。"),
                ("最后 5 分钟烙铁补 3 座子", "补焊顶层 J2/J4/SW1 并给 USB-C 4 个固定槽补焊锡丝，防烤化翻盖且拔插牢固。"),
            ],
            "warn": "第 1 次先不要放 J2 / J4 / SW1！否则翻面时会被凸起的 TF 卡槽顶斜，板子贴不到加热台。",
        },
        {
            "badge": "STEP 3 / 8 · 第 1 次准备",
            "title": "顶层 Top：对齐钢网，刷 Sn63Pb37 (183℃)",
            "accent": "F59E0B",
            "caption": "嘉立创 EDA 顶层 2D 高清装配图 · 重点对齐正中央 U2 (32脚) 与 U5 (14脚)",
            "params": [("本步焊料", "Sn63Pb37 (183℃)"), ("先跳过 3 处", "擦净 J2 / J4 / SW1")],
            "bullets": [
                ("卡稳圆板对齐钢网", "用废板卡住 Ø44mm 四周，确认正中央 U2 (0.4mm) 与 U5 焊盘 100% 居中。"),
                ("45° 一刀刮平抬起", "刮刀一次刮满 Sn63Pb37 锡膏后垂直抬起钢网，切勿反复来回刮糊。"),
                ("擦净 3 个塑胶座焊盘", "用棉签擦掉右侧 J4、下方 J2、最左 SW1 的锡膏，留到最后烙铁手焊。"),
            ],
            "warn": "没买钢网也可以：用针筒沿 U2/U5 四周引脚拉极细一条线（回流会自动分离），0603 点小米粒 1/3 大小即可。",
        },
        {
            "badge": "STEP 4 / 8 · 第 1 次加热台",
            "title": "顶层摆 51 颗 → 加热台 220℃ 一次回流！",
            "accent": "F59E0B",
            "caption": "嘉立创 EDA 顶层 3D 完整参考图（第 1 次暂不放右侧 J4、底部白色 J2、左侧 SW1）",
            "params": [("加热台设定", "215 – 225℃ × 15s"), ("本批数量", "顶层 51 颗芯片/阻容")],
            "bullets": [
                ("先小后大按序摆件", "先摆 43 颗 0603 与磁珠 FB1 → 再摆 D1/D2/Q1/Q2/U3/U4 → 最后轻放 U2 和 U5。"),
                ("核对 4 处必查极性", "U2 圆点朝左上、U5 圆点朝左下、D1 竖杠(-)朝下、D2 绿点(-)朝下（对照 +/-）。"),
                ("220℃ 化锡后自然冷却", "全部变亮拉正后保持 15 秒关机冷却，手机微距拍一圈检查 U2 四边无连锡。"),
            ],
            "warn": "若 U2 密脚有 2 脚连锡，趁现在涂点助焊膏用刀头烙铁一拖即开，比焊完背面再修容易 10 倍！",
        },
        {
            "badge": "STEP 5 / 8 · 翻面防压",
            "title": "铺 2mm 导热硅胶垫 → 翻面让底层朝上",
            "accent": "38BDF8",
            "caption": "翻面截面示意：顶层最高仅 1.1mm，温柔陷进 2mm 软硅胶垫零压损、均匀导热",
            "params": [("垫平耗材", "2.0mm 软导热硅胶垫"), ("首要动作", "先调低加热台到 170℃!")],
            "bullets": [
                ("先调低加热台设定到 170℃", "非常重要！先确认设定值 ≤ 175℃，防止忘调温度把朝下的顶层 183℃ 烤化。"),
                ("铺平 2.0mm 软导热硅胶垫", "撕掉双面保护膜平铺在加热台中心，作为顶层 51 颗芯片的缓冲导热床。"),
                ("顶层朝下轻轻压平", "把焊好顶层的板子翻面扣在硅胶垫上，让底层光板朝上准备摆件。"),
            ],
            "warn": "千万别把焊好的顶层直接扣在硬铝板上！没有软硅胶垫缓冲会把芯片压歪且导热极差。",
        },
        {
            "badge": "STEP 6 / 8 · 底层摆件",
            "title": "底层 Bottom：点 Sn42Bi58 (138℃) + 摆 16 颗",
            "accent": "22C55E",
            "caption": "嘉立创 EDA 底层 2D 实物镜像图（已翻转，所有绿色丝印正向可读，直接对照摆件！）",
            "params": [("本步焊料", "Sn42Bi58 (138℃)"), ("本批数量", "底层全部 16 颗一次上")],
            "bullets": [
                ("四角麦克风 MK1–MK4", "外圈 5 焊盘点薄膏；Pin6 环形圈只点外缘极薄一圈，严禁挤进中间 0.6mm 圆孔！"),
                ("9 颗底层 0603", "四角 C32–C35 (1uF) + 下方 5 颗（左到右：C1 10u · R1 5.1k · C3 10u · R5 5.1k · R2 5.1k）。"),
                ("3 个大件一次对位", "U1(ESP32) 天线朝 12 点钟、J1(USB-C) 插进 6 点双定位孔、J3(电池座) 核对 +/-。"),
            ],
            "warn": "麦克风绝对红线：永远不要用洗板水/酒精清洗装了 MK1–MK4 的板子！液体进拾音孔会直接报废！",
        },
        {
            "badge": "STEP 7 / 8 · 第 2 次加热台",
            "title": "第 2 次加热台：170℃ 低温回流底层 16 颗！",
            "accent": "22C55E",
            "caption": "黄金安全窗口（138℃ ~ 175℃）：底层 16 颗全化锡，顶层 183℃ 焊点全程固态锁死",
            "params": [("温度上限", "170℃（绝对 ≤ 175℃）"), ("保温时间", "全化锡发亮后保持 20s")],
            "bullets": [
                ("耐心等爬坡（勿拧高温度）", "隔了 2mm 硅胶垫升温会慢 20–30 秒，切勿心急调高到 190℃ 以上！"),
                ("观察 16 颗全融归位", "看到 MK1–MK4、C32–C35 和 U1 四周低温锡膏全部变亮融平，保持 20 秒即关机。"),
                ("凉透 (<60℃) 再拿板", "低温锡凝固略慢，彻底凉透前千万不要碰动 U1 和 4 颗麦克风。"),
            ],
            "warn": "全程零风流加热，比热风枪吹焊麦克风安全 10 倍！若 U1 个别邮票孔略瘦，下台用烙铁顺手补一下即可。",
        },
        {
            "badge": "STEP 8 / 8 · 收尾与点亮",
            "title": "5 分钟烙铁补 3 座子 + 加固 USB-C → 上电！",
            "accent": "A78BFA",
            "caption": "完工！XinLiQiu v3.2 · design by ybz —— 测完无短路即可插 USB-C 刷固件点亮",
            "params": [("烙铁温度", "320–330℃ (Sn63Pb37)"), ("首电口诀", "测阻值 → 单插USB → 接屏电")],
            "bullets": [
                ("顶层补焊 3 个塑胶座", "烙铁焊 J2(16P FPC，Pin1在右 Pin16在左)、J4(TF卡槽)、SW1(别进助焊膏)。"),
                ("底层加固 USB-C 固定槽", "用 Sn63Pb37 焊锡丝把 J1 的 4 个镀铜大槽和 J3 固定耳吃满锡，拔插超耐用。"),
                ("防烧板 3 步上电测试", "①测 +5V/VSYS/+3V3 对地无短路 → ②单插 USB 测 +3V3=3.3V 且识别 ESP32-S3 → ③断电接屏和电池。"),
            ],
            "warn": "插电池前务必核对底层丝印：红线 (+) 接 J3 Pin1「+」，黑线 (-) 接 Pin2「-」！反接会瞬间烧板！",
        },
    ]

    img_paths = [
        os.path.join(diag, "slide1_items.png"),
        os.path.join(diag, "slide2_flow.png"),
        img_top_2d,
        img_3d_full,
        os.path.join(diag, "slide5_pad.png"),
        img_bot_2d,
        os.path.join(diag, "slide7_curve.png"),
        img_3d_sig,
    ]
    create_pptx(out_pptx, slides, img_paths)


if __name__ == "__main__":
    main()
