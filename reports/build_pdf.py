"""Compile the ACL two-column XeLaTeX technical report inside an isolated temp dir."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = ROOT.parent
TEX_DIR = ROOT / "reports/tex"
FIG_DIR = ROOT / "reports/figures"
DEFAULT_ROSTER = WORKSPACE_ROOT / "local/member-privacy-roster.json"
DEFAULT_DEID_OUT = ROOT / "output/pdf/ItsDangerous-技术报告.pdf"
DEFAULT_REAL_OUT = WORKSPACE_ROOT / "submission/current/ItsDangerous-技术报告_实名提交版.pdf"

FIXED_ROLES = [
    ("P1 数据与集成", "URL 作业与范围计划（来源冻结 / 公共契约 / 联调）", False),
    ("P2 图谱与查询", "Neo4j 导入与检索（关系路径 / QueryResult / 出处）", False),
    ("P3 代码与演化", "Git / AST 静态分析（提交、文件、函数与版本关系）", False),
    (
        "P4 方案、采集与模型（汇报人）",
        "前期调研 / 架构 / 独立原型（采集器 / 抽取 / 统一回答器）",
        True,
    ),
    ("P5 原型与展示", "Streamlit 页面（状态、证据展示与课程汇报）", False),
    ("P6 参考与实验", "独立参考与评审（测试隔离 / A-B 评测 / 统计）", False),
]


def _find_tex_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    texbin = Path("/Library/TeX/texbin") / name
    if texbin.is_file():
        return str(texbin)
    raise FileNotFoundError(f"未找到编译工具 {name}（请确认已安装 TeX Live / XeLaTeX）")


def _latex_escape(text: str) -> str:
    replacements = {
        "\\": r"\textbackslash{}",
        "&": r"\&",
        "%": r"\%",
        "$": r"\$",
        "#": r"\#",
        "_": r"\_",
        "{": r"\{",
        "}": r"\}",
        "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
    }
    return "".join(replacements.get(ch, ch) for ch in text)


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


def _replace_marked_block(source: str, start_marker: str, end_marker: str, body: str) -> str:
    pattern = re.compile(
        re.escape(start_marker) + r".*?" + re.escape(end_marker),
        flags=re.DOTALL,
    )
    if not pattern.search(source):
        raise ValueError(f"模板缺少标记区间：{start_marker} .. {end_marker}")
    replacement = f"{start_marker}\n{body}\n{end_marker}"
    return pattern.sub(lambda _: replacement, source, count=1)


def _apply_realname_tex(
    tex_text: str,
    members: list[dict[str, str]],
    peer_review_note: str = "待组内确认",
) -> str:
    escaped_note = _latex_escape(peer_review_note)
    author_entries = []
    for idx, member in enumerate(members):
        name = _latex_escape(member["name"])
        sid = _latex_escape(member["student_id"])
        is_presenter = FIXED_ROLES[idx][2]
        entry = f"{name}（{sid}）"
        if is_presenter:
            entry = rf"\textbf{{{entry}，汇报人}}"
        author_entries.append(entry)

    author_block = (
        "\\author{\n"
        "  复旦大学《知识图谱概念与技术》2026 秋第九组（课程实名提交版）\\\\\n"
        f"  {author_entries[0]} \\quad {author_entries[1]} \\quad {author_entries[2]} \\\\\n"
        f"  {author_entries[3]} \\quad {author_entries[4]} \\quad {author_entries[5]} \\\\\n"
        "  \\texttt{https://github.com/Charlie-Yong/HistoryKG}\n"
        "}"
    )
    updated = _replace_marked_block(
        tex_text,
        "% __AUTHOR_BLOCK_START__",
        "% __AUTHOR_BLOCK_END__",
        author_block,
    )

    rows = []
    for idx, member in enumerate(members):
        role_label, duty, is_presenter = FIXED_ROLES[idx]
        name = _latex_escape(member["name"])
        sid = _latex_escape(member["student_id"])
        if is_presenter:
            rows.append(
                rf"\textbf{{{role_label}}} & \textbf{{{name}}} & \textbf{{{sid}}} & "
                rf"\textbf{{{duty}}} & \textbf{{{escaped_note}}} \\"
            )
        else:
            rows.append(f"{role_label} & {name} & {sid} & {duty} & {escaped_note} \\\\")

    table_block = (
        "\\begin{tabularx}{\\textwidth}{L{3.5cm} L{1.8cm} L{2.2cm} Y L{2.1cm}}\n"
        "\\toprule\n"
        "\\textbf{角色与模块} & \\textbf{姓名} & \\textbf{学号} & "
        "\\textbf{阶段核心职责} & \\textbf{组内互评} \\\\\n"
        "\\midrule\n"
        + "\n".join(rows)
        + "\n\\bottomrule\n"
        "\\end{tabularx}"
    )
    updated = _replace_marked_block(
        updated,
        "% __MEMBER_TABLE_START__",
        "% __MEMBER_TABLE_END__",
        table_block,
    )
    updated = updated.replace("（仓内脱敏版）", "（课程实名提交版）")
    if peer_review_note != "待组内确认":
        updated = updated.replace(
            r"组内互评保持 \texttt{待组内确认}",
            rf"组内互评经六位成员确认均为 \texttt{{{escaped_note}}}",
        )
    return updated


def _run_cmd(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + "\n" + proc.stderr).splitlines()[-40:])
        raise RuntimeError(f"命令执行失败（exit={proc.returncode}）：{' '.join(cmd)}\n{tail}")
    return proc


def _pdf_page_count(pdf_path: Path) -> int | None:
    try:
        from pypdf import PdfReader

        return len(PdfReader(str(pdf_path)).pages)
    except ImportError:
        return None


def render_pdf_previews(pdf_path: Path, preview_dir: Path, *, dpi: int = 160) -> list[Path]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    for old_png in preview_dir.glob("page-*.png"):
        old_png.unlink()
    try:
        import fitz

        rendered: list[Path] = []
        with fitz.open(pdf_path) as doc:
            matrix = fitz.Matrix(dpi / 72.0, dpi / 72.0)
            for idx, page in enumerate(doc, 1):
                out_png = preview_dir / f"page-{idx:02d}.png"
                page.get_pixmap(matrix=matrix, alpha=False).save(out_png)
                rendered.append(out_png)
        return rendered
    except ImportError:
        sys_python = Path("/usr/bin/python3")
        if not sys_python.is_file():
            raise RuntimeError("当前环境缺少 PyMuPDF (fitz)，无法渲染预览 PNG") from None
        script = (
            "import sys, fitz; from pathlib import Path; "
            "pdf, out, dpi = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]); "
            "doc = fitz.open(pdf); mat = fitz.Matrix(dpi/72.0, dpi/72.0); "
            "out.mkdir(parents=True, exist_ok=True); "
            "[p.get_pixmap(matrix=mat, alpha=False).save(out / f'page-{i:02d}.png') "
            "for i, p in enumerate(doc, 1)]; "
            "print(len(doc))"
        )
        _run_cmd([str(sys_python), "-c", script, str(pdf_path), str(preview_dir), str(dpi)],
                 preview_dir)
        return sorted(preview_dir.glob("page-*.png"))


def compile_report(
    *,
    realname: bool = False,
    roster_path: Path = DEFAULT_ROSTER,
    output_path: Path | None = None,
    preview_dir: Path | None = None,
    dpi: int = 160,
    peer_review_note: str = "待组内确认",
) -> dict[str, object]:
    xelatex = _find_tex_tool("xelatex")
    bibtex = _find_tex_tool("bibtex")

    if not (TEX_DIR / "main.tex").is_file():
        raise FileNotFoundError(f"未找到 LaTeX 主文件：{TEX_DIR / 'main.tex'}")
    if not FIG_DIR.is_dir():
        raise FileNotFoundError(f"未找到插图目录：{FIG_DIR}")

    members = load_real_roster(roster_path) if realname else None
    target_out = output_path or (DEFAULT_REAL_OUT if realname else DEFAULT_DEID_OUT)
    target_out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        for item in TEX_DIR.iterdir():
            if item.is_file():
                shutil.copy2(item, tmp_path / item.name)
        shutil.copytree(FIG_DIR, tmp_path / "figures")

        main_tex = tmp_path / "main.tex"
        if members is not None:
            tex_text = main_tex.read_text(encoding="utf-8")
            main_tex.write_text(
                _apply_realname_tex(tex_text, members, peer_review_note=peer_review_note),
                encoding="utf-8",
            )

        xelatex_cmd = [xelatex, "-interaction=nonstopmode", "-halt-on-error", "main.tex"]
        _run_cmd(xelatex_cmd, tmp_path)
        _run_cmd([bibtex, "main"], tmp_path)
        _run_cmd(xelatex_cmd, tmp_path)
        _run_cmd(xelatex_cmd, tmp_path)

        built_pdf = tmp_path / "main.pdf"
        if not built_pdf.is_file():
            raise FileNotFoundError("XeLaTeX 未生成 main.pdf")

        log_text = (tmp_path / "main.log").read_text(encoding="utf-8", errors="replace")
        missing_chars = [
            line for line in log_text.splitlines() if "Missing character:" in line
        ]
        undefined_refs = [
            line
            for line in log_text.splitlines()
            if "undefined" in line.lower() and "warning" in line.lower()
        ]
        overfull_hboxes = [
            line for line in log_text.splitlines() if "Overfull \\hbox" in line
        ]

        shutil.copy2(built_pdf, target_out)

    pages = _pdf_page_count(target_out)
    previews = render_pdf_previews(target_out, preview_dir, dpi=dpi) if preview_dir else []
    if pages is None and previews:
        pages = len(previews)

    return {
        "output": str(target_out),
        "realname": realname,
        "pages": pages,
        "missing_characters": len(missing_chars),
        "undefined_warnings": len(undefined_refs),
        "overfull_hboxes": len(overfull_hboxes),
        "overfull_samples": overfull_hboxes[:8],
        "previews": len(previews),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--realname", action="store_true", help="生成仓外课程实名提交版 PDF")
    parser.add_argument("--roster", type=Path, default=DEFAULT_ROSTER, help="六人私有名单 JSON")
    parser.add_argument("--output", type=Path, help="输出 PDF 路径")
    parser.add_argument("--preview-dir", type=Path, help="输出逐页预览 PNG 目录")
    parser.add_argument("--dpi", type=int, default=160, help="预览 PNG 分辨率")
    parser.add_argument("--peer-review-note", default="待组内确认", help="实名提交版组内互评文本")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    summary = compile_report(
        realname=args.realname,
        roster_path=args.roster,
        output_path=args.output,
        preview_dir=args.preview_dir,
        dpi=args.dpi,
        peer_review_note=args.peer_review_note,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
