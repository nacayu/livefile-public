"""Turn a cached Mermaid SVG into a safe, uniquely scoped inline SVG.

Mermaid-cli output is untrusted: the diagram source comes from the Markdown the
author wrote. This module parses the cached SVG as XML (never with an HTML
parser, which lower-cases ``viewBox`` / ``foreignObject`` / ``clipPath`` and
would break rendering), reduces it to an allow-listed element and attribute set,
drops scripts, event handlers, external references, dangerous URL schemes and
SMIL animation elements, and prefixes every id so two diagrams on one page
cannot collide through ids, ``url(#id)`` references or CSS.

The processed SVG keeps its ``viewBox``, ``role="img"`` and an ``aria-label`` so
it stays one accessible image. Diagram text lives in ``text``/``tspan`` or in a
``foreignObject`` with XHTML children, and stays selectable in the DOM. A
``<title>`` is folded into ``aria-label`` and removed so it does not add a
duplicate line to the reader's selectable text.
"""

from __future__ import annotations

import re
from xml.dom import minidom
from xml.dom.minidom import Node

import tinycss2

MAX_SVG_BYTES = 8 * 1024 * 1024

SVG_NS = 'http://www.w3.org/2000/svg'
XHTML_NS = 'http://www.w3.org/1999/xhtml'

# Elements removed together with their whole subtree. The reader is static, so
# SMIL animation elements are dropped instead of kept with their timing
# references; that removes a whole class of id-reference rewriting for no loss.
DROP_SUBTREE = {
    'script', 'iframe', 'object', 'embed', 'audio', 'video', 'canvas',
    'image', 'feimage', 'math', 'link', 'meta', 'base', 'form', 'input',
    'textarea', 'button', 'select', 'frame', 'frameset', 'applet', 'template',
    'noscript', 'title',
    'animate', 'animatemotion', 'animatetransform', 'set', 'mpath',
}

SVG_ELEMENTS = {
    'svg', 'g', 'defs', 'symbol', 'marker', 'a', 'path', 'rect', 'circle',
    'ellipse', 'line', 'polyline', 'polygon', 'text', 'tspan', 'textpath',
    'use', 'foreignobject', 'filter', 'fedropshadow', 'fegaussianblur',
    'feoffset', 'feblend', 'fecolormatrix', 'fecomposite', 'feflood',
    'femerge', 'femergenode', 'femorphology', 'fetile', 'feturbulence',
    'fedisplacementmap', 'fecomponenttransfer', 'fefunca', 'fefuncr',
    'fefuncg', 'fefuncb', 'lineargradient', 'radialgradient', 'stop',
    'pattern', 'clippath', 'mask', 'desc', 'style',
}

XHTML_ELEMENTS = {
    'div', 'span', 'p', 'br', 'strong', 'em', 'b', 'i', 'u', 's', 'code', 'pre',
    'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th',
    'caption', 'sub', 'sup', 'small', 'big', 'section', 'article', 'aside',
    'figure', 'figcaption', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote',
    'hr', 'label', 'dl', 'dt', 'dd', 'tt', 'kbd', 'samp', 'var', 'abbr', 'cite',
}

SVG_ATTRS = {
    'id', 'class', 'style', 'transform', 'transform-origin', 'viewbox', 'width',
    'height', 'x', 'y', 'x1', 'y1', 'x2', 'y2', 'cx', 'cy', 'r', 'rx', 'ry',
    'd', 'points', 'fill', 'fill-rule', 'fill-opacity', 'clip-rule',
    'clip-path', 'stroke', 'stroke-width', 'stroke-dasharray',
    'stroke-dashoffset', 'stroke-linecap', 'stroke-linejoin', 'stroke-opacity',
    'stroke-miterlimit', 'opacity', 'font-family', 'font-size', 'font-weight',
    'font-style', 'text-anchor', 'dominant-baseline', 'alignment-baseline',
    'marker-start', 'marker-mid', 'marker-end', 'markerwidth', 'markerheight',
    'markerunits', 'orient', 'refx', 'refy', 'filter', 'mask', 'flood-color',
    'flood-opacity', 'stddeviation', 'dx', 'dy', 'role', 'name', 'title',
    'preserveaspectratio', 'overflow', 'color', 'xml:space', 'href',
    'aria-label', 'aria-labelledby', 'aria-describedby', 'aria-roledescription',
}

