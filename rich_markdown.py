"""Server-side rich Markdown rendering for Livefile.

Python-Markdown stays the parser. pymdown extensions add task lists, footnotes,
definition lists and richer fences. Math is converted to MathML server-side so
the reader iframe never needs scripts; a failed conversion keeps the original
arithmatex wrapper.
"""

import html
import itertools
import re

import markdown
from latex2mathml.converter import convert as latex_to_mathml

try:
    import mermaid_diagrams
except ImportError:  # pragma: no cover - legacy installs keep Mermaid as code
    mermaid_diagrams = None

EXTENSIONS = [
    'tables',
    'sane_lists',
    'def_list',
    'footnotes',
    'admonition',
    'pymdownx.details',
    'pymdownx.keys',
    'pymdownx.mark',
    'pymdownx.tilde',
    'pymdownx.caret',
    'pymdownx.tasklist',
    'pymdownx.arithmatex',
    'pymdownx.superfences',
]
EXTENSION_CONFIGS = {
    'pymdownx.tasklist': {'custom_checkbox': True},
    'pymdownx.arithmatex': {'generic': True, 'preview': False},
}


def _mermaid_format(render_diagrams):
    # The counter is per render() call, so two identical diagrams in one
    # document get different scopes even though they share a cache key.
    occurrences = itertools.count(1)

    def render_fence(source, language, css_class, options, md, **kwargs):
        text = (source or '').strip()
        escaped = html.escape(text)
        sha = mermaid_diagrams.render(text) if render_diagrams and mermaid_diagrams else None
        svg = None
        if sha:
            scope = 'mmd-{}-{}'.format(sha[:16], next(occurrences))
            try:
                svg = mermaid_diagrams.inline_svg(sha, scope)
            except Exception:
                svg = None
        if sha and svg:
            # A rendered diagram is a focusable region so keyboard users can
            # reach it; the source fallback below stays plain.
            return (
                '<div class="mermaid-block" tabindex="0" role="region" aria-label="Mermaid 图表">'
                '{}'
                '<pre class="mermaid-source" hidden><code class="language-mermaid">{}</code></pre>'
                '</div>'
            ).format(svg, escaped)
        fallback_class = ' mermaid-fallback' if render_diagrams else ''
        return (
            '<div class="mermaid-block{}">'
            '<pre class="mermaid-source"><code class="language-mermaid">{}</code></pre>'
            '</div>'
        ).format(fallback_class, escaped)
    return render_fence

_INLINE_MATH = re.compile(r'<span class="arithmatex">\\\((.*?)\\\)</span>', re.S)
_BLOCK_MATH = re.compile(r'<div class="arithmatex">\\\[(.*?)\\\]</div>', re.S)


def _to_mathml(match, display):
    source = html.unescape(match.group(1)).strip()
    try:
        return latex_to_mathml(source, display=display)
    except Exception:
        return match.group(0)


def render(text, render_diagrams=False):
    configs = dict(EXTENSION_CONFIGS)
    configs['pymdownx.superfences'] = {
        'custom_fences': [{
            'name': 'mermaid',
            'class': 'mermaid',
            'format': _mermaid_format(render_diagrams),
        }],
    }
    rendered = markdown.markdown(text, extensions=EXTENSIONS, extension_configs=configs)
    rendered = _INLINE_MATH.sub(lambda match: _to_mathml(match, 'inline'), rendered)
    return _BLOCK_MATH.sub(lambda match: _to_mathml(match, 'block'), rendered)
