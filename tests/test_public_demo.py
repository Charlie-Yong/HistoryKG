"""Exercise all file / question combinations against the shipped Flask archive."""

from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_public_file_questions():
    app = Path(__file__).resolve().parents[1] / "app/public_demo.py"
    ui = AppTest.from_file(str(app), default_timeout=45).run()
    assert not ui.exception
    assert ui.subheader[0].value == "PR#6096"
    assert "05e9c6bd" in ui.code[0].value
    paths = ui.selectbox[0].options
    assert len(paths) == 14
    merges = {}
    incoming, outgoing = set(), set()
    for path in paths:
        for i in range(3):
            ui.selectbox[0].select(path)
            ui.selectbox[1].select_index(i).run()
            assert not ui.exception, (path, i)
            if ui.info:
                assert "样本中未找到" in ui.info[0].value
                assert not ui.code and not ui.get("iframe")
                continue
            assert len(ui.get("iframe")) == 1
            if i == 0:
                merges[path] = ui.subheader[0].value
                assert '"merged": true' in ui.code[0].value
                assert path in ui.code[1].value
                continue
            other_files = set()
            for panel in ui.expander:
                other, sha = panel.label.split(" · ")
                other_files.add(other)
                assert "import" in panel.code[0].value
                if i == 1:
                    incoming.add((other, path, sha))
                else:
                    outgoing.add((path, other, sha))
            assert f"{len(other_files)} 条" in ui.subheader[0].value
    assert len(merges) == 8
    assert merges["tests/test_cli.py"] == "PR#6095"
    assert incoming == outgoing
    assert len(incoming) == 25
    assert len({(a, b) for a, b, _ in incoming}) == 22