XHTML_ATTRS = {
    'id', 'class', 'style', 'xmlns', 'width', 'height', 'align', 'title', 'dir',
    'lang', 'colspan', 'rowspan', 'role', 'valign',
}

# Attributes whose value may carry a local ``url(#id)`` reference.
URL_REFERENCE_ATTRS = {
    'fill', 'stroke', 'filter', 'mask', 'clip-path', 'cursor',
    'marker-start', 'marker-mid', 'marker-end', 'style',
}

_DANGER_SCHEME = re.compile(r'\b(?:javascript|vbscript|livescript|mocha)\s*:', re.I)
_DATA_URL = re.compile(r'\bdata\s*:', re.I)
_CSS_COMMENT = re.compile(r'/\*.*?\*/', re.S)
_VIEWBOX = re.compile(
    r'^\s*([\d.eE+-]+)[\s,]+([\d.eE+-]+)[\s,]+([\d.eE+-]+)[\s,]+([\d.eE+-]+)\s*$')
_SCOPE = re.compile(r'^[A-Za-z_][A-Za-z0-9_-]*$')
_STYLE_BLOCK = re.compile(r'(<style\b[^>]*>)(.*?)(</style\s*>)', re.S)


class _Abort(Exception):
    """Internal signal: the SVG cannot be made safe; fall back to the source."""


def _local(node) -> str:
    return (getattr(node, 'localName', None) or node.nodeName).lower()


def _attr_local(attr) -> str:
    return (attr.localName or attr.name).lower()


def _external_url_target(target: str) -> bool:
    """Return whether a url() argument points outside the document."""
    text = target.strip().strip('\'"').strip()
    # tinycss2 keeps comments literally inside an unquoted url token. They are
    # not meaningful there, so remove them before deciding.
    text = _CSS_COMMENT.sub('', text).strip()
    return bool(text) and not text.startswith('#')


def _tokens_have_external_url(tokens) -> bool:
    """Walk CSS component values looking for a non-fragment url().

    Comments are not stripped from the raw text: a comment-looking sequence can
    live inside a quoted string (``content: "/*" url(...) "*/"``). Tokenising
    first keeps strings intact, while the extra ``ident url`` + ``() block``
    check catches ``url/**/(https://...)``, whose comment makes the tokenizer
    emit the two halves separately.
    """
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token.type == 'url':
            if _external_url_target(token.value):
                return True
        elif token.type == 'function':
            if token.lower_name == 'url':
                if _external_url_target(tinycss2.serialize(token.arguments)):
                    return True
            elif _tokens_have_external_url(token.arguments):
                return True
        elif token.type in ('() block', '[] block', '{} block'):
            if (token.type == '() block' and index > 0
                    and tokens[index - 1].type == 'ident'
                    and tokens[index - 1].lower_value == 'url'):
                if _external_url_target(tinycss2.serialize(token.content)):
                    return True
            if _tokens_have_external_url(token.content):
                return True
        index += 1
    return False


def _has_external_url(value: str) -> bool:
    """Return whether a CSS value contains a non-fragment ``url()``.

    Covers comment-separated (``url/**/(...``, ``url(/**/...)``), whitespace and
    CSS-escaped forms. A fragment target (``url(#id)``) is local and allowed.
    """
    lowered = value.lower()
    if 'url' not in lowered and '\\' not in value and '/*' not in value:
        return False
    try:
        tokens = tinycss2.parse_component_value_list(value, skip_comments=True)
    except Exception:
        # An unparseable value cannot be proven safe.
        return True
    return _tokens_have_external_url(tokens)


