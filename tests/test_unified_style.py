"""Every document must take its global layout from the reader stylesheet.

A document may add component classes (.hero, .part-title, .toc), but must not
restyle the elements whose presentation the reader owns: body, headings,
paragraphs, code, tables, page/section containers.

Two earlier bugs made this check pass while the pages were still broken:
  * it only read the first <style> block, so a second block could override body;
  * it only matched <style> without attributes, so <style id="..."> was ignored.
"""
import os
import re
import pytest
from pathlib import Path

# Elements whose presentation reader.css owns. html/body keep their colour and
# counter-reset in documents (print themes, KaTeX counters), so they are not listed.
GLOBAL = {'header', 'header h1', 'header p', 'nav', 'nav a', 'main', 'section',
          'article', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'p,li', 'ul', 'ol', 'li',
          'code', 'pre', 'pre code', 'table', 'th', 'td', 'th,td', 'footer'}
STYLE_BLOCK = re.compile(r'<style[^>]*>(.*?)</style>', re.S | re.I)
# @media blocks hold rules too; strip the wrapper so its inner selectors are read.
AT_RULE = re.compile(r'@[a-z-]+[^{]*\{', re.I)
ROOT = Path(os.environ['RVG_ARCH_DIR']) if os.environ.get('RVG_ARCH_DIR') else None


def global_rules(html):
    found = []
    for block in STYLE_BLOCK.findall(html):
        for selector, _body in re.findall(r'([^{}]+)\{([^{}]*)\}', AT_RULE.sub('', block)):
            for part in selector.split(','):
                part = re.sub(r'\s+', ' ', part.strip())
                if not part or part.startswith('@'):
                    continue
                if part.lower() in GLOBAL or part.split()[0].lower() in GLOBAL:
                    found.append(part)
    return sorted(set(found))


@pytest.mark.skipif(ROOT is None or not ROOT.exists(), reason='set RVG_ARCH_DIR to the guides folder')
def test_guides_do_not_restyle_global_elements():
    guides = sorted(ROOT.glob('*GUIDE.html')) + sorted(ROOT.glob('cosmos3_transfer_auto_report/*GUIDE.html'))
    assert guides, 'no guides found'
    offenders = {str(g.relative_to(ROOT)): r for g in guides if (r := global_rules(g.read_text(encoding='utf-8')))}
    assert not offenders, f'documents restyle global elements: {offenders}'


def test_the_checker_catches_second_style_block_with_attributes():
    html = ('<html><head><style>p{color:red}</style></head><body>'
            '<style id="late">  main  {max-width:none!important}</style>'
            '<style>@media (max-width:600px){h2{margin:0}}</style>'
            '</body></html>')
    assert global_rules(html) == ['h2', 'main', 'p']
