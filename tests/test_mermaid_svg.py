import re
import sys
from pathlib import Path
from xml.dom import minidom

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tinycss2

import mermaid_svg

SCOPE_A = 'mmd-aaaaaaaaaaaaaaaa-1'
SCOPE_B = 'mmd-bbbbbbbbbbbbbbbb-2'
SHA = 'a' * 64

SVG = '''<svg id="my-svg" width="100%" class="flowchart" xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 40" style="background-color: white; max-width: 100px;" role="graphics-document document" aria-roledescription="flowchart-v2">
<title>system flow</title>
<style>#my-svg{font-family:"Recursive";} #my-svg > g{fill:#123;} #my-svg .node rect{fill:#00f;} .plain{color:red;} @keyframes dash{to{stroke-dashoffset:0}} @import url(http://evil.example/x.css);</style>
<defs><marker id="arrow" markerWidth="10" markerHeight="10" refX="9" refY="3" orient="auto"><path d="M0,0 L0,6 L9,3 z"/></marker></defs>
<g class="node" id="my-svg-A"><rect width="20" height="10" onload="alert(1)"/><foreignObject width="20" height="10"><div xmlns="http://www.w3.org/1999/xhtml" aria-labelledby="label-A"><span id="label-A">可搜索 文字</span></div></foreignObject></g>
<path d="M1 1 L2 2" marker-end="url(#arrow)" onclick="evil()"/>
<script>alert(1)</script>
<a id="link" href="javascript:alert(1)" xlink:href="http://evil.example"><text>外部</text></a>
<image href="http://evil.example/pic.png"/>
<animate id="anim" attributeName="x" begin="my-svg-A.click" dur="1s"/>
</svg>'''


def _prepare(scope=SCOPE_A, text=SVG):
    result = mermaid_svg.prepare_inline_svg(text, scope, SHA)
    assert result, 'expected an inline SVG'
    return result


def _style_text(svg):
    match = re.search(r'<style>(.*?)</style>', svg, re.S)
    assert match, 'expected a style element'
    return match.group(1)


def test_root_keeps_viewbox_class_and_accessible_name():
    svg = _prepare()
    dom = minidom.parseString(svg)
    root = dom.documentElement
    assert root.getAttribute('viewBox') == '0 0 100 40'
    assert root.getAttribute('role') == 'img'
    assert root.getAttribute('aria-label') == 'system flow'
    assert root.getAttribute('data-mermaid-sha') == SHA
    assert root.getAttribute('width') == '100'
    assert root.getAttribute('height') == '40'
    classes = root.getAttribute('class').split()
    assert 'mermaid-diagram' in classes
    assert 'flowchart' in classes
    assert not root.hasAttribute('style')
    assert 'background-color' not in svg
    # The <title> text moved into aria-label instead of adding a duplicate line
    # to the reader's selectable text.
    assert '<title' not in svg


def test_script_events_and_external_references_are_removed():
    svg = _prepare()
    assert '<script' not in svg
    assert 'onload' not in svg
    assert 'onclick' not in svg
    assert 'javascript:' not in svg
    assert 'http://evil.example' not in svg
    assert '<image' not in svg


def test_foreign_object_text_is_preserved():
    svg = _prepare()
    assert '<foreignObject' in svg
    assert '可搜索 文字' in svg
    assert '外部' in svg


def test_ids_and_references_are_scoped_to_this_diagram():
    svg = _prepare()
    dom = minidom.parseString(svg)
    ids = {element.getAttribute('id') for element in dom.getElementsByTagName('*')
           if element.hasAttribute('id')}
    assert SCOPE_A + '-my-svg' in ids
    assert SCOPE_A + '-arrow' in ids
    assert SCOPE_A + '-label-A' in ids
    assert 'my-svg' not in ids
    assert 'url(#' + SCOPE_A + '-arrow)' in svg
    marker = next(element for element in dom.getElementsByTagName('path')
                  if element.hasAttribute('marker-end'))
    assert marker.getAttribute('marker-end') == 'url(#' + SCOPE_A + '-arrow)'
    label = next(element for element in dom.getElementsByTagName('div')
                 if element.hasAttribute('aria-labelledby'))
    assert label.getAttribute('aria-labelledby') == SCOPE_A + '-label-A'
    assert not dom.getElementsByTagName('animate')
    assert 'begin=' not in svg