def _looks_dangerous(value: str) -> bool:
    """Return whether a value carries a dangerous URL or script scheme."""
    text = value.strip()
    if _DANGER_SCHEME.search(text):
        return True
    if _DATA_URL.search(text):
        return True
    if _has_external_url(text):
        return True
    if 'expression(' in text.lower():
        return True
    return False


def _theme_color(name, value):
    color = value.strip()
    normalized = color.lower()
    if normalized == '#28253d':
        return 'var(--diagram-text, {})'.format(color)
    if normalized in ('#000', '#000000'):
        return 'var(--diagram-line, {})'.format(color)
    if name in ('fill', 'background-color'):
        if normalized in ('#fff', '#ffffff', '#f9f9fb'):
            return 'var(--diagram-node-fill, {})'.format(color)
        if normalized in ('hsl(-120, 0%, 80%)', 'rgba(204, 204, 204, 0.5)'):
            return 'var(--diagram-label-bg, {})'.format(color)
    if name == 'stroke' and normalized == '#bdbccc':
        return 'var(--diagram-line, {})'.format(color)
    return value


def _element_allowed(ns, local) -> bool:
    if ns == SVG_NS:
        return local in SVG_ELEMENTS
    if ns == XHTML_NS:
        return local in XHTML_ELEMENTS
    return False


def _attr_allowed(ns, name, local) -> bool:
    if local.startswith('data-') or local.startswith('aria-'):
        return True
    if name.startswith('xmlns') or name.startswith('xml:'):
        return True
    if ns == XHTML_NS:
        return local in XHTML_ATTRS
    return local in SVG_ATTRS


def _remove(node) -> None:
    if node.parentNode is not None:
        node.parentNode.removeChild(node)


def _unwrap(node) -> None:
    parent = node.parentNode
    if parent is None:
        return
    for child in list(node.childNodes):
        parent.insertBefore(child, node)
    parent.removeChild(node)


def _sanitize_inline_style(value: str):
    """Return a cleaned ``style`` value, or None when nothing safe remains."""
    try:
        declarations = tinycss2.parse_declaration_list(
            value, skip_comments=True, skip_whitespace=True)
    except Exception:
        return None
    parts = []
    for declaration in declarations:
        if declaration.type != 'declaration':
            continue
        name = declaration.lower_name
        if name in ('behavior', '-moz-binding'):
            continue
        serialized = tinycss2.serialize(declaration.value).strip()
        if not serialized or _looks_dangerous(serialized):
            continue
        parts.append('{}:{}{}'.format(
            name, _theme_color(name, serialized), ' !important' if declaration.important else ''))
    if not parts:
        return None
    return ';'.join(parts)


def _clean_element(node) -> None:
    """Recursively sanitise one element: drop, unwrap or filter attributes."""
    for child in list(node.childNodes):
        if child.nodeType in (Node.COMMENT_NODE, Node.PROCESSING_INSTRUCTION_NODE):
            node.removeChild(child)
            continue
        if child.nodeType == Node.CDATA_SECTION_NODE:
            node.replaceChild(node.ownerDocument.createTextNode(child.data), child)
            continue
        if child.nodeType == Node.ELEMENT_NODE:
            _clean_element(child)

    local = _local(node)
    if local in DROP_SUBTREE:
        _remove(node)
        return
    if not _element_allowed(node.namespaceURI, local):
        if node.namespaceURI == XHTML_NS:
            # Keep the text inside an unknown inline XHTML wrapper.
            _unwrap(node)
        else:
            _remove(node)
        return

    for attr in list(node.attributes.values()):
        name = attr.name
        low = name.lower()
        if low.startswith('on'):
            node.removeAttribute(name)
            continue
        local_attr = _attr_local(attr)
        if not _attr_allowed(node.namespaceURI, low, local_attr):
            node.removeAttribute(name)
            continue
        value = attr.value
        if local_attr == 'href':
            if not value.strip().startswith('#'):
                node.removeAttribute(name)
            continue
        if local_attr == 'style':
            cleaned = _sanitize_inline_style(value)
            if cleaned is None:
                node.removeAttribute(name)
            else:
                attr.value = cleaned
            continue
        if _looks_dangerous(value):
            node.removeAttribute(name)
            continue
        attr.value = _theme_color(local_attr, value)


