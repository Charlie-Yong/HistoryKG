import hashlib
from pathlib import Path

import pytest

from historykg.io import make_source, write_jsonl
from historykg.query.frozen_git import FILENAME, git_receipts
from tools.package_itsdangerous_course import _course_material_paths, _license_text
from tools.package_submission import (
    DEFAULT_FINAL_PPT,
    DEFAULT_REPORT_PDF,
    assert_public_member,
    inspect_presentation,
    inspect_report_pdf,
    presentation_for_status,
    report_for_status,
)


@pytest.mark.parametrize("valid_blob", [True, False])
def test_course_license_uses_verified_default_branch_snapshot_without_bare_git(
    tmp_path, valid_blob,
):
    manifest = {"dataset_id": "course-test", "repo": "pallets/itsdangerous"}
    head = "a" * 40
    text = "Frozen license text.\n"
    blob = hashlib.sha1(f"blob {len(text)}\0{text}".encode()).hexdigest()
    source = make_source(
        **manifest, kind="code", url=f"https://github.com/pallets/itsdangerous/blob/{head}/LICENSE",
        text=text, origin_key=f"portable:{head}:LICENSE", retrieved_at="2026-01-01T00:00:00Z",
        git_metadata={"commit_sha": head, "check": "file_snapshot", "path": "LICENSE",
                      "blob_sha": blob if valid_blob else "b" * 40},
    )
    write_jsonl(tmp_path / FILENAME, [source])
    receipts = git_receipts(tmp_path, **manifest)
    assert not (tmp_path / "p3/history.git").exists()
    if valid_blob:
        assert _license_text(tmp_path, manifest, head, receipts) == text.encode()
    else:
        with pytest.raises(ValueError, match="recorded Git blob"):
            _license_text(tmp_path, manifest, head, receipts)


def test_private_and_credential_members_are_rejected():
    for name in (
        "source/evaluation/private_test/questions.json",
        "source/.local/project.json",
        "source/config/credentials.json",
        "source/config/client.key",
        "source/config/client.pem",
        "source/.env.local",
    ):
        with pytest.raises(ValueError):
            assert_public_member(name)

    assert_public_member("source/config/model.example.json")
    assert_public_member("source/config/.env.example")


def test_final_requires_existing_pptx(tmp_path):
    with pytest.raises(ValueError, match="最终PPT存在"):
        inspect_presentation(tmp_path / "missing.pptx", require_exists=True)

    wrong_suffix = tmp_path / "final.pdf"
    wrong_suffix.write_bytes(b"not a deck")
    with pytest.raises(ValueError, match=".pptx"):
        inspect_presentation(wrong_suffix, require_exists=True)


def test_final_requires_a_tracked_presentation(tmp_path):
    deck = tmp_path / "final.pptx"
    deck.write_bytes(b"fake pptx")
    with pytest.raises(ValueError, match="待打包提交跟踪"):
        inspect_presentation(deck, require_exists=True, require_tracked=True, root=tmp_path)


def test_final_requires_existing_and_tracked_pdf_report(tmp_path):
    with pytest.raises(ValueError, match="最终PDF报告存在"):
        inspect_report_pdf(tmp_path / "missing.pdf", require_exists=True)

    wrong_suffix = tmp_path / "report.txt"
    wrong_suffix.write_bytes(b"not a report")
    with pytest.raises(ValueError, match=".pdf"):
        inspect_report_pdf(wrong_suffix, require_exists=True)

    report = tmp_path / "report.pdf"
    report.write_bytes(b"%PDF-1.7")
    with pytest.raises(ValueError, match="待打包提交跟踪"):
        inspect_report_pdf(report, require_exists=True, require_tracked=True, root=tmp_path)


@pytest.mark.skipif(
    not (Path(__file__).resolve().parents[1] / ".git").exists(),
    reason="Git tracking of the legacy release files requires a checkout",
)
def test_final_artifacts_are_git_tracked():
    assert presentation_for_status("final", None)["path"] == DEFAULT_FINAL_PPT.as_posix()
    assert report_for_status("final", None)["path"] == DEFAULT_REPORT_PDF.as_posix()


def test_final_candidate_and_final_status_validation():
    assert presentation_for_status("final_candidate", None) is None
    assert report_for_status("final_candidate", None) is None
    assert presentation_for_status("final_candidate", DEFAULT_FINAL_PPT)["bytes"] > 0
    assert report_for_status("final_candidate", DEFAULT_REPORT_PDF)["bytes"] > 0
    with pytest.raises(ValueError, match="未知包状态"):
        presentation_for_status("submitted", None)
    with pytest.raises(ValueError, match="未知包状态"):
        report_for_status("submitted", None)
    with pytest.raises(ValueError, match="最终PPT存在"):
        presentation_for_status("final_candidate", Path("missing.pptx"))
    with pytest.raises(ValueError, match="最终PDF报告存在"):
        report_for_status("final_candidate", Path("missing.pdf"))


def test_course_package_readme_uses_source_install_dir_and_report_is_clean():
    import re

    root = Path(__file__).resolve().parents[1]
    readme = (root / "demo/final/HistoryKG-随包说明.md").read_text(encoding="utf-8")
    assert "(cd source && ../.venv/bin/python -m pip install -r requirements.txt)" in readme
    assert "pip install -r source/requirements.txt" not in readme
    assert "tools.serve_frozen frozen" in readme
    assert "--config materials/itsdangerous.example.json" in readme
    assert "HISTORYKG_DEMO_BOLT_PORT" in readme
    assert "HISTORYKG_REPLAY_FILE=materials/itsdangerous-replay.json" in readme
    assert "tools.launch_demo" not in readme
    assert "--extra-dataset" not in readme
    assert "Start-Flask.cmd" not in readme

    report = (root / "reports/itsdangerous_final.md").read_text(encoding="utf-8")
    assert "$" not in report and "\\mathcal" not in report
    assert ".local/" not in report
    table_nums = re.findall(r"^\*\*表 (\d+)：", report, re.M)
    assert table_nums == [str(i) for i in range(1, 13)]

    for rel in (
        "README.md",
        "AGENTS.md",
        "demo/final/HistoryKG-随包说明.md",
        "demo/final/材料说明.md",
        "demo/final/ItsDangerous-操作与讲稿.md",
    ):
        text = (root / rel).read_text(encoding="utf-8")
        assert "v13" in text and "v10" not in text, f"Stale version reference in {rel}"


def test_course_package_uses_revision_artifacts_and_keeps_explicit_overrides():
    root = Path(__file__).resolve().parents[1]
    deck, report_pdf = _course_material_paths(realname_course=False)
    assert deck == root / "demo/final/HistoryKG-答辩修订版.pptx"
    assert report_pdf == root / "output/pdf/HistoryKG-技术报告修订版.pdf"
    assert deck.is_file() and report_pdf.is_file()

    realname_deck, realname_report = _course_material_paths(realname_course=True)
    assert realname_deck.name == "ItsDangerous-期末汇报_实名提交版.pptx"
    assert realname_report.name == "ItsDangerous-技术报告_实名提交版.pdf"

    historical_deck = root / "demo/final/ItsDangerous-期末汇报.pptx"
    historical_report = root / "output/pdf/ItsDangerous-技术报告.pdf"
    assert historical_deck.is_file() and historical_report.is_file()
    assert _course_material_paths(
        realname_course=False,
        deck=historical_deck,
        report_pdf=historical_report,
    ) == (historical_deck, historical_report)