def test_smil_animation_elements_are_dropped():
    svg = _prepare()
    for tag in ('animate', 'animateMotion', 'animateTransform', 'set', 'mpath'):
        assert '<' + tag not in svg
    assert 'attributeName' not in svg
    assert 'dur=' not in svg


def test_style_is_scoped_to_this_diagram_only():
    svg = _prepare()
    css = _style_text(svg)
    root_selector = '#' + SCOPE_A + '-my-svg'
    assert root_selector in css
    assert '@import' not in css
    assert 'evil.example' not in css
    assert '@keyframes ' + SCOPE_A + '-my-svg-dash' in css
    # Quotes and the ``>`` child combinator must survive as real CSS, not as
    # XML entities that the raw-text <style> element would keep literally.
    assert 'font-family:"Recursive"' in css
    assert '> g' in css
    assert '&quot;' not in css
    assert '&gt;' not in css
    rules = tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True)
    qualified = [rule for rule in rules if rule.type == 'qualified-rule']
    assert qualified
    for rule in qualified:
        for selector in tinycss2.serialize(rule.prelude).split(','):
            assert root_selector in selector, selector
    assert '#' + SCOPE_B not in css


def test_same_svg_gets_distinct_scopes_and_self_consistent_references():
    first = _prepare(SCOPE_A)
    second = _prepare(SCOPE_B)
    assert SCOPE_A in first and SCOPE_B not in first
    assert SCOPE_B in second and SCOPE_A not in second
    assert 'url(#' + SCOPE_A + '-arrow)' in first
    assert 'url(#' + SCOPE_B + '-arrow)' in second


def test_default_palette_uses_theme_tokens_without_overwriting_classdef_colors():
    source = '''<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">
    <style>#my-svg{fill:#28253D}#my-svg .node rect{fill:#ffffff;stroke:#28253D}#my-svg .flowchart-link{stroke:#000000}#my-svg .entry rect{fill:#E3F2FD;stroke:#1565C0}#my-svg .entry text{fill:#0D47A1}</style>
    <rect id="node" fill="#ffffff" stroke="#000000"/>
    <text fill="#28253D" style="color:#28253D">开始</text>
    </svg>'''
    svg = _prepare(text=source)
    assert 'var(--diagram-node-fill, #ffffff)' in svg
    assert 'var(--diagram-line, #000000)' in svg
    assert svg.count('var(--diagram-text, #28253D)') >= 3
    assert 'fill:#E3F2FD' in svg
    assert 'stroke:#1565C0' in svg
    assert 'fill:#0D47A1' in svg
    assert 'var(--diagram-node-fill, #E3F2FD)' not in svg


def test_invalid_svg_returns_none_instead_of_raising():
    assert mermaid_svg.prepare_inline_svg('', SCOPE_A) is None
    assert mermaid_svg.prepare_inline_svg('<svg><g></svg>', SCOPE_A) is None
    assert mermaid_svg.prepare_inline_svg('<html></html>', SCOPE_A) is None
    assert mermaid_svg.prepare_inline_svg('<!DOCTYPE svg [<!ENTITY x "y">]><svg/>', SCOPE_A) is None
    assert mermaid_svg.prepare_inline_svg(SVG, '') is None
    assert mermaid_svg.prepare_inline_svg(SVG, 'bad scope') is None


def test_serialized_output_is_valid_xml_with_preserved_namespaces():
    svg = _prepare()
    dom = minidom.parseString(svg)
    assert dom.documentElement.namespaceURI == mermaid_svg.SVG_NS
    foreign = dom.getElementsByTagName('foreignObject')
    assert foreign
    div = next(element for element in dom.getElementsByTagName('div')
               if element.hasAttribute('xmlns'))
    assert div.namespaceURI == mermaid_svg.XHTML_NS