def _all_elements(root):
    yield root
    stack = list(root.childNodes)
    while stack:
        node = stack.pop()
        if node.nodeType == Node.ELEMENT_NODE:
            yield node
            stack.extend(node.childNodes)


def _root_title_text(root):
    """Return the first ``<title>`` text, preferring a direct child."""
    direct = [child for child in root.childNodes
              if child.nodeType == Node.ELEMENT_NODE and _local(child) == 'title']
    candidates = direct + [element for element in _all_elements(root)
                           if element is not root and _local(element) == 'title']
    for element in candidates:
        text = ''.join(child.data for child in element.childNodes
                       if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)).strip()
        if text:
            return text
    return None


def _unique_name(scope: str, old: str, used: set) -> str:
    base = re.sub(r'[^A-Za-z0-9_-]', '-', old).strip('-') or 'id'
    candidate = '{}-{}'.format(scope, base)
    index = 2
    while candidate in used:
        candidate = '{}-{}-{}'.format(scope, base, index)
        index += 1
    used.add(candidate)
    return candidate


def _collect_ids(root):
    ids = []
    for element in _all_elements(root):
        if element.hasAttribute('id'):
            old = element.getAttribute('id').strip()
            if old and old not in ids:
                ids.append(old)
    return ids


def _id_hash_re(ids):
    if not ids:
        return None
    alternate = '|'.join(re.escape(item) for item in sorted(ids, key=len, reverse=True))
    return re.compile(r'#(%s)(?![-\w])' % alternate)


def _url_hash_re(ids):
    if not ids:
        return None
    alternate = '|'.join(re.escape(item) for item in sorted(ids, key=len, reverse=True))
    return re.compile(r'url\(\s*([\'"]?)#(%s)\1\s*\)' % alternate)


def _rewrite_references(root, id_map, url_hash_refs) -> None:
    for element in _all_elements(root):
        for attr in list(element.attributes.values()):
            local = _attr_local(attr)
            value = attr.value
            if local == 'id':
                if value.strip() in id_map:
                    attr.value = id_map[value.strip()]
                continue
            if local == 'href':
                token = value.strip()
                if token.startswith('#') and token[1:] in id_map:
                    attr.value = '#' + id_map[token[1:]]
                continue
            if local in ('aria-labelledby', 'aria-describedby'):
                attr.value = ' '.join(
                    id_map.get(token, token) for token in value.split())
                continue
            if local in URL_REFERENCE_ATTRS and url_hash_refs is not None:
                attr.value = url_hash_refs.sub(
                    lambda match: 'url(#{})'.format(id_map[match.group(2)]), value)


def _split_on_commas(tokens):
    parts, current = [], []
    for token in tokens:
        if token.type == 'literal' and token.value == ',':
            parts.append(current)
            current = []
        else:
            current.append(token)
    parts.append(current)
    return parts


def _keyframe_name(prelude):
    for token in prelude:
        if token.type == 'ident':
            return token.value
    return None


def _serialize_declarations(tokens, keyframes, url_hash_refs, id_map):
    try:
        declarations = tinycss2.parse_declaration_list(
            tokens, skip_comments=True, skip_whitespace=True)
    except Exception:
        return None
    parts = []
    for declaration in declarations:
        if declaration.type != 'declaration':
            continue
        name = declaration.lower_name
        if name in ('behavior', '-moz-binding'):
            continue
        value = tinycss2.serialize(declaration.value).strip()
        if not value:
            continue
        if name in ('animation', 'animation-name'):
            for old, new in keyframes.items():
                value = re.sub(r'(?<![\w-])' + re.escape(old) + r'(?![\w-])',
                               new, value)
        if url_hash_refs is not None:
            value = url_hash_refs.sub(
                lambda match: 'url(#{})'.format(id_map[match.group(2)]), value)
        if _looks_dangerous(value):
            continue
        parts.append('{}:{}{}'.format(
            name, _theme_color(name, value), ' !important' if declaration.important else ''))
    if not parts:
        return None
    return ';'.join(parts)


