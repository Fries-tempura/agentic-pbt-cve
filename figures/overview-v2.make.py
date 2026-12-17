#!/usr/bin/env python3
"""Overview figure of the CVE-based evaluation of agentic PBT, Sen Chen (Profile A) style.

Slide = figure at 1:1 print scale (ACM sigconf \textwidth = 17.794 cm).
Everything is native DrawingML: autoshapes, connectors glued to boxes, Tabler icons
converted to custGeom paths, rows grouped.
"""
import copy
import sys
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Cm, Pt, Emu
from svgelements import SVG, Path as SvgPath, Move, Line, CubicBezier, QuadraticBezier, Close

OUT = sys.argv[1] if len(sys.argv) > 1 else "overview.pptx"
ICON_DIR = Path(__file__).resolve().parent.parent / "icons" / "package" / "icons" / "outline"

FONT = "Gill Sans MT"
MONO = "Consolas"
BLACK = RGBColor(0, 0, 0)
GREY = RGBColor(0x59, 0x59, 0x59)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
TINT_A = RGBColor(0xF1, 0xF6, 0xEE)   # green
TINT_B = RGBColor(0xFD, 0xF4, 0xE8)   # peach
TINT_C = RGBColor(0xF2, 0xEF, 0xF8)   # lavender
RQ_BLUE = RGBColor(0xDC, 0xE6, 0xF1)

SLIDE_W, SLIDE_H = 17.794, 5.75
LW = Pt(0.5)

prs = Presentation()
prs.slide_width, prs.slide_height = Cm(SLIDE_W), Cm(SLIDE_H)
slide = prs.slides.add_slide(prs.slide_layouts[6])
SH = slide.shapes

# ---------------------------------------------------------------- theme fonts
theme_part = prs.slide_master.part.part_related_by(
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme")
theme = etree.fromstring(theme_part.blob)
for tag in ("a:majorFont", "a:minorFont"):
    el = theme.find(".//" + tag, namespaces={"a": "http://schemas.openxmlformats.org/drawingml/2006/main"})
    el.find(qn("a:latin")).set("typeface", FONT)
theme_part._blob = etree.tostring(theme, xml_declaration=True, encoding="UTF-8", standalone=True)


# ---------------------------------------------------------------- helpers
def strip_style(shape):
    st = shape._element.find(qn("p:style"))
    if st is not None:
        shape._element.remove(st)


def set_line(shape, width=LW, color=BLACK, dash=None, head=False, tail=False):
    ln = shape.line
    ln.width = width
    ln.color.rgb = color
    ln_el = shape._element.spPr.find(qn("a:ln"))
    if dash:
        d = etree.SubElement(ln_el, qn("a:prstDash"))
        d.set("val", dash)
        # prstDash must follow solidFill
        sf = ln_el.find(qn("a:solidFill"))
        if sf is not None:
            sf.addnext(d)
    if head:
        h = etree.SubElement(ln_el, qn("a:headEnd"))
        h.set("type", "triangle"); h.set("w", "sm"); h.set("len", "sm")
    if tail:
        t = etree.SubElement(ln_el, qn("a:tailEnd"))
        t.set("type", "triangle"); t.set("w", "sm"); t.set("len", "sm")


def no_line(shape):
    shape.line.fill.background()


def run_fmt(run, size, bold=False, italic=False, color=BLACK, font=FONT):
    f = run.font
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.name = font
    f.color.rgb = color
    # east-asian / complex script fall back to the same face
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:cs"):
        el = rpr.find(qn(tag))
        if el is None:
            el = etree.SubElement(rpr, qn(tag))
        el.set("typeface", font)


def fill_text(tf, lines, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, spacing=1.0):
    """lines: list of [ (text, size, opts), ... ] per paragraph; opts dict keys bold italic color font."""
    tf.word_wrap = True
    tf.auto_size = None
    tf.vertical_anchor = anchor
    for i, runs in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        for text, size, opts in runs:
            r = p.add_run()
            r.text = text
            run_fmt(r, size, **opts)


def set_margins(tf, l=0.05, t=0.03, r=0.05, b=0.03):
    tf.margin_left, tf.margin_right = Cm(l), Cm(r)
    tf.margin_top, tf.margin_bottom = Cm(t), Cm(b)


def box(x, y, w, h, lines, fill=WHITE, outline=True, shape=MSO_SHAPE.RECTANGLE, dash=None,
        align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE, margins=(0.06, 0.03, 0.06, 0.03), name=None):
    s = SH.add_shape(shape, Cm(x), Cm(y), Cm(w), Cm(h))
    strip_style(s)
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = 0.12
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid(); s.fill.fore_color.rgb = fill
    if outline:
        set_line(s, dash=dash)
    else:
        no_line(s)
    s.shadow.inherit = False
    if lines:
        set_margins(s.text_frame, *margins)
        fill_text(s.text_frame, lines, align=align, anchor=anchor)
    if name:
        s.name = name
    return s


def label(x, y, w, h, lines, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.TOP, name=None):
    t = SH.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    set_margins(t.text_frame, 0, 0, 0, 0)
    fill_text(t.text_frame, lines, align=align, anchor=anchor)
    if name:
        t.name = name
    return t


def connector(a, ia, b, ib, dash=None, arrow=True):
    c = SH.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, 0, 0)
    strip_style(c)
    c.begin_connect(a, ia)
    c.end_connect(b, ib)
    set_line(c, dash=dash, tail=arrow)
    return c


