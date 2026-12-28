import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import mermaid_check
import mermaid_diagrams

LR = 'flowchart LR\n  A["开始"] --> B["结束"]\n'
TD = 'flowchart TD\n  A[Start] --> B[End]\n'
BROKEN = 'flowchart LR\n  STAGE["x"] <--|"当前执行入口"| SOP["y"]\n'


def svg(width, height, points=()):
    """Return a minimal SVG carrying the metrics the lint reads."""
    nodes = ''.join(
        '<g class="node default" transform="translate(%s, %s)"><rect width="152"/></g>' % (x, y)
        for x, y in points)
    return '<svg viewBox="4 4 %s %s">%s</svg>' % (width, height, nodes)


def renderer_returning(result):
    calls = []

    def fake(source):
        calls.append(source)
        return result

    fake.calls = calls
    return fake


def codes(block):
    return [finding.code for finding in block.findings]


def options(**overrides):
    base = dict(max_width=mermaid_check.MAX_WIDTH_PX, max_height=mermaid_check.MAX_HEIGHT_PX,
                allow_vertical=False, render=True)
    base.update(overrides)
    return base


def test_fences_reports_each_block_with_its_opening_line():
    text = '# 标题\n\n```mermaid\nflowchart LR\n  A --> B\n```\n\n正文\n\n```mermaid\nsequenceDiagram\n```\n'
    assert mermaid_check.fences(text) == [
        (3, 'flowchart LR\n  A --> B\n'), (10, 'sequenceDiagram\n')]
    assert mermaid_check.fences('```mermaid\n' + LR) == []


def test_fences_ignores_indented_closer_of_an_inner_fence():
    text = '```mermaid\nflowchart LR\n  A --> B\n  ```\n  C --> D\n```\n'
    assert mermaid_check.fences(text) == [
        (1, 'flowchart LR\n  A --> B\n  ```\n  C --> D\n')]


def test_classify_reads_kind_and_orientation_past_directives():
    directive = '%%{init: {"themeVariables": {"fontSize": "13px"}}}%%\n'
    frontmatter = '---\nconfig:\n  flowchart:\n    rankSpacing: 30\n---\n'
    assert mermaid_check.classify(directive + LR) == (mermaid_check.KIND_FLOWCHART, 'LR')
    assert mermaid_check.classify(frontmatter + LR) == (mermaid_check.KIND_FLOWCHART, 'LR')
    assert mermaid_check.classify('graph TD\n  A --> B\n') == (mermaid_check.KIND_FLOWCHART, 'TD')
    assert mermaid_check.classify('sequenceDiagram\n  A->>B: x\n') == (
        mermaid_check.KIND_SEQUENCE, '')
    assert mermaid_check.classify('pie\n  title x\n') == ('pie', '')


def test_broken_arrow_fails_the_render_with_the_cause():
    block = mermaid_check.check_block('doc.md', 7, BROKEN, **options(renderer=renderer_returning(None)))
    assert block.failed
    assert codes(block) == ['RENDER_FAILED']
    assert 'not arrows' in block.findings[0].message


def test_vertical_flowchart_is_an_error_unless_allowed():
    block = mermaid_check.check_block('doc.md', 1, TD, **options(renderer=renderer_returning(svg(500, 100))))
    assert codes(block) == ['ORIENTATION']
    assert block.failed
    allowed = mermaid_check.check_block('doc.md', 1, TD, **options(
        allow_vertical=True, renderer=renderer_returning(svg(500, 100))))
    assert allowed.findings[0].code == 'ORIENTATION' and not allowed.failed
    sequence = mermaid_check.check_block(
        'doc.md', 1, 'sequenceDiagram\n', **options(renderer=renderer_returning(svg(500, 100))))
    assert sequence.kind == mermaid_check.KIND_SEQUENCE
    assert codes(sequence) == [] and not sequence.failed


def test_orientation_rule_applies_only_to_flowcharts():
    """Only flowchart has a direction rule; other kinds are checked for render and size."""
    for source in ('sequenceDiagram\n  A->>B: x\n', 'pie\n  title x\n', 'classDiagram\n  A <|-- B\n'):
        block = mermaid_check.check_block(
            'doc.md', 1, source, **options(renderer=renderer_returning(svg(500, 100))))
        assert block.kind != mermaid_check.KIND_FLOWCHART
        assert 'ORIENTATION' not in codes(block)
        assert not block.failed


def test_size_budget_uses_the_reader_scale():
    scale = mermaid_diagrams.SVG_SIZE_SCALE
    edge = round(mermaid_check.MAX_WIDTH_PX / scale)
    too_wide = mermaid_check.check_block(
        'doc.md', 1, LR, **options(renderer=renderer_returning(svg(edge + 1, 100))))
    assert 'TOO_WIDE' in codes(too_wide) and too_wide.failed
    at_limit = mermaid_check.check_block(
        'doc.md', 1, LR, **options(renderer=renderer_returning(svg(edge, 100))))
    assert codes(at_limit) == [] and not at_limit.failed
    too_tall = mermaid_check.check_block(
        'doc.md', 1, LR, **options(renderer=renderer_returning(svg(500, 451))))
    assert 'TOO_TALL' in codes(too_tall) and too_tall.failed
    fits = mermaid_check.check_block(
        'doc.md', 1, LR, **options(renderer=renderer_returning(svg(700, 100))))
    assert codes(fits) == [] and not fits.failed
    assert fits.size == (round(700 * scale), round(100 * scale))