def _scope_selectors(prelude, root_id, id_hash_refs, id_map):
    selectors = []
    for part in _split_on_commas(prelude):
        text = tinycss2.serialize(part).strip()
        if not text:
            continue
        if id_hash_refs is not None:
            text = id_hash_refs.sub(
                lambda match: '#' + id_map[match.group(1)], text)
        if not re.search(r'#' + re.escape(root_id) + r'(?![\w-])', text):
            text = '#{} {}'.format(root_id, text)
        selectors.append(text)
    return ','.join(selectors)


def _serialize_keyframes(tokens, keyframes, url_hash_refs, id_map):
    try:
        rules = tinycss2.parse_rule_list(tokens, skip_comments=True, skip_whitespace=True)
    except Exception:
        return None
    parts = []
    for rule in rules:
        if rule.type != 'qualified-rule':
            continue
        selector = tinycss2.serialize(rule.prelude).strip()
        body = _serialize_declarations(rule.content, keyframes, url_hash_refs, id_map)
        if selector and body:
            parts.append('{} {{{}}}'.format(selector, body))
    if not parts:
        return None
    return ''.join(parts)


def _scope_css(css, root_id, id_hash_refs, url_hash_refs, id_map):
    """Return the diagram's CSS with every rule scoped, or None to drop it."""
    try:
        rules = tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True)
    except Exception:
        return None
    keyframes = {}
    for rule in rules:
        if rule.type == 'at-rule' and rule.at_keyword in ('keyframes', '-webkit-keyframes'):
            name = _keyframe_name(rule.prelude)
            if name:
                keyframes[name] = '{}-{}'.format(root_id, name)
    chunks = []
    for rule in rules:
        if rule.type == 'qualified-rule':
            selector = _scope_selectors(rule.prelude, root_id, id_hash_refs, id_map)
            body = _serialize_declarations(rule.content, keyframes, url_hash_refs, id_map)
            if selector and body:
                chunks.append('{} {{{}}}'.format(selector, body))
        elif rule.type == 'at-rule' and rule.at_keyword in ('keyframes', '-webkit-keyframes'):
            name = _keyframe_name(rule.prelude)
            if not name or name not in keyframes:
                continue
            body = _serialize_keyframes(rule.content, keyframes, url_hash_refs, id_map)
            if body:
                chunks.append('@keyframes {} {{{}}}'.format(keyframes[name], body))
        # Any other at-rule (@import, @media, @font-face, ...) is dropped.
    if not chunks:
        return None
    return ''.join(chunks)


def _rewrite_styles(root, root_id, id_hash_refs, url_hash_refs, id_map) -> None:
    for element in list(_all_elements(root)):
        if _local(element) != 'style':
            continue
        css = ''.join(child.data for child in element.childNodes
                      if child.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE))
        if '<' in css:
            # A literal ``<`` can only come from an XML entity such as
            # ``&lt;/style&gt;``. After the stylesheet is inlined as HTML raw
            # text it would close the <style> element, so refuse the diagram.
            raise _Abort()
        scoped = _scope_css(css, root_id, id_hash_refs, url_hash_refs, id_map)
        if not scoped:
            _remove(element)
            continue
        if '<' in scoped:
            # CSS escape sequences (\3c, \2f, ...) can decode back to markup in
            # identifiers that the serialiser interpolates. No real stylesheet
            # needs a literal '<', so refuse rather than risk a style escape.
            raise _Abort()
        for child in list(element.childNodes):
            element.removeChild(child)
        element.appendChild(element.ownerDocument.createTextNode(scoped))