def block_arrow(x, y, w=0.42, h=0.48, name="block arrow"):
    s = SH.add_shape(MSO_SHAPE.RIGHT_ARROW, Cm(x), Cm(y), Cm(w), Cm(h))
    strip_style(s)
    s.adjustments[0] = 0.55   # shaft thickness
    s.adjustments[1] = 0.45   # head length
    s.fill.solid(); s.fill.fore_color.rgb = WHITE
    set_line(s)
    s.shadow.inherit = False
    s.name = name
    return s


def icon(name, x, y, size, stroke_pt=0.6, color=BLACK):
    """Tabler outline icon -> one custGeom shape, path only, round caps/joins."""
    svg = SVG.parse(str(ICON_DIR / f"{name}.svg"))
    paths = []
    for el in svg.elements():
        if not isinstance(el, SvgPath):
            continue
        if str(el.values.get("stroke", "")).lower() == "none":
            continue
        p = SvgPath(el)
        p.approximate_arcs_with_cubics()
        paths.append(p)
    K = 1000
    s = SH.add_shape(MSO_SHAPE.RECTANGLE, Cm(x), Cm(y), Cm(size), Cm(size))
    strip_style(s)
    sp = s._element.spPr
    prst = sp.find(qn("a:prstGeom"))
    cg = etree.Element(qn("a:custGeom"))
    for t in ("a:avLst", "a:gdLst", "a:ahLst", "a:cxnLst"):
        etree.SubElement(cg, qn(t))
    r = etree.SubElement(cg, qn("a:rect")); r.set("l", "0"); r.set("t", "0"); r.set("r", "r"); r.set("b", "b")
    pl = etree.SubElement(cg, qn("a:pathLst"))

    def pt(el_tag, parent, px, py):
        e = etree.SubElement(parent, qn(el_tag))
        p_ = etree.SubElement(e, qn("a:pt")); p_.set("x", str(int(round(px * K)))); p_.set("y", str(int(round(py * K))))
        return e

    for p in paths:
        path = etree.SubElement(pl, qn("a:path"))
        path.set("w", str(24 * K)); path.set("h", str(24 * K)); path.set("fill", "none")
        for seg in p:
            if isinstance(seg, Move):
                pt("a:moveTo", path, seg.end.x, seg.end.y)
            elif isinstance(seg, Line):
                pt("a:lnTo", path, seg.end.x, seg.end.y)
            elif isinstance(seg, CubicBezier):
                e = etree.SubElement(path, qn("a:cubicBezTo"))
                for q in (seg.control1, seg.control2, seg.end):
                    pp = etree.SubElement(e, qn("a:pt")); pp.set("x", str(int(round(q.x * K)))); pp.set("y", str(int(round(q.y * K))))
            elif isinstance(seg, QuadraticBezier):
                e = etree.SubElement(path, qn("a:quadBezTo"))
                for q in (seg.control, seg.end):
                    pp = etree.SubElement(e, qn("a:pt")); pp.set("x", str(int(round(q.x * K)))); pp.set("y", str(int(round(q.y * K))))
            elif isinstance(seg, Close):
                etree.SubElement(path, qn("a:close"))
    prst.addprevious(cg)
    sp.remove(prst)
    s.fill.background()
    ln = s.line
    ln.width = Pt(stroke_pt)
    ln.color.rgb = color
    ln_el = sp.find(qn("a:ln"))
    ln_el.set("cap", "rnd")
    etree.SubElement(ln_el, qn("a:round"))
    s.shadow.inherit = False
    s.name = f"icon {name}"
    return s