def test_grid_merges_near_equal_centres_and_explains_a_budget_miss():
    assert mermaid_check.svg_metrics(svg(900, 300, ((88, 50), (280, 50), (280, 140), (472, 50)))) == (
        900, 300, 3, 2)
    banding = svg(900, 300, ((88, 50), (280, 55), (472, 60), (664, 140)))
    assert mermaid_check.svg_metrics(banding) == (900, 300, 4, 2)
    assert mermaid_check.svg_metrics('<svg/>') is None
    wide = mermaid_check.check_block(
        'doc.md', 1, LR, **options(renderer=renderer_returning(
            svg(900, 100, tuple((88 + 192 * index, 50) for index in range(5))))))
    assert codes(wide) == ['TOO_WIDE'] and '5 columns' in wide.findings[0].message
    tall = mermaid_check.check_block(
        'doc.md', 1, LR, **options(renderer=renderer_returning(
            svg(700, 320, tuple((88, 50 + 90 * index) for index in range(4))))))
    assert codes(tall) == ['TOO_TALL'] and '4 rows' in tall.findings[0].message


def test_label_budgets_are_reported_once_per_kind():
    source = (
        'flowchart LR\n'
        '  A["一二三四五六七八"] -->|"四字"| B["一二三四五六七八九"]\n'
        '  B -->|"五个汉字啦"| C["一<br/>二<br/>三"]\n'
        '  C --> D["smartvlm-guidance"]\n')
    findings = mermaid_check.label_findings(source)
    assert [finding.code for finding in findings] == ['EDGE_LABEL', 'NODE_LABEL']
    assert '1 of 2 edge labels' in findings[0].message and '五个汉字啦' in findings[0].message
    assert '3 node labels' in findings[1].message and '一二三四五六七八九' in findings[1].message
    clean = mermaid_check.label_findings(LR)
    assert clean == []


def test_visual_width_counts_one_cjk_character_as_two():
    assert mermaid_check.visual_width('ab') == 2
    assert mermaid_check.visual_width('汉字') == 4
    assert mermaid_check.visual_width('') == 0


def test_static_mode_skips_the_renderer():
    spy = renderer_returning(svg(500, 100))
    block = mermaid_check.check_block('doc.md', 1, BROKEN, **options(render=False, renderer=spy))
    assert codes(block)[0] == 'STATIC_ONLY' and not block.failed
    assert spy.calls == []


def test_check_files_lints_every_markdown_under_a_directory(tmp_path):
    (tmp_path / 'sub').mkdir()
    (tmp_path / 'a.md').write_text('```mermaid\n' + LR + '```\n', encoding='utf-8')
    (tmp_path / 'sub' / 'b.markdown').write_text('```mermaid\n' + TD + '```\n', encoding='utf-8')
    (tmp_path / 'sub' / 'notes.txt').write_text('```mermaid\n' + BROKEN + '```\n', encoding='utf-8')
    blocks = mermaid_check.check_files([str(tmp_path)], **options(renderer=renderer_returning(svg(500, 100))))
    assert [block.line for block in blocks] == [1, 1]
    assert sorted(Path(block.path).name for block in blocks) == ['a.md', 'b.markdown']


def test_run_prints_one_line_per_diagram_and_exits_one_on_failure(tmp_path, capsys):
    doc = tmp_path / 'doc.md'
    doc.write_text('# t\n\n```mermaid\n' + BROKEN + '```\n\n```mermaid\n' + LR + '```\n', encoding='utf-8')
    fake = lambda source: None if '<--' in source else svg(500, 100)  # noqa: E731
    code = mermaid_check.run([str(doc)], **options(renderer=fake))
    out = capsys.readouterr().out
    assert code == 1
    assert 'FAIL' in out and 'OK' in out and 'doc.md:3' in out and 'doc.md:8' in out
    assert '2 diagram(s): 1 failed' in out and 'rules:' in out
    doc.write_text('```mermaid\n' + LR + '```\n', encoding='utf-8')
    assert mermaid_check.run([str(doc)], **options(renderer=renderer_returning(svg(500, 100)))) == 0


def test_run_fails_when_the_renderer_is_not_installed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mermaid_diagrams, 'available', lambda: False)
    doc = tmp_path / 'doc.md'
    doc.write_text('```mermaid\n' + LR + '```\n', encoding='utf-8')
    assert mermaid_check.run([str(doc)]) == 1
    assert 'mermaid-cli is not installed' in capsys.readouterr().out


def test_main_honours_the_budget_options(tmp_path, capsys, monkeypatch):
    doc = tmp_path / 'doc.md'
    doc.write_text('```mermaid\n' + LR + '```\n', encoding='utf-8')
    monkeypatch.setattr(mermaid_check, 'render_source', lambda source: svg(700, 100))
    assert mermaid_check.main([str(doc)]) == 0
    assert mermaid_check.main(['--max-width', '900', str(doc)]) == 1
    assert 'TOO_WIDE' in capsys.readouterr().out


@pytest.mark.skipif(not mermaid_diagrams.available(), reason='mermaid-cli is not installed')
def test_real_renderer_rejects_the_broken_arrow_and_accepts_a_small_flow():
    broken = mermaid_check.check_block('doc.md', 1, BROKEN, **options())
    assert 'RENDER_FAILED' in codes(broken)
    small = mermaid_check.check_block('doc.md', 1, LR, **options())
    assert small.failed is False and small.grid == (2, 1)
