"""Build the 3-slide HistoryKG v13 defense deck (de-identified or out-of-repo real-name)."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import fitz
from PIL import Image as PILImage
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_ROOT = ROOT.parent
FINAL_DIR = Path(__file__).resolve().parent
FIGURE_DIR = FINAL_DIR / "figures"
PREVIEW_DIR = FINAL_DIR / "previews"
DEFAULT_ROSTER = WORKSPACE_ROOT / "local/member-privacy-roster.json"
DEFAULT_DEID_OUT = FINAL_DIR / "ItsDangerous-期末汇报.pptx"
DEFAULT_REAL_OUT = WORKSPACE_ROOT / "submission/current/ItsDangerous-期末汇报_实名提交版.pptx"

PX = 1.0 / 96.0
FONT = "Hiragino Sans GB"

COLORS = {
    "paper": "#F6F8F6",
    "white": "#FFFFFF",
    "ink": "#0F172A",
    "muted": "#475569",
    "subtle": "#64748B",
    "line": "#CBD5E1",
    "dark": "#0C3930",
    "dark_box": "#114B40",
    "dark_pill": "#092E27",
    "mint": "#A7E3D5",
    "mint_soft": "#D1FAE5",
    "green": "#0F766E",
    "green_pale": "#E6F4F1",
    "blue": "#175CD3",
    "blue_pale": "#EFF6FF",
    "purple": "#6941C6",
    "purple_pale": "#F5F3FF",
    "amber": "#B45309",
    "amber_pale": "#FEF3C7",
    "slate_pale": "#F1F5F9",
}

FIXED_ROLES = [
    ("P1", "P1 数据与集成", "URL 作业与范围计划（来源冻结 / 公共契约 / 联调）", False),
    ("P2", "P2 图谱与查询", "Neo4j 导入与检索（关系路径 / QueryResult / 出处）", False),
    ("P3", "P3 代码与演化", "Git / AST 静态分析（提交、文件、函数与版本关系）", False),
    (
        "P4",
        "P4 方案、采集与模型",
        "前期调研 / 架构 / 独立原型（采集器 / 抽取 / 回答器）· 现场主讲与演示",
        True,
    ),
    ("P5", "P5 原型与展示", "Streamlit 页面（状态、证据展示与课程汇报）", False),
    ("P6", "P6 参考与实验", "独立参考与评审（测试隔离 / A-B 评测 / 统计）", False),
]


def px(value: float):
    return Inches(value * PX)


def point_size(px_value: float):
    return Pt(round(px_value * 0.75 * 2) / 2)


def color(hex_value: str) -> RGBColor:
    text = hex_value.lstrip("#")
    return RGBColor(int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def _set_font(run, size_px: float, bold: bool, hex_color: str) -> None:
    run.font.name = FONT
    rpr = run._r.get_or_add_rPr()
    for tag in ("a:ea", "a:latin"):
        for existing in rpr.findall(qn(tag)):
            rpr.remove(existing)
        elem = OxmlElement(tag)
        elem.set("typeface", FONT)
        rpr.append(elem)
    run.font.size = point_size(size_px)
    run.font.bold = bold
    run.font.color.rgb = color(hex_color)


def add_text(
    slide,
    text: str,
    left: float,
    top: float,
    width: float,
    height: float,
    *,
    size_px: float = 16,
    bold: bool = False,
    hex_color: str = COLORS["ink"],
    align: str = "left",
    valign: str = "top",
    line_spacing: float = 1.15,
):
    shape = slide.shapes.add_textbox(px(left), px(top), px(width), px(height))
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = px(2)
    frame.margin_right = px(2)
    frame.margin_top = px(1)
    frame.margin_bottom = px(1)
    frame.vertical_anchor = {
        "top": MSO_ANCHOR.TOP,
        "middle": MSO_ANCHOR.MIDDLE,
        "bottom": MSO_ANCHOR.BOTTOM,
    }[valign]
    alignment = {
        "left": PP_ALIGN.LEFT,
        "center": PP_ALIGN.CENTER,
        "right": PP_ALIGN.RIGHT,
    }[align]
    for index, line in enumerate(text.split("\n")):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = alignment
        paragraph.line_spacing = line_spacing
        paragraph.space_before = Pt(0)
        paragraph.space_after = Pt(0)
        run = paragraph.add_run()
        run.text = line
        _set_font(run, size_px, bold, hex_color)
    return shape


def add_rich_runs(
    slide,
    paragraphs: list[list[tuple[str, float, bool, str]]],
    left: float,
    top: float,
    width: float,
    height: float,
    *,
    align: str = "left",
    valign: str = "top",
    line_spacing: float = 1.18,
    space_after_pt: float = 4,
):
    shape = slide.shapes.add_textbox(px(left), px(top), px(width), px(height))
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = px(2)
    frame.margin_right = px(2)
    frame.margin_top = px(1)
    frame.margin_bottom = px(1)
    frame.vertical_anchor = {
        "top": MSO_ANCHOR.TOP,
        "middle": MSO_ANCHOR.MIDDLE,
        "bottom": MSO_ANCHOR.BOTTOM,
    }[valign]
    alignment = {
        "left": PP_ALIGN.LEFT,
        "center": PP_ALIGN.CENTER,
        "right": PP_ALIGN.RIGHT,
    }[align]
    for p_idx, runs in enumerate(paragraphs):
        paragraph = frame.paragraphs[0] if p_idx == 0 else frame.add_paragraph()
        paragraph.alignment = alignment
        paragraph.line_spacing = line_spacing
        paragraph.space_before = Pt(0)
        paragraph.space_after = Pt(space_after_pt if p_idx < len(paragraphs) - 1 else 0)
        for text, size_px, bold, hex_color in runs:
            run = paragraph.add_run()
            run.text = text
            _set_font(run, size_px, bold, hex_color)
    return shape


def add_rect(
    slide,
    left: float,
    top: float,
    width: float,
    height: float,
    *,
    fill: str = COLORS["white"],
    border: str | None = COLORS["line"],
    border_pt: float = 1.0,
    radius: float = 0.05,
    shape_type=MSO_SHAPE.ROUNDED_RECTANGLE,
):
    shape = slide.shapes.add_shape(shape_type, px(left), px(top), px(width), px(height))
    if shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
        shape.adjustments[0] = radius
    shape.fill.solid()
    shape.fill.fore_color.rgb = color(fill)
    if border:
        shape.line.color.rgb = color(border)
        shape.line.width = Pt(border_pt)
    else:
        shape.line.fill.background()
    style = shape._element.find(qn("p:style"))
    if style is not None:
        shape._element.remove(style)
    return shape


def set_slide_background(slide, hex_color: str) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color(hex_color)


def add_picture_fit(
    slide,
    image_path: Path,
    left: float,
    top: float,
    width: float,
    height: float,
    *,
    border: bool = False,
):
    with PILImage.open(image_path) as source:
        image_width, image_height = source.size
    box_ratio = width / height
    image_ratio = image_width / image_height
    if image_ratio > box_ratio:
        draw_width = width
        draw_height = width / image_ratio
    else:
        draw_height = height
        draw_width = height * image_ratio
    draw_left = left + (width - draw_width) / 2
    draw_top = top + (height - draw_height) / 2
    picture = slide.shapes.add_picture(
        str(image_path),
        px(draw_left),
        px(draw_top),
        px(draw_width),
        px(draw_height),
    )
    if border:
        picture.line.color.rgb = color(COLORS["line"])
        picture.line.width = Pt(1)
    return picture


def _set_cell_border(cell, hex_value: str = "CBD5E1", width_emu: str = "6350") -> None:
    properties = cell._tc.get_or_add_tcPr()
    for edge_name in ("lnL", "lnR", "lnT", "lnB"):
        for existing in properties.findall(qn(f"a:{edge_name}")):
            properties.remove(existing)
        line_element = OxmlElement(f"a:{edge_name}")
        line_element.set("w", width_emu)
        line_element.set("cap", "flat")
        line_element.set("cmpd", "sng")
        line_element.set("algn", "ctr")
        solid_fill = OxmlElement("a:solidFill")
        srgb = OxmlElement("a:srgbClr")
        srgb.set("val", hex_value.lstrip("#"))
        solid_fill.append(srgb)
        line_element.append(solid_fill)
        properties.append(line_element)


def load_real_roster(roster_path: Path) -> list[dict[str, str]]:
    if not roster_path.is_file():
        raise FileNotFoundError(f"未找到私有名单文件：{roster_path}")
    data = json.loads(roster_path.read_text(encoding="utf-8"))
    if data.get("confirmed_for_course_submission") is not True:
        raise ValueError("私有名单尚未确认用于课程提交（confirmed_for_course_submission != true）")
    members = data.get("members")
    if not isinstance(members, list) or len(members) != 6:
        raise ValueError("私有名单须包含 6 位成员")
    validated: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for item in members:
        if not isinstance(item, dict):
            raise ValueError("成员条目格式无效")
        name = str(item.get("name", "")).strip()
        student_id = str(item.get("student_id", "")).strip()
        if not name or not re.fullmatch(r"\d{11}", student_id) or student_id in seen_ids:
            raise ValueError("成员姓名或 11 位学号校验失败")
        seen_ids.add(student_id)
        validated.append({"name": name, "student_id": student_id})
    return validated


def _build_slide1(
    presentation: Presentation,
    members: list[dict[str, str]] | None,
    peer_review_note: str = "待组内确认",
) -> None:
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    set_slide_background(slide, COLORS["paper"])

    # Dark green top hero banner
    add_rect(
        slide,
        0,
        0,
        1280,
        228,
        fill=COLORS["dark"],
        border=None,
        shape_type=MSO_SHAPE.RECTANGLE,
    )
    if members is not None:
        edition_badge = (
            "课程实名提交版 · 组内互评待确认"
            if peer_review_note == "待组内确认"
            else f"课程实名提交版 · 组内互评 {peer_review_note}"
        )
    else:
        edition_badge = "公开脱敏答辩版"
    add_text(
        slide,
        "复旦大学《知识图谱概念与技术》2026 秋 · 第九组期末答辩（v13）",
        48,
        18,
        880,
        24,
        size_px=15,
        bold=True,
        hex_color=COLORS["mint"],
    )
    add_rect(
        slide,
        966,
        16,
        266,
        26,
        fill=COLORS["dark_box"],
        border="#2E7466",
        radius=0.35,
    )
    add_text(
        slide,
        edition_badge,
        970,
        17,
        258,
        24,
        size_px=13,
        bold=True,
        hex_color=COLORS["mint_soft"],
        align="center",
        valign="middle",
    )
    add_text(
        slide,
        "HistoryKG：面向软件演化历史的可追溯知识图谱问答",
        48,
        48,
        1184,
        46,
        size_px=34,
        bold=True,
        hex_color=COLORS["white"],
    )

    # One-sentence core thesis banner
    add_rect(
        slide,
        48,
        104,
        1184,
        54,
        fill=COLORS["dark_box"],
        border="#3E8174",
        border_pt=1.2,
        radius=0.14,
    )
    add_rich_runs(
        slide,
        [
            [
                ("核心论点：", 17, True, COLORS["mint"]),
                (
                    "把 GitHub 讨论、提交补丁、AST 结构与官方发布连成 Neo4j 图谱，"
                    "用五级证据链与离线兜底解决大模型编造与跨源漏项",
                    17,
                    False,
                    COLORS["white"],
                ),
            ]
        ],
        64,
        110,
        1152,
        42,
        valign="middle",
    )

    # Baseline pill strip
    add_rect(
        slide,
        48,
        170,
        1184,
        40,
        fill=COLORS["dark_pill"],
        border="#255C51",
        radius=0.22,
    )
    add_text(
        slide,
        "ItsDangerous（4,067 实体 / 11,674 关系）· Blinker 零代码迁移"
        "（3,396 实体 / 5,958 关系 / 5 官方 Closes）· 9 类实体 · 14 类有向关系",
        60,
        176,
        1160,
        28,
        size_px=15,
        bold=True,
        hex_color=COLORS["mint_soft"],
        align="center",
        valign="middle",
    )

    # Lower 6-member division section
    table_title = (
        f"团队分工与核心交付（6 人协同 · {members[3]['name']} 负责现场主讲与实机演示）"
        if members is not None
        else "团队分工与核心交付（6 人协同 · P4 负责现场主讲与实机演示）"
    )
    add_text(
        slide,
        table_title,
        48,
        240,
        820,
        28,
        size_px=18,
        bold=True,
        hex_color=COLORS["dark"],
    )
    if members is not None:
        right_note = (
            f"组内互评：{peer_review_note}"
            if peer_review_note == "待组内确认"
            else f"组内互评：六位成员均 {peer_review_note}"
        )
    else:
        right_note = "仓库公开版以 P1–P6 代号脱敏展示"
    add_text(
        slide,
        right_note,
        880,
        242,
        352,
        24,
        size_px=14,
        hex_color=COLORS["muted"],
        align="right",
    )

    rows: list[tuple[list[str], bool]] = [
        (["角色与模块", "成员", "核心职责与交付"], False),
    ]
    for idx, (code, role_title, duty, is_p4) in enumerate(FIXED_ROLES):
        if members is not None:
            member_base = f"{members[idx]['name']} ({members[idx]['student_id']})"
            member_cell = f"{member_base} · 汇报人" if is_p4 else member_base
        else:
            member_cell = f"{code}（现场主讲）" if is_p4 else code
        rows.append(([role_title, member_cell, duty], is_p4))

    col_widths = [270.0, 310.0, 604.0]
    header_h = 42.0
    body_h = 58.0
    table_shape = slide.shapes.add_table(
        len(rows),
        3,
        px(48),
        px(274),
        px(sum(col_widths)),
        px(header_h + body_h * 6),
    )
    table = table_shape.table
    table.horz_banding = False
    table.vert_banding = False
    for c_idx, width_val in enumerate(col_widths):
        table.columns[c_idx].width = px(width_val)
    table.rows[0].height = px(header_h)
    for r_idx in range(1, len(rows)):
        table.rows[r_idx].height = px(body_h)

    for r_idx, (cells, is_p4) in enumerate(rows):
        is_header = r_idx == 0
        for c_idx, cell_text in enumerate(cells):
            cell = table.cell(r_idx, c_idx)
            cell.margin_left = px(14)
            cell.margin_right = px(12)
            cell.margin_top = px(5)
            cell.margin_bottom = px(5)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if is_header:
                cell.fill.fore_color.rgb = color(COLORS["dark"])
            elif is_p4:
                cell.fill.fore_color.rgb = color(COLORS["green_pale"])
            elif r_idx % 2 == 0:
                cell.fill.fore_color.rgb = color("#F8FAF9")
            else:
                cell.fill.fore_color.rgb = color(COLORS["white"])
            _set_cell_border(cell, "B8D8D0" if is_p4 else "CBD5E1")
            frame = cell.text_frame
            frame.clear()
            frame.word_wrap = True
            paragraph = frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.CENTER if c_idx == 1 else PP_ALIGN.LEFT
            paragraph.line_spacing = 1.12
            run = paragraph.add_run()
            run.text = cell_text
            if is_header:
                _set_font(run, 16, True, COLORS["white"])
            elif is_p4:
                _set_font(run, 16, True, COLORS["dark"])
            else:
                _set_font(
                    run,
                    15.5,
                    c_idx in (0, 1),
                    COLORS["ink"] if c_idx != 2 else COLORS["muted"],
                )

    add_text(
        slide,
        "HistoryKG v13 · 选题三（GitHub 项目考古学家）· 全部实验与图谱基于真实冻结快照",
        48,
        684,
        900,
        22,
        size_px=13,
        hex_color=COLORS["subtle"],
    )
    add_text(
        slide,
        "01 / 03",
        1080,
        684,
        152,
        22,
        size_px=13,
        bold=True,
        hex_color=COLORS["green"],
        align="right",
    )
    slide.notes_slide.notes_text_frame.text = (
        "开场 20 秒：第九组，我负责方案、采集与模型，也是今天现场主讲（P4）。"
        "一句话：把 GitHub 讨论、补丁、AST 结构和官方发布连成 Neo4j 图谱，"
        "用五级证据和离线兜底解决编造与漏项。"
    )


def _build_slide2(presentation: Presentation) -> None:
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    set_slide_background(slide, COLORS["paper"])

    fig_arch = FIGURE_DIR / "fig1_architecture.png"
    fig_five_way = FIGURE_DIR / "fig_five_way_group_g.png"
    for p in (fig_arch, fig_five_way):
        if not p.is_file():
            raise FileNotFoundError(f"缺少 PPT 核心插图：{p}")

    # Header
    add_text(
        slide,
        "系统架构与实证亮点",
        44,
        16,
        420,
        22,
        size_px=14,
        bold=True,
        hex_color=COLORS["green"],
    )
    add_text(
        slide,
        "四层可追溯图谱架构与 Group G 五路对比实证",
        44,
        40,
        1190,
        40,
        size_px=30,
        bold=True,
        hex_color=COLORS["ink"],
    )
    add_rect(
        slide,
        44,
        84,
        1192,
        1.5,
        fill=COLORS["line"],
        border=None,
        shape_type=MSO_SHAPE.RECTANGLE,
    )

    # Left column (~52.5%): fig1_architecture + summary strip
    add_rect(
        slide,
        44,
        96,
        626,
        572,
        fill=COLORS["white"],
        border=COLORS["line"],
        radius=0.03,
    )
    add_picture_fit(slide, fig_arch, 54, 106, 606, 422, border=False)
    add_text(
        slide,
        "图 1：HistoryKG v13 四层架构——5 工具图谱聚合内核与交互式 2D 工作台",
        56,
        526,
        602,
        24,
        size_px=13.5,
        bold=True,
        hex_color=COLORS["muted"],
        align="center",
    )
    add_rect(
        slide,
        58,
        556,
        598,
        98,
        fill=COLORS["green_pale"],
        border="#B8D8D0",
        radius=0.08,
    )
    add_rich_runs(
        slide,
        [
            [
                ("5 个只读工具：", 14.5, True, COLORS["dark"]),
                (
                    "search_graph · inspect_graph_entity · read_source · "
                    "check_git_evidence · list_project_inventory",
                    14,
                    False,
                    COLORS["ink"],
                ),
            ],
            [
                ("3 档现场模式：", 14.5, True, COLORS["dark"]),
                (
                    "智能图谱查证（默认多步） / 快速单轮 / 只查证据（0 调用离线）"
                    " + 0 费用 2D 图谱浏览",
                    14,
                    False,
                    COLORS["ink"],
                ),
            ],
        ],
        70,
        564,
        574,
        82,
        valign="middle",
        line_spacing=1.22,
        space_after_pt=5,
    )

    # Right column (~45.5%): five-way figure + 2x2 metric cards
    add_rect(
        slide,
        686,
        96,
        550,
        276,
        fill=COLORS["white"],
        border=COLORS["line"],
        radius=0.03,
    )
    add_picture_fit(slide, fig_five_way, 694, 102, 534, 240, border=False)
    add_text(
        slide,
        "图 2：Group G 同模型五路对比（0.0 → 3.5 → 5.0 → 20.5 → 24.0 / 24）",
        696,
        344,
        530,
        22,
        size_px=13,
        bold=True,
        hex_color=COLORS["muted"],
        align="center",
    )

    cards = [
        (
            "Group G 五路跃升（8 题）",
            "24.0 / 24 (100%)",
            "相对多步文本 +14.6pp（胜 3/平 5/负 0），反向省 22.3% Token，引文 116/116",
            COLORS["green"],
            COLORS["green_pale"],
        ),
        (
            "21 题单线程诚实边界",
            "55/57 vs 52/57",
            "胜 2 / 平 19 / 负 0（D/A12 内容净胜、F/F2 文本超时）；小样本不夸大显著性",
            COLORS["blue"],
            COLORS["blue_pale"],
        ),
        (
            "Blinker 零改代码迁移",
            "0 行代码改写",
            "3,396 实体 / 5,958 关系；真实捕获 5 条 GraphQL Closes，检出未合并 PR#57",
            COLORS["purple"],
            COLORS["purple_pale"],
        ),
        (
            "安全边界与离线兜底",
            "0.042s / ~1.3s",
            "外仓拦截 0.042s（0 调用）；离线「只查证据」0.85–1.4s 零模型调用兜底",
            COLORS["amber"],
            COLORS["amber_pale"],
        ),
    ]
    card_w = 268.0
    card_h = 138.0
    gap_x = 14.0
    gap_y = 12.0
    start_x = 686.0
    start_y = 382.0
    for idx, (label_txt, big_num, desc_txt, accent, badge_bg) in enumerate(cards):
        col = idx % 2
        row = idx // 2
        x = start_x + col * (card_w + gap_x)
        y = start_y + row * (card_h + gap_y)
        add_rect(slide, x, y, card_w, card_h, fill=COLORS["white"], border=COLORS["line"])
        add_rect(
            slide,
            x,
            y,
            card_w,
            5,
            fill=accent,
            border=None,
            shape_type=MSO_SHAPE.RECTANGLE,
        )
        add_rect(
            slide,
            x + 12,
            y + 13,
            card_w - 24,
            24,
            fill=badge_bg,
            border=None,
            radius=0.25,
        )
        add_text(
            slide,
            label_txt,
            x + 18,
            y + 14,
            card_w - 36,
            22,
            size_px=13.5,
            bold=True,
            hex_color=accent,
            valign="middle",
        )
        add_text(
            slide,
            big_num,
            x + 14,
            y + 42,
            card_w - 28,
            34,
            size_px=24,
            bold=True,
            hex_color=COLORS["ink"],
        )
        add_text(
            slide,
            desc_txt,
            x + 14,
            y + 78,
            card_w - 28,
            54,
            size_px=13.5,
            hex_color=COLORS["muted"],
            line_spacing=1.18,
        )

    add_text(
        slide,
        "口径说明：Group G（8 题）、Stage 3（21 题）与 Blinker 迁移分批独立核算，严禁跨批次混算",
        44,
        684,
        960,
        22,
        size_px=13,
        hex_color=COLORS["subtle"],
    )
    add_text(
        slide,
        "02 / 03",
        1080,
        684,
        156,
        22,
        size_px=13,
        bold=True,
        hex_color=COLORS["green"],
        align="right",
    )
    slide.notes_slide.notes_text_frame.text = (
        "第 2 页讲 25 秒：左边是四层架构和 5 个只读工具；右边 Group G 同模型五路对比，"
        "纯大模型严格 0 分，"
        "多步文本 20.5/24，图谱 Agent 24.0/24 且省 22.3% Token。"
        "同时诚实汇报 Stage 3 21 题 55/57 对 52/57（胜 2 平 19 负 0），小样本不夸大显著性。"
    )


def _build_slide3(presentation: Presentation) -> None:
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    set_slide_background(slide, COLORS["paper"])

    # Header with Q&A backup badge
    add_rect(
        slide,
        44,
        16,
        468,
        26,
        fill=COLORS["amber_pale"],
        border="#F59E0B",
        radius=0.32,
    )
    add_text(
        slide,
        "Q&A 备用深度核验页（主讲 45 秒跳过，专答老师追问）",
        52,
        17,
        452,
        24,
        size_px=13.5,
        bold=True,
        hex_color=COLORS["amber"],
        align="center",
        valign="middle",
    )
    add_text(
        slide,
        "五级证据分层、抽取下游容错与图谱扩展增量压测",
        44,
        48,
        1192,
        40,
        size_px=30,
        bold=True,
        hex_color=COLORS["ink"],
    )
    add_rect(
        slide,
        44,
        92,
        1192,
        1.5,
        fill=COLORS["line"],
        border=None,
        shape_type=MSO_SHAPE.RECTANGLE,
    )

    col_w = 382.0
    col_h = 568.0
    gap = 23.0
    top_y = 104.0
    xs = [44.0, 44.0 + col_w + gap, 44.0 + (col_w + gap) * 2]

    # Column 1: 5-tier evidence levels & semantic rules
    x1 = xs[0]
    add_rect(slide, x1, top_y, col_w, col_h, fill=COLORS["white"], border=COLORS["line"])
    add_rect(
        slide, x1, top_y, col_w, 6, fill=COLORS["blue"], border=None, shape_type=MSO_SHAPE.RECTANGLE
    )
    add_text(
        slide,
        "1. 五级证据等级与语义铁律",
        x1 + 16,
        top_y + 16,
        col_w - 32,
        28,
        size_px=19,
        bold=True,
        hex_color=COLORS["blue"],
    )
    tiers = [
        ("[官方API]", "Closes · MergedAs · HasRelease · Authored · Merged", "#175CD3", "#EFF6FF"),
        ("[Git实证]", "Touches · ReachableIn · ChangesTo", "#087A6B", "#E6F4F1"),
        ("[AST静态]", "Defines · Imports（仅 ast 解析，零执行）", "#6941C6", "#F5F3FF"),
        ("[文本声称]", "ClaimsToClose · MentionsPR", "#B45309", "#FEF3C7"),
        ("[LLM抽取]", "ABOUT · EVIDENCED_BY", "#475569", "#F1F5F9"),
    ]
    ty = top_y + 54
    for tag, rels, fg, bg in tiers:
        add_rect(slide, x1 + 16, ty, col_w - 32, 48, fill=bg, border=None, radius=0.14)
        add_rich_runs(
            slide,
            [[(f"{tag} ", 14, True, fg), (rels, 13.5, False, COLORS["ink"])]],
            x1 + 24,
            ty + 4,
            col_w - 48,
            40,
            valign="middle",
            line_spacing=1.15,
        )
        ty += 55

    add_rect(
        slide,
        x1 + 16,
        top_y + 336,
        col_w - 32,
        134,
        fill=COLORS["blue_pale"],
        border="#BFDBFE",
        radius=0.08,
    )
    add_rich_runs(
        slide,
        [
            [("核心语义铁律（严禁混用）：", 14.5, True, COLORS["blue"])],
            [
                (
                    "ClaimsToClose（PR 文本声称）≠ Closes（GraphQL 官方关闭）"
                    "≠ MergedAs（实际合并）≠ ReachableIn（正式版包含）",
                    14,
                    False,
                    COLORS["ink"],
                )
            ],
            [("Defines（AST 静态定义）≠ 本次 PR 逐行改动", 14, True, COLORS["ink"])],
        ],
        x1 + 26,
        top_y + 344,
        col_w - 52,
        118,
        line_spacing=1.22,
        space_after_pt=5,
    )
    add_rich_runs(
        slide,
        [
            [
                ("契约锁定：", 14, True, COLORS["dark"]),
                (
                    "contracts.py 1.4.2 严格限定 9 类实体 + 14 类有向关系。",
                    13.5,
                    False,
                    COLORS["muted"],
                ),
            ],
            [
                ("逐字偏移校验：", 14, True, COLORS["dark"]),
                (
                    "Stage 3 593/593（100%）、Action 2 296/296（100%），0 悬空 ID。",
                    13.5,
                    False,
                    COLORS["muted"],
                ),
            ],
        ],
        x1 + 18,
        top_y + 480,
        col_w - 36,
        78,
        line_spacing=1.18,
        space_after_pt=4,
    )

    # Column 2: Extraction V1->V2 + 8/8 FN downstream sensitivity
    x2 = xs[1]
    add_rect(slide, x2, top_y, col_w, col_h, fill=COLORS["white"], border=COLORS["line"])
    add_rect(
        slide,
        x2,
        top_y,
        col_w,
        6,
        fill=COLORS["green"],
        border=None,
        shape_type=MSO_SHAPE.RECTANGLE,
    )
    add_text(
        slide,
        "2. 抽取 V1→V2 与 8/8 下游容错",
        x2 + 16,
        top_y + 14,
        col_w - 32,
        28,
        size_px=18,
        bold=True,
        hex_color=COLORS["green"],
    )

    add_rect(slide, x2 + 16, top_y + 48, col_w - 32, 148, fill=COLORS["slate_pale"], border=None)
    add_rich_runs(
        slide,
        [
            [("orig30（30 单元 / 18 参考 / 17 理由）", 14, True, COLORS["ink"])],
            [
                ("精确率：", 13, True, COLORS["muted"]),
                ("40.0% → 66.7%", 13.5, True, COLORS["green"]),
                ("（F1 0.4651 → 0.6061）", 12.5, False, COLORS["muted"]),
            ],
            [
                ("机器人误报：", 13, True, COLORS["muted"]),
                ("bot_bump 8→0", 13, True, COLORS["ink"]),
                (" · 理由 29.4%→52.9%", 12.5, False, COLORS["muted"]),
            ],
            [
                ("共 26 单元：", 12.5, True, COLORS["muted"]),
                ("P 28.6%→66.7% / R 54.5%→90.9%", 12.5, True, COLORS["ink"]),
            ],
        ],
        x2 + 24,
        top_y + 56,
        col_w - 48,
        134,
        line_spacing=1.15,
        space_after_pt=4,
    )

    add_rect(slide, x2 + 16, top_y + 206, col_w - 32, 124, fill=COLORS["slate_pale"], border=None)
    add_rich_runs(
        slide,
        [
            [("heldout20（20 单元 / 14 已解析+1 未决）", 14, True, COLORS["ink"])],
            [
                ("条件精确率*：", 13, True, COLORS["muted"]),
                ("52.9% → 75.0%", 13.5, True, COLORS["green"]),
                ("（bot_bump 6→0，覆盖 20/20）", 12.5, False, COLORS["muted"]),
            ],
            [
                ("诚实口径：", 12.5, True, COLORS["amber"]),
                (
                    "R*=64.3% 仅计 14 已解析参考；存在 1 未决参考，总体 recall=null",
                    12.5,
                    False,
                    COLORS["muted"],
                ),
            ],
        ],
        x2 + 24,
        top_y + 214,
        col_w - 48,
        108,
        line_spacing=1.15,
        space_after_pt=4,
    )

    add_rect(
        slide,
        x2 + 16,
        top_y + 340,
        col_w - 32,
        214,
        fill=COLORS["green_pale"],
        border="#99D5C9",
        border_pt=1.2,
        radius=0.08,
    )
    add_text(
        slide,
        "关键实证：8.0 / 8.0 (100%) 下游 FN 容错",
        x2 + 26,
        top_y + 350,
        col_w - 52,
        26,
        size_px=15,
        bold=True,
        hex_color=COLORS["dark"],
    )
    add_rich_runs(
        slide,
        [
            [
                ("测试对象：", 13.5, True, COLORS["dark"]),
                (
                    "heldout20 全部 4 个非机器人漏抽/偏差议题（Issue #83 / #28 / #62 / #193）。",
                    13.5,
                    False,
                    COLORS["ink"],
                ),
            ],
            [
                ("实测结果：", 13.5, True, COLORS["dark"]),
                (
                    "即使 Decision 节点漏抽或偏移，下游 kg_agent 仍全部满分（8.0 / 8.0），"
                    "中位 8.79s、全员 3 步、25/25 逐字引文。",
                    13.5,
                    False,
                    COLORS["ink"],
                ),
            ],
            [
                ("结论：", 14, True, COLORS["green"]),
                ("Decision 是高精确率导航捷径，而非单点故障！", 14, True, COLORS["dark"]),
            ],
        ],
        x2 + 26,
        top_y + 380,
        col_w - 52,
        166,
        line_spacing=1.18,
        space_after_pt=5,
    )

    # Column 3: Neo4j 10x scaling & T1->T3 incremental
    x3 = xs[2]
    add_rect(slide, x3, top_y, col_w, col_h, fill=COLORS["white"], border=COLORS["line"])
    add_rect(
        slide,
        x3,
        top_y,
        col_w,
        6,
        fill=COLORS["purple"],
        border=None,
        shape_type=MSO_SHAPE.RECTANGLE,
    )
    add_text(
        slide,
        "3. Neo4j 10× 扩展与 T1→T3 增量",
        x3 + 16,
        top_y + 14,
        col_w - 32,
        28,
        size_px=18,
        bold=True,
        hex_color=COLORS["purple"],
    )

    add_rect(slide, x3 + 16, top_y + 48, col_w - 32, 190, fill=COLORS["purple_pale"], border=None)
    add_rich_runs(
        slide,
        [
            [("10× 冻结图谱克隆压测", 14.5, True, COLORS["purple"])],
            [
                ("规模：", 13, True, COLORS["ink"]),
                ("40,670 实体 / 116,740 关系 / 74,170 来源", 13, False, COLORS["ink"]),
            ],
            [
                ("按需 P50：", 13, True, COLORS["ink"]),
                ("3.02s", 14.5, True, COLORS["purple"]),
                (" vs 全量 snapshot 23.52s（", 13, False, COLORS["muted"]),
                ("7.80×", 14.5, True, COLORS["purple"]),
                ("）", 13, False, COLORS["muted"]),
            ],
            [
                ("P95 延迟：", 13, True, COLORS["ink"]),
                ("6.32s vs 31.42s（提速 4.97×）", 13, False, COLORS["muted"]),
            ],
            [
                ("内存修复：", 12.5, True, COLORS["muted"]),
                (
                    "分批事务解决 5× 阶段 716.8 MiB 内存溢出。",
                    12.5,
                    False,
                    COLORS["muted"],
                ),
            ],
        ],
        x3 + 24,
        top_y + 56,
        col_w - 48,
        174,
        line_spacing=1.15,
        space_after_pt=4,
    )

    add_rect(slide, x3 + 16, top_y + 248, col_w - 32, 170, fill=COLORS["slate_pale"], border=None)
    add_rich_runs(
        slide,
        [
            [("T1 → T2 → T3 时序增量演化", 14.5, True, COLORS["ink"])],
            [
                ("时间切片：", 12.5, True, COLORS["muted"]),
                (
                    "T1(≤18-10) 1,741/3,375 → T2(≤21-05) 2,861/7,053 → "
                    "T3(26-11) 4,067/11,674",
                    12.5,
                    False,
                    COLORS["ink"],
                ),
            ],
            [
                ("写入速度：", 13, True, COLORS["muted"]),
                ("apply_delta 2.60s", 14, True, COLORS["green"]),
                (" vs 全量 3.09s（", 13, False, COLORS["muted"]),
                ("1.19×", 14, True, COLORS["green"]),
                ("）", 13, False, COLORS["muted"]),
            ],
            [
                ("一致性校验：", 13, True, COLORS["muted"]),
                ("fingerprint_equal = true，0 未来泄漏。", 13, False, COLORS["ink"]),
            ],
        ],
        x3 + 24,
        top_y + 256,
        col_w - 48,
        154,
        line_spacing=1.15,
        space_after_pt=4,
    )

    add_rect(
        slide,
        x3 + 16,
        top_y + 428,
        col_w - 32,
        126,
        fill=COLORS["amber_pale"],
        border="#FCD34D",
        radius=0.08,
    )
    add_rich_runs(
        slide,
        [
            [("客观适用边界（诚实声明）：", 14, True, COLORS["amber"])],
            [
                (
                    "• 适合：跨讨论、官方关闭、补丁、AST 与正式版的多跳审计。",
                    13,
                    False,
                    COLORS["ink"],
                )
            ],
            [
                (
                    "• 不如轻工具：一次性查局部函数，单轮或本地 Git 更省；"
                    "1.19× 仅计 Neo4j 写入耗时。",
                    13,
                    False,
                    COLORS["ink"],
                )
            ],
        ],
        x3 + 24,
        top_y + 436,
        col_w - 48,
        110,
        line_spacing=1.16,
        space_after_pt=4,
    )

    add_text(
        slide,
        "HistoryKG v13 · 9 类实体 / 14 类关系（contracts.py 1.4.2）· 全部指标对应锁仓收据",
        44,
        684,
        940,
        22,
        size_px=13,
        hex_color=COLORS["subtle"],
    )
    add_text(
        slide,
        "03 / 03 · Q&A 备用",
        1040,
        684,
        196,
        22,
        size_px=13,
        bold=True,
        hex_color=COLORS["amber"],
        align="right",
    )
    slide.notes_slide.notes_text_frame.text = (
        "备用页：45 秒汇报不展开这页，老师追问证据分级、抽取漏抽容错或 "
        "Neo4j 10 倍/增量性能时切到这一页。"
    )


def _find_soffice() -> Path | None:
    found = shutil.which("soffice")
    if found:
        return Path(found)
    home_bin = Path.home() / "bin/soffice"
    if home_bin.is_file():
        return home_bin
    return None


def render_pptx_previews(pptx_path: Path, preview_dir: Path, *, dpi: int = 192) -> list[Path]:
    soffice = _find_soffice()
    if soffice is None:
        raise RuntimeError("未找到 soffice（LibreOffice），无法渲染 PPTX 预览图")
    preview_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        lo_profile = tmp_path / "lo_profile"
        lo_profile.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [
                str(soffice),
                "--headless",
                f"-env:UserInstallation={lo_profile.as_uri()}",
                "--convert-to",
                "pdf",
                "--outdir",
                str(tmp_path),
                str(pptx_path),
            ],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"soffice 转换 PDF 失败：{proc.stderr or proc.stdout}")
        pdf_path = tmp_path / f"{pptx_path.stem}.pdf"
        if not pdf_path.is_file():
            raise FileNotFoundError(f"未生成预期 PDF：{pdf_path}")
        rendered: list[Path] = []
        with fitz.open(pdf_path) as doc:
            zoom = dpi / 72.0
            matrix = fitz.Matrix(zoom, zoom)
            for idx, page in enumerate(doc, 1):
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                out_png = preview_dir / f"slide-{idx:02d}.png"
                pix.save(out_png)
                rendered.append(out_png)
        return rendered


def build_3slide_deck(
    *,
    realname: bool = False,
    roster_path: Path = DEFAULT_ROSTER,
    output_path: Path | None = None,
    preview_dir: Path | None = None,
    render_previews: bool = True,
    peer_review_note: str = "待组内确认",
) -> tuple[Path, list[Path]]:
    members = load_real_roster(roster_path) if realname else None
    target_out = output_path or (DEFAULT_REAL_OUT if realname else DEFAULT_DEID_OUT)
    target_out.parent.mkdir(parents=True, exist_ok=True)

    presentation = Presentation()
    presentation.slide_width = Inches(1280 * PX)
    presentation.slide_height = Inches(720 * PX)
    presentation.core_properties.title = (
        "HistoryKG 期末汇报实名提交版" if realname else "HistoryKG v13 期末汇报脱敏版"
    )
    presentation.core_properties.subject = "面向软件演化历史的可追溯知识图谱问答"
    presentation.core_properties.author = "第九组"
    presentation.core_properties.last_modified_by = "第九组"

    _build_slide1(presentation, members, peer_review_note=peer_review_note)
    _build_slide2(presentation)
    _build_slide3(presentation)
    presentation.save(str(target_out))

    rendered: list[Path] = []
    if render_previews:
        if preview_dir is not None:
            rendered = render_pptx_previews(target_out, preview_dir)
        elif not realname:
            rendered = render_pptx_previews(target_out, PREVIEW_DIR)
    return target_out, rendered


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--realname", action="store_true", help="生成仓外实名提交版 PPTX")
    parser.add_argument("--roster", type=Path, default=DEFAULT_ROSTER, help="六人私有名单 JSON")
    parser.add_argument("--output", type=Path, help="输出 PPTX 路径")
    parser.add_argument("--preview-dir", type=Path, help="输出 PNG 预览目录")
    parser.add_argument("--no-preview", action="store_true", help="跳过 PNG 渲染")
    parser.add_argument(
        "--peer-review-note",
        default="待组内确认",
        help="实名版组内互评说明（默认：待组内确认）",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    out_path, previews = build_3slide_deck(
        realname=args.realname,
        roster_path=args.roster,
        output_path=args.output,
        preview_dir=args.preview_dir,
        render_previews=not args.no_preview,
        peer_review_note=args.peer_review_note,
    )
    mode_tag = "实名提交版" if args.realname else "公开脱敏版"
    print(f"已生成 3 页 PPTX（{mode_tag}）：{out_path.name}（共 3 页）")
    if previews:
        print(f"已渲染 {len(previews)} 张预览图至 {previews[0].parent.name}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