def group(shapes, name):
    g = SH.add_group_shape(shapes)
    g.name = name
    return g


# ---------------------------------------------------------------- geometry (cm)
SLIDE_H = 5.34
prs.slide_height = Cm(SLIDE_H)
TOP, PANEL_H = 0.12, 5.10            # panels y range
P_BOT = TOP + PANEL_H
ARR_Y = (TOP + P_BOT) / 2 - 0.24
T_BOX, T_DESC, T_FILE, T_TITLE, T_NUM, T_LAB = 6.0, 5.5, 5.5, 6.8, 6.8, 5.8
GAP, ARW = 0.08, 0.42                # gap around a block arrow, block arrow width

plain = dict()
grey = dict(color=GREY)
mono = dict(font=MONO, color=GREY)
ital = dict(italic=True)
ital_grey = dict(italic=True, color=GREY)

SRC_W, A_W, B_W, C_W = 1.95, 4.10, 3.70, 3.05
SRC_X = 0.05
A_X = SRC_X + SRC_W + GAP + ARW + GAP
B_X = A_X + A_W + GAP + ARW + GAP
C_X = B_X + B_W + GAP + ARW + GAP
R_X = C_X + C_W + GAP + ARW + GAP
R_W = SLIDE_W - R_X - 0.05


def panel_title(x, txt, name):
    return label(x + 0.14, TOP + 0.07, 3.0, 0.3, [[(txt, T_TITLE, dict(bold=True, italic=True))]],
                 align=PP_ALIGN.LEFT, name=name)


# ================================================================ source column
src_icon = icon("database", SRC_X + (SRC_W - 0.9) / 2, 1.25, 0.9)
src_lab = label(SRC_X, 2.25, SRC_W, 1.45, [
    [("GitHub Advisory DB", T_LAB, plain)],
    [("via OSV export", T_DESC, grey)],
    [("2,942 rows", T_NUM, dict(bold=True))],
    [("2,158 CVEs", T_DESC, grey)],
    [("694 packages", T_DESC, grey)],
], name="source label")
group([src_icon, src_lab], "Source: advisories")

block_arrow(SRC_X + SRC_W + GAP, ARR_Y, name="block arrow 1")

# ================================================================ panel (a)
panel_a = box(A_X, TOP, A_W, PANEL_H, None, fill=TINT_A, shape=MSO_SHAPE.ROUNDED_RECTANGLE, dash="dash", name="panel a")
panel_title(A_X, "(a) Dataset construction", "title a")
BW, BH, BX = 2.35, 0.80, A_X + 0.14
ys = [0.52, 1.72, 2.92, 4.12]
steps_a = [
    ("Advisory filtering", "fix commit in own repo", "build_dataset.py"),
    ("Patched-function lookup", "pre-patch AST, no test files", "enrich_functions.py"),
    ("Platform screening", "flag Windows-only CVEs", "platform_scan.py"),
    ("Pre-patch checkout", "HEAD = patch_commit^", "materialize.py"),
]
boxes_a = []
for (t, d, f), y in zip(steps_a, ys):
    boxes_a.append(box(BX, y, BW, BH, [
        [(t, T_BOX, plain)], [(d, T_DESC, grey)], [(f, T_FILE, mono)]], name=f"a: {t}"))
for u, v in zip(boxes_a, boxes_a[1:]):
    connector(u, 2, v, 0)

OX = BX + BW + 0.12
OW = A_X + A_W - 0.05 - OX
out_icon = icon("file-text", OX + (OW - 0.8) / 2, 1.25, 0.8)
out_lab = label(OX, 2.15, OW, 2.2, [
    [("17 CVE", T_NUM, dict(bold=True))],
    [("samples", T_NUM, dict(bold=True))],
    [("hand-picked", T_DESC, grey)],
    [("by 6 criteria", T_DESC, grey)],
    [("pre-patch source", T_DESC, grey)],
    [("target module", T_DESC, grey)],
    [("ground truth:", T_DESC, grey)],
    [("the fix patch", T_DESC, grey)],
], name="samples label")
elbow = SH.add_connector(MSO_CONNECTOR.ELBOW, 0, 0, 0, 0)
strip_style(elbow)
elbow.begin_connect(boxes_a[3], 3)
elbow.end_connect(out_lab, 1)
set_line(elbow, tail=True)
elbow.name = "a: to samples"
group([out_icon, out_lab], "a: 17 samples")
group(boxes_a, "a: steps")