def test_style_tag_escape_is_rejected():
    malicious = (
        '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<style>#my-svg{font-family:"x";content:"&lt;/style&gt;&lt;script&gt;'
        'alert(1)&lt;/script&gt;"}</style><text>safe</text></svg>'
    )
    # The XML parser decodes the entities to a literal ``</style><script>``;
    # inlining that as raw text would escape the element, so refuse it.
    assert mermaid_svg.prepare_inline_svg(malicious, SCOPE_A, SHA) is None


def test_css_escape_cannot_reintroduce_a_style_close():
    # \3c = '<', \2f = '/', \3e = '>'. tinycss2 decodes these in an ident, so a
    # final serialised-CSS check is needed on top of the raw-input check.
    malicious = (
        '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<style>@keyframes \\3c \\2f style\\3e \\3c script\\3e {from{opacity:0}}'
        '</style><text>safe</text></svg>'
    )
    assert mermaid_svg.prepare_inline_svg(malicious, SCOPE_A, SHA) is None


def test_css_comments_cannot_hide_an_external_url():
    source = (
        '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<style>#my-svg .node{fill:#00f;background:url/**/(https://evil.example/comment)}'
        '#my-svg .edge{background:url(/**/https://evil.example/inside)}</style>'
        '<rect id="node" class="node" '
        'style="fill:#123;background:url/**/(https://evil.example/attr)"/>'
        '</svg>'
    )
    svg = _prepare(text=source)
    assert 'evil.example' not in svg
    assert 'url/**/' not in svg
    # A safe declaration in the same rule as the dropped one still survives.
    assert 'fill:#00f' in svg
    assert 'fill:#123' in svg


def test_external_url_whitespace_and_escape_variants_are_dropped():
    source = (
        '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<rect id="a" style="fill:url( https://evil.example/space )"/>'
        '<rect id="b" style="fill:url(&quot;https://evil.example/quote&quot;)"/>'
        '<rect id="c" style="fill:url(\\68ttps://evil.example/escaped)"/>'
        '<rect id="d" fill="url(  https://evil.example/attr  )"/>'
        '</svg>'
    )
    svg = _prepare(text=source)
    assert 'evil.example' not in svg
    # The elements stay; only the dangerous attributes are removed.
    assert svg.count('<rect') == 4


def test_comment_like_string_does_not_hide_an_external_url():
    # A naive raw-text comment strip would remove the span from ``/*`` inside
    # the first string to ``*/`` inside the last, swallowing the url. Tokenising
    # first keeps the quoted strings as tokens and still finds the url.
    source = (
        '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<text style="content:&quot;/*&quot; url(https://evil.example/x) '
        '&quot;*/&quot;">text</text>'
        '</svg>'
    )
    svg = _prepare(text=source)
    assert 'evil.example' not in svg
    assert '<text>text</text>' in svg


def test_local_fragment_urls_survive_and_are_rescoped():
    source = (
        '<svg id="my-svg" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
        '<defs>'
        '<linearGradient id="grad"><stop offset="0"/></linearGradient>'
        '<marker id="arrow" markerWidth="4" markerHeight="4">'
        '<path d="M0,0 L0,6 L9,3 z"/></marker>'
        '</defs>'
        '<rect fill="url(#grad)" style="stroke:url(&quot;#grad&quot;)"/>'
        '<path marker-end="url(#arrow)" d="M0 0 L1 1"/>'
        '</svg>'
    )
    svg = _prepare(text=source)
    assert 'url(#' + SCOPE_A + '-grad)' in svg
    assert 'url(#' + SCOPE_A + '-arrow)' in svg
    # Both the attribute and the inline style keep the local reference.
    rect = next(element for element in minidom.parseString(svg).getElementsByTagName('rect'))
    assert rect.getAttribute('fill') == 'url(#' + SCOPE_A + '-grad)'
    assert rect.getAttribute('style') == 'stroke:url(#' + SCOPE_A + '-grad)'


def test_max_svg_bytes_is_unchanged():
    assert mermaid_svg.MAX_SVG_BYTES == 8 * 1024 * 1024
