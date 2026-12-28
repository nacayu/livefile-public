import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import server


def test_task_lists_render_as_disabled_checkboxes_without_scripts():
    html = server.html_for(b'- [ ] todo\n- [x] done\n', '.md')
    assert 'task-list-item' in html
    assert 'type="checkbox"' in html
    assert 'disabled' in html
    assert '<script' not in html


def test_footnotes_and_definition_lists_render():
    html = server.html_for(b'Term\n: Definition\n\nNote[^1]\n\n[^1]: text\n', '.md')
    assert '<dl>' in html and '<dd>Definition</dd>' in html
    assert 'footnote-ref' in html and 'footnote-backref' in html


def test_math_is_converted_to_mathml_server_side():
    inline = server.html_for(b'Inline $x^2$ here.\n', '.md')
    block = server.html_for(b'$$\n\\\\sum_{i=1}^n i\n$$\n', '.md')
    assert '<math' in inline and '<msup>' in inline
    assert '<math' in block and 'display="block"' in block
    assert '\\(' not in inline and '\\[' not in block


def test_invalid_math_keeps_the_original_wrapper():
    html = server.html_for(b'Bad $\\\\notacommand{$ here.\n', '.md')
    assert 'arithmatex' in html


def test_mermaid_fence_stays_a_code_block_in_phase_one():
    html = server.html_for(b'```mermaid\ngraph TD; A-->B;\n```\n', '.md')
    assert 'graph TD; A--&gt;B;' in html or 'graph TD; A-->B;' in html
    assert '<svg' not in html


def test_existing_tables_and_fenced_code_still_render():
    html = server.html_for(b'| A | B |\n| --- | --- |\n| 1 | 2 |\n\n```python\nprint(42)\n```\n', '.md')
    assert '<table>' in html
    assert '<code>' in html and 'class="nb">print' in html


def test_admonitions_details_and_inline_marks_render():
    source = (
        b'!!! note "Tip"\n    body\n\n'
        b'??? info "More"\n    hidden\n\n'
        b'Press ++ctrl+c++ for ==mark==, ~~del~~, H~2~O and x^2^.\n'
    )
    html = server.html_for(source, '.md')
    assert 'admonition note' in html and 'admonition-title' in html
    assert '<details' in html and '<summary' in html
    assert '<kbd' in html and '<mark>' in html and '<del>' in html
    assert '<sub>' in html and '<sup>' in html
    assert '<script' not in html


def test_code_blocks_carry_pygments_tokens_and_a_themed_stylesheet():
    html = server.html_for(b'```python\ndef f():\n    return 1\n```\n', '.md')
    assert 'class="highlight"' in html and 'class="k"' in html
    root = Path(__file__).resolve().parents[1]
    reader_css = (root / 'static' / 'reader.css').read_text(encoding='utf-8')
    assert '@import url("code.css")' in reader_css
    code_css = (root / 'static' / 'code.css').read_text(encoding='utf-8')
    assert '.highlight .k' in code_css
    # Tokens are scoped per theme id so any element can carry a theme, and the
    # auto block follows the operating system.
    for theme in ('light', 'dark', 'vscode', 'tokyo', 'github', 'green', 'paper', 'auto'):
        assert '[data-theme="{}"] .highlight .k'.format(theme) in code_css, theme