block_arrow(A_X + A_W + GAP, ARR_Y, name="block arrow 2")

# ================================================================ polyline helper
def polyline(points_cm, name, dash=None, tail=True, width=LW):
    """Native custGeom open polyline in absolute slide coordinates (cm)."""
    xs = [p[0] for p in points_cm]; ys_ = [p[1] for p in points_cm]
    x0, y0, w, h = min(xs), min(ys_), max(xs) - min(xs), max(ys_) - min(ys_)
    s = SH.add_shape(MSO_SHAPE.RECTANGLE, Cm(x0), Cm(y0), Cm(max(w, 0.01)), Cm(max(h, 0.01)))
    strip_style(s)
    sp = s._element.spPr
    prst = sp.find(qn("a:prstGeom"))
    cg = etree.Element(qn("a:custGeom"))
    for t in ("a:avLst", "a:gdLst", "a:ahLst", "a:cxnLst"):
        etree.SubElement(cg, qn(t))
    r = etree.SubElement(cg, qn("a:rect")); r.set("l", "0"); r.set("t", "0"); r.set("r", "r"); r.set("b", "b")
    pl = etree.SubElement(cg, qn("a:pathLst"))
    path = etree.SubElement(pl, qn("a:path"))
    W, H = int(Cm(max(w, 0.01))), int(Cm(max(h, 0.01)))
    path.set("w", str(W)); path.set("h", str(H)); path.set("fill", "none")
    for i, (x, y) in enumerate(points_cm):
        e = etree.SubElement(path, qn("a:moveTo" if i == 0 else "a:lnTo"))
        pt_ = etree.SubElement(e, qn("a:pt")); pt_.set("x", str(int(Cm(x - x0)))); pt_.set("y", str(int(Cm(y - y0))))
    prst.addprevious(cg); sp.remove(prst)
    s.fill.background()
    set_line(s, width=width, dash=dash, tail=tail)
    s.shadow.inherit = False
    s.name = name
    return s


# ================================================================ panel (b)
panel_b = box(B_X, TOP, B_W, PANEL_H, None, fill=TINT_B, shape=MSO_SHAPE.ROUNDED_RECTANGLE, dash="dash", name="panel b")
panel_title(B_X, "(b) Agentic PBT run", "title b")
BBX = B_X + 0.14
B_BW, B_BH = 2.75, 0.80                       # step boxes; loop lane to their right
ys_b = [0.50, 1.42, 2.34, 3.26]
hs_b = [0.80, 0.80, 0.80, 1.04]
steps_b = [
    ("Understand target", ["introspection, read the source"], "inspect"),
    ("Propose properties", ["8 patterns; only what the", "code claims to hold"], None),
    ("Write and run tests", ["Hypothesis strategies, pytest"], "@given"),
    ("Triage and report", ["false alarm: refine the test", "real bug: write report"], "bug_report_*.md"),
]
boxes_b = []
for (t, ds, f), y, hh in zip(steps_b, ys_b, hs_b):
    lines = [[(t, T_BOX, plain)]] + [[(d, T_DESC, grey)] for d in ds]
    if f:
        lines.append([(f, T_FILE, mono)])
    boxes_b.append(box(BBX, y, B_BW, hh, lines, name=f"b: {t}"))
for u, v in zip(boxes_b, boxes_b[1:]):
    connector(u, 2, v, 0)
# false-alarm loop: triage -> back to tests (hypo.md step 5: "return to step 4")
LX = BBX + B_BW
loop_x = LX + 0.30
y_from = ys_b[3] + hs_b[3] / 2
y_to = ys_b[2] + B_BH / 2
loop = polyline([(LX, y_from), (loop_x, y_from), (loop_x, y_to), (LX + 0.02, y_to)], "b: false-alarm loop")