def _apply_root(root, root_id, sha, label) -> None:
    existing = root.getAttribute('class') if root.hasAttribute('class') else ''
    classes = [name for name in existing.split() if name]
    if 'mermaid-diagram' not in classes:
        classes.insert(0, 'mermaid-diagram')
    root.setAttribute('class', ' '.join(classes))
    root.setAttribute('id', root_id)
    root.setAttribute('role', 'img')
    root.setAttribute('aria-label', label)
    # aria-labelledby would override aria-label in the accessible-name
    # computation; the root label is authoritative for the whole diagram.
    if root.hasAttribute('aria-labelledby'):
        root.removeAttribute('aria-labelledby')
    root.setAttribute('data-mermaid-sha', sha)
    if root.hasAttribute('style'):
        root.removeAttribute('style')
    box = _VIEWBOX.match(root.getAttribute('viewBox') or '')
    if box:
        root.setAttribute('width', str(max(1, int(round(float(box.group(3)))))))
        root.setAttribute('height', str(max(1, int(round(float(box.group(4)))))))
    else:
        for attr in ('width', 'height'):
            value = root.getAttribute(attr).strip().lower() if root.hasAttribute(attr) else ''
            if not value or value.endswith('%'):
                if root.hasAttribute(attr):
                    root.removeAttribute(attr)


def _decode_style_entities(value: str) -> str:
    """Undo the XML escaping that breaks raw-text CSS, but keep ``<`` escaped.

    ``<style>`` is raw text inside HTML: character references are not decoded
    there, so ``&quot;`` would reach the CSS parser literally. Decode the
    entities CSS needs (quotes, ``>`` child combinators, ampersands) and keep
    ``&lt;`` encoded, so no input can form a closing ``</style>`` tag.
    """
    value = value.replace('&quot;', '"').replace('&apos;', "'")
    value = value.replace('&gt;', '>')
    return value.replace('&amp;', '&')


def _unescape_style_text(output: str) -> str:
    """Put raw CSS back inside ``<style>`` without allowing a tag escape."""
    def replace(match):
        decoded = _decode_style_entities(match.group(2))
        if '<' in decoded:
            raise _Abort()
        return match.group(1) + decoded + match.group(3)
    return _STYLE_BLOCK.sub(replace, output)


def prepare_inline_svg(svg_text, scope, sha=None):
    """Return a safe, uniquely scoped inline SVG string, or None on failure.

    ``scope`` is the unique id prefix for this occurrence (for example
    ``mmd-<sha[:16]>-<n>``) and must be a valid XML name start. ``sha`` is
    written to ``data-mermaid-sha`` so the reader can still fetch the cached
    original. Any parse, size or safety failure returns None, which the caller
    turns into a source-code fallback.
    """
    if not isinstance(svg_text, str) or not svg_text.strip():
        return None
    if not scope or not _SCOPE.match(scope):
        return None
    if sha is None:
        sha = scope
    if len(svg_text.encode('utf-8', 'ignore')) > MAX_SVG_BYTES:
        return None
    if '<!DOCTYPE' in svg_text or '<!ENTITY' in svg_text:
        return None
    try:
        document = minidom.parseString(svg_text)
    except Exception:
        return None
    root = document.documentElement
    if root is None or _local(root) != 'svg' or root.namespaceURI not in (SVG_NS, None):
        return None
    try:
        label = _root_title_text(root) or 'Mermaid diagram'
        _clean_element(root)
        ids = _collect_ids(root)
        used = set()
        id_map = {old: _unique_name(scope, old, used) for old in ids}
        old_root_id = root.getAttribute('id').strip() if root.hasAttribute('id') else ''
        if old_root_id and old_root_id in id_map:
            root_id = id_map[old_root_id]
        else:
            root_id = scope
            root.setAttribute('id', root_id)
        id_hash_refs = _id_hash_re(ids)
        url_hash_refs = _url_hash_re(ids)
        _rewrite_references(root, id_map, url_hash_refs)
        _rewrite_styles(root, root_id, id_hash_refs, url_hash_refs, id_map)
        _apply_root(root, root_id, sha, label)
        output = document.documentElement.toxml()
        output = _unescape_style_text(output)
    except _Abort:
        return None
    except Exception:
        return None
    if not output.startswith('<svg'):
        return None
    if len(output.encode('utf-8', 'ignore')) > MAX_SVG_BYTES:
        return None
    return output