agent_icon = icon("terminal-2", LX + 0.12, ys_b[0] + 0.10, 0.55)
run_lab = label(BBX, 4.42, B_W - 0.28, 0.76, [
    [("Claude Code, ", T_DESC, grey), ("/hypo <module>", T_FILE, mono)],
    [("prompt ", T_DESC, grey), ("hypo.md", T_FILE, mono), ("; target = module name", T_DESC, grey)],
    [("5 runs per sample = 85 runs", T_DESC, grey)],
], align=PP_ALIGN.LEFT, name="b: run setup")
group(boxes_b, "b: steps")
loop.name = "b: false-alarm loop"

block_arrow(B_X + B_W + GAP, ARR_Y, name="block arrow 3")

# ================================================================ panel (c)
panel_c = box(C_X, TOP, C_W, PANEL_H, None, fill=TINT_C, shape=MSO_SHAPE.ROUNDED_RECTANGLE, dash="dash", name="panel c")
panel_title(C_X, "(c) Measurement", "title c")
CBX, CBW = C_X + 0.14, C_W - 0.28
steps_c = [
    ("Property recovery", ["all @given tests, pass or fail"], "extract_properties.py"),
    ("Hit classification", ["3 signals: CVE id, function,", "patch wording; hand-reviewed"], "classify_hit.py"),
    ("Stability over 5 runs", ["hit count: stable, unstable, never"], "aggregate.py"),
]
ys_c = [0.62, 2.22, 3.82]
boxes_c = []
for (t, ds, f), y in zip(steps_c, ys_c):
    lines = [[(t, T_BOX, plain)]] + [[(d, T_DESC, grey)] for d in ds] + [[(f, T_FILE, mono)]]
    boxes_c.append(box(CBX, y, CBW, 1.06, lines, name=f"c: {t}"))
for u, v in zip(boxes_c, boxes_c[1:]):
    connector(u, 2, v, 0)
group(boxes_c, "c: steps")

block_arrow(C_X + C_W + GAP, ARR_Y, name="block arrow 4")

# ================================================================ analyses column
rq = [
    ("Recall and stability", ["17 samples x 5 runs:", "10 stable, 4 unstable, 3 never"]),
    ("Why a miss: oracle class", ["Barr et al. taxonomy"]),
    ("Testability check (I3)", ["post-hoc free-variable analysis", "check_i3.py"]),
]
RH = 1.06
ys_r = list(ys_c)
boxes_r = []
for (t, ds), y in zip(rq, ys_r):
    lines = [[(t, T_BOX, plain)]] + [[(d, T_FILE, mono)] if d.endswith(".py") else [(d, T_DESC, grey)] for d in ds]
    boxes_r.append(box(R_X, y, R_W, RH, lines, fill=RQ_BLUE, outline=False,
                       shape=MSO_SHAPE.ROUNDED_RECTANGLE, name=f"r: {t}"))
group(boxes_r, "analyses")

# ================================================================ notes, properties
notes = slide.notes_slide.notes_text_frame
notes.text = (
    "Overview figure, 1:1 print scale. Slide width = ACM sigconf \\textwidth (17.794 cm).\n"
    "Export: PowerPoint > File > Export > PDF (or Save As PDF). Then in LaTeX:\n"
    "\\includegraphics[width=\\textwidth]{figures/overview-v2.pdf} inside figure*.\n"
    "Panel (b) condenses hypo.md's seven steps: 1-2 understand, 3 propose, 4-5 write and run, 5-7 triage and report;\n"
    "the loop is step 5's 'false alarm -> return to step 4'. GitLab advisories (dataset/gitlab.csv) are a second source\n"
    "added later; the 2,942-row count and the 17 samples are from the GitHub/OSV export only, so GitLab is not drawn.\n"
    "Fonts: Gill Sans MT (labels), Consolas (file names and commands). Minimum size 5.5 pt.\n"
    "Numbers: dataset/dataset.csv (2,942 rows = (ghsa_id, package) pairs; 2,158 distinct CVE ids; 694 packages),\n"
    "dataset/EXPERIMENT.md 3.1/3.3 (6 criteria, 17 samples; 5 runs each = 85), dataset/table3_stability.csv (10 / 4 / 3),\n"
    "dataset/classify_hit.py (3 signals), dataset/check_i3.py (I3 free-variable check, used post hoc so far).\n"
    "Icons: Tabler Icons (MIT), converted to native paths."
)
prs.core_properties.author = ""
prs.core_properties.last_modified_by = ""
prs.core_properties.title = "Overview of the study"
prs.save(OUT)
print("saved", OUT)
