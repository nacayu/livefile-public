"""Lint Mermaid fences before publishing Markdown to Livefile.

The rules follow what the reader does: the server renders every fence with
mermaid-cli, falls back to the raw source when rendering fails, and shows the
SVG at ``mermaid_diagrams.SVG_SIZE_SCALE`` times its viewBox inside a 1024px
column. A wider image is scaled down to fit; the budget already accepts that.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence, TextIO, Tuple

import mermaid_diagrams

# Node centres closer than this belong to the same row or column: a one-line node
# sits about 10px off the centre line of its two-line neighbours.
GRID_TOLERANCE_PX = 40.0
# mermaid-cli draws every node 152px wide with a 40px gap between columns and
# gives an edge label a rank of its own: a four-column chain is 744px of viewBox
# and one short label adds about 68px. 812px is 1218px on the page, shown at 84%.
MAX_WIDTH_PX = 1218
# Three rows of two-line nodes are 248px of viewBox (372px on the page).
MAX_HEIGHT_PX = 450


def _env_int(name: str, default: int) -> int:
    """Return an integer override from the environment, or the built-in default."""
    try:
        return int(os.environ[name]) if os.environ.get(name) else default
    except ValueError:
        return default


# Flowchart-only grid budget. Override per run with --max-columns / --max-rows or
# LIVEFILE_MERMAID_MAX_COLUMNS / LIVEFILE_MERMAID_MAX_ROWS.
MAX_COLUMNS = _env_int('LIVEFILE_MERMAID_MAX_COLUMNS', 4)
MAX_ROWS = _env_int('LIVEFILE_MERMAID_MAX_ROWS', 3)
# Label budgets in visual columns; one CJK character counts as two. Measured with
# mermaid-cli 12.2.0: a node is 152px wide, eight CJK characters fit on one line,
# the ninth wraps, and every extra line adds 21px of height.
EDGE_LABEL_WIDTH = 8
NODE_LABEL_WIDTH = 16
NODE_LABEL_LINES = 2
HORIZONTAL = 'LR'

KIND_FLOWCHART = 'flowchart'
KIND_SEQUENCE = 'sequenceDiagram'
KIND_OTHER = 'other'

# Every diagram type mermaid-cli 12.2.0 renders. The reader renders all of them;
# the lint only applies flowchart-specific rules (orientation, label budget,
# column/row grid) to flowcharts and checks the on-page size for everything else.
KIND_PATTERNS: Tuple[Tuple[str, 're.Pattern[str]'], ...] = (
    ('sequenceDiagram', re.compile(r'(?m)^\s*sequenceDiagram\b')),
    ('classDiagram', re.compile(r'(?m)^\s*classDiagram\b')),
    ('stateDiagram', re.compile(r'(?m)^\s*stateDiagram(?:-v2)?\b')),
    ('erDiagram', re.compile(r'(?m)^\s*erDiagram\b')),
    ('journey', re.compile(r'(?m)^\s*journey\b')),
    ('gantt', re.compile(r'(?m)^\s*gantt\b')),
    ('pie', re.compile(r'(?m)^\s*pie\b')),
    ('quadrantChart', re.compile(r'(?m)^\s*quadrantChart\b')),
    ('requirementDiagram', re.compile(r'(?m)^\s*requirementDiagram\b')),
    ('gitGraph', re.compile(r'(?m)^\s*gitGraph\b')),
    ('C4', re.compile(r'(?m)^\s*C4(?:Context|Container|Component|Dynamic|Deployment)\b')),
    ('mindmap', re.compile(r'(?m)^\s*mindmap\b')),
    ('timeline', re.compile(r'(?m)^\s*timeline\b')),
    ('zenuml', re.compile(r'(?m)^\s*zenuml\b')),
    ('sankey', re.compile(r'(?m)^\s*sankey-beta\b')),
    ('xychart', re.compile(r'(?m)^\s*xychart-beta\b')),
    ('block', re.compile(r'(?m)^\s*block-beta\b')),
    ('packet', re.compile(r'(?m)^\s*packet-beta\b')),
    ('kanban', re.compile(r'(?m)^\s*kanban\b')),
    ('architecture', re.compile(r'(?m)^\s*architecture-beta\b')),
)

FENCE_PATTERN = re.compile(
    r'(?ms)^(?P<indent>[ \t]*)```mermaid[ \t]*\n(?P<source>.*?)^(?P=indent)```[ \t]*$')
CONFIG_FRONTMATTER_PATTERN = re.compile(r'\A---\n.*?\n---\n', re.S)
DIRECTIVE_PATTERN = re.compile(r'%%\{[^\n]*?\}%%')
FLOWCHART_PATTERN = re.compile(r'(?m)^\s*(?:flowchart|graph)\s+([A-Z]{2})\b')
EDGE_LINE_PATTERN = re.compile(r'(?:--|==|-\.)')
EDGE_LABEL_PATTERN = re.compile(r'\|([^|\n]*)\|')
QUOTED_LABEL_PATTERN = re.compile(r'"([^"\n]*)"')
LINE_BREAK_PATTERN = re.compile(r'<br\s*/?>', re.I)
# Arrows that do not exist in a flowchart; the render result stays authoritative.
SYNTAX_HINTS: Sequence[Tuple[str, str]] = (
    (r'<--(?!>)', 'A <-- B and A <--|x| B are not arrows; write A --> B, A -->|x| B or A --- B'),
    (r'\s->\s', 'A -> B is not an arrow in a flowchart; write A --> B'),
)
VIEWBOX_PATTERN = re.compile(r'viewBox="[\d.eE+\- ]+ ([\d.eE+\-]+) ([\d.eE+\-]+)"')
NODE_TRANSFORM_PATTERN = re.compile(
    r'<g[^>]*class="[^"]*\bnode\b[^"]*"[^>]*transform="translate\(([\d.\-]+),\s*([\d.\-]+)\)"')
MARKDOWN_SUFFIXES = ('.md', '.markdown')


@dataclass(frozen=True)
class Finding:
    """One rule outcome for one diagram."""

    code: str
    message: str
    error: bool = False


@dataclass
class Block:
    """One Mermaid fence with everything the lint learned about it."""

    path: str
    line: int
    source: str
    kind: str = KIND_OTHER
    orientation: str = ''
    viewbox: Optional[Tuple[int, int]] = None
    size: Optional[Tuple[int, int]] = None
    grid: Optional[Tuple[int, int]] = None
    findings: List[Finding] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        """Return whether any finding is an error."""
        return any(finding.error for finding in self.findings)


def visual_width(text: str) -> int:
    """Return the width of one label in columns, counting a CJK character as two."""
    return sum(2 if ord(char) > 0x2E7F else 1 for char in text)


def fences(text: str) -> List[Tuple[int, str]]:
    """Return the 1-based opening line and the source of every Mermaid fence."""
    return [
        (text.count('\n', 0, match.start()) + 1, match.group('source'))
        for match in FENCE_PATTERN.finditer(text)
    ]


def classify(source: str) -> Tuple[str, str]:
    """Return the diagram kind and, for a flowchart, its orientation."""
    body = DIRECTIVE_PATTERN.sub('', CONFIG_FRONTMATTER_PATTERN.sub('', source.strip(), count=1))
    flowchart = FLOWCHART_PATTERN.search(body)
    if flowchart:
        return KIND_FLOWCHART, flowchart.group(1)
    for kind, pattern in KIND_PATTERNS:
        if pattern.search(body):
            return kind, ''
    return KIND_OTHER, ''


def syntax_hints(source: str) -> List[str]:
    """Return the known syntax mistakes present in one diagram."""
    return [hint for pattern, hint in SYNTAX_HINTS if re.search(pattern, source)]


def unquote(text: str) -> str:
    """Return the label text without a matching pair of double quotes."""
    return text[1:-1].strip() if len(text) > 1 and text[0] == text[-1] == '"' else text


def label_findings(source: str) -> List[Finding]:
    """Warn about the edge and node labels of a flowchart that make it wide or tall."""
    findings: List[Finding] = []
    edge_lines = '\n'.join(line for line in source.splitlines() if EDGE_LINE_PATTERN.search(line))
    edge_labels = [unquote(raw.strip()) for raw in EDGE_LABEL_PATTERN.findall(edge_lines)]
    long_edges = [text for text in edge_labels if visual_width(text) > EDGE_LABEL_WIDTH]
    if long_edges:
        findings.append(Finding(
            'EDGE_LABEL', f'{len(long_edges)} of {len(edge_labels)} edge labels over '
                          f'{EDGE_LABEL_WIDTH} columns (longest "{max(long_edges, key=visual_width)}")'))
    over_budget = 0
    longest = ''
    for label in QUOTED_LABEL_PATTERN.findall(EDGE_LABEL_PATTERN.sub('', source)):
        lines = [part.strip() for part in LINE_BREAK_PATTERN.split(label) if part.strip()]
        widest = max(lines, key=visual_width) if lines else ''
        if len(lines) > NODE_LABEL_LINES or visual_width(widest) > NODE_LABEL_WIDTH:
            over_budget += 1
            longest = max(longest, widest, key=visual_width)
    if over_budget:
        findings.append(Finding(
            'NODE_LABEL', f'{over_budget} node labels over {NODE_LABEL_LINES} lines x '
                          f'{NODE_LABEL_WIDTH} columns (longest line "{longest}")'))
    return findings


def _bands(values: Sequence[float], tolerance: float = GRID_TOLERANCE_PX) -> int:
    """Return how many rows or columns the node centres form, merging near-equal positions."""
    bands = 0
    previous: Optional[float] = None
    for value in sorted(values):
        if previous is None or value - previous > tolerance:
            bands += 1
        previous = value
    return bands


def svg_metrics(svg: str) -> Optional[Tuple[int, int, int, int]]:
    """Return viewBox width, height, columns and rows read from one rendered SVG."""
    box = VIEWBOX_PATTERN.search(svg)
    if box is None:
        return None
    points = [
        (float(x), float(y)) for x, y in NODE_TRANSFORM_PATTERN.findall(svg)]
    columns = _bands([x for x, _ in points])
    rows = _bands([y for _, y in points])
    return round(float(box.group(1))), round(float(box.group(2))), columns, rows


def render_source(source: str) -> Optional[str]:
    """Render one diagram with the server's renderer and return its SVG, or None."""
    sha = mermaid_diagrams.render(source)
    cached = mermaid_diagrams.cached_svg(sha) if sha else None
    try:
        return cached.read_text(encoding='utf-8') if cached else None
    except (OSError, UnicodeDecodeError):
        return None


def check_block(path: str, line: int, source: str, *, max_width: int, max_height: int,
                allow_vertical: bool, render: bool,
                max_columns: int = MAX_COLUMNS, max_rows: int = MAX_ROWS,
                renderer: Optional[Callable[[str], Optional[str]]] = None) -> Block:
    """Lint one fence: syntax hints, orientation, rendered size and label budgets."""
    resolve = renderer if renderer is not None else render_source
    block = Block(path=path, line=line, source=source)
    block.kind, block.orientation = classify(source)
    if block.kind == KIND_FLOWCHART and block.orientation != HORIZONTAL:
        block.findings.append(Finding(
            'ORIENTATION', f'{block.orientation} is vertical; use flowchart {HORIZONTAL}',
            error=not allow_vertical))
    elif block.kind == KIND_OTHER:
        block.findings.append(Finding(
            'UNKNOWN_KIND', 'unrecognised Mermaid diagram type; the renderer still tries it'))
    if not render:
        if block.kind == KIND_FLOWCHART:
            block.findings.extend(label_findings(source))
        block.findings.insert(0, Finding('STATIC_ONLY', 'not rendered; size and syntax unverified'))
        return block
    svg = resolve(source)
    if svg is None:
        hints = syntax_hints(source)
        message = 'rendering failed; Livefile shows the raw source'
        if hints:
            message += ' (possible cause: ' + '; '.join(hints) + ')'
        block.findings.insert(0, Finding('RENDER_FAILED', message, error=True))
        return block
    metrics = svg_metrics(svg)
    if metrics is None:
        block.findings.insert(0, Finding('RENDER_FAILED', 'rendered SVG has no viewBox', error=True))
        return block
    if block.kind == KIND_FLOWCHART:
        block.findings.extend(label_findings(source))
    box_width, box_height, columns, rows = metrics
    block.viewbox = (box_width, box_height)
    block.size = (round(box_width * mermaid_diagrams.SVG_SIZE_SCALE),
                  round(box_height * mermaid_diagrams.SVG_SIZE_SCALE))
    block.grid = (columns, rows)
    width, height = block.size
    is_flow = block.kind == KIND_FLOWCHART
    if width > max_width:
        detail = f'{max_width}px max, got {width}px'
        if is_flow and columns > max_columns:
            detail += f'; {columns} columns (max {max_columns})'
        advice = 'split the flow or drop edge labels' if is_flow else 'split the diagram or reduce participants'
        block.findings.append(Finding('TOO_WIDE', detail + '; ' + advice, error=True))
    if height > max_height:
        detail = f'{max_height}px max, got {height}px'
        if is_flow and rows > max_rows:
            detail += f'; {rows} rows (max {max_rows})'
        advice = 'use fewer rows or split the flow' if is_flow else 'split the diagram or shorten the sequence'
        block.findings.append(Finding('TOO_TALL', detail + '; ' + advice, error=True))
    return block


def markdown_files(paths: Sequence[str]) -> List[Path]:
    """Return every Markdown file under the given files or directories."""
    files: List[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            files.extend(sorted(item for item in path.rglob('*')
                                if item.is_file() and item.suffix.lower() in MARKDOWN_SUFFIXES))
        else:
            files.append(path)
    return files


def check_files(paths: Sequence[str], *, renderer: Optional[Callable[[str], Optional[str]]] = None,
                **options) -> List[Block]:
    """Lint every Mermaid fence in the given files; unreadable files become one block."""
    blocks: List[Block] = []
    for path in markdown_files(paths):
        try:
            text = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as exc:
            blocks.append(Block(path=str(path), line=0, source='', findings=[
                Finding('UNREADABLE', f'{type(exc).__name__}: {exc}', error=True)]))
            continue
        for line, source in fences(text):
            blocks.append(check_block(str(path), line, source, renderer=renderer, **options))
    return blocks


def display_path(path: str) -> str:
    """Return the path relative to the working directory when it lies inside it."""
    try:
        return str(Path(path).resolve().relative_to(Path.cwd()))
    except ValueError:
        return path


def format_block(block: Block) -> str:
    """Return one report line for one diagram."""
    location = f'{display_path(block.path)}:{block.line}' if block.line else display_path(block.path)
    if block.viewbox and block.size and block.grid:
        columns, rows = block.grid
        geometry = f'{block.viewbox[0]}x{block.viewbox[1]} -> {block.size[0]}x{block.size[1]}px, {columns}c x {rows}r'
    else:
        geometry = '-'
    kind = f'{block.kind} {block.orientation}'.strip()
    verdict = 'FAIL' if block.failed else ('warn' if block.findings else 'OK')
    detail = '; '.join(f'{finding.code}: {finding.message}' for finding in block.findings)
    return f'{verdict:4} {location}  {kind}  {geometry}' + (f'  {detail}' if detail else '')


def run(paths: Sequence[str], *, max_width: int = MAX_WIDTH_PX, max_height: int = MAX_HEIGHT_PX,
        max_columns: int = MAX_COLUMNS, max_rows: int = MAX_ROWS,
        allow_vertical: bool = False, render: bool = True, out: Optional[TextIO] = None,
        renderer: Optional[Callable[[str], Optional[str]]] = None) -> int:
    """Print one line per diagram plus a summary; return 1 when any diagram fails."""
    out = out if out is not None else sys.stdout
    if render and renderer is None and not mermaid_diagrams.available():
        print('error: mermaid-cli is not installed; Livefile falls back to the raw source '
              'of every diagram (install it under ~/.local/share/livefile/mermaid)', file=out)
        return 1
    blocks = check_files(paths, max_width=max_width, max_height=max_height,
                         max_columns=max_columns, max_rows=max_rows,
                         allow_vertical=allow_vertical, render=render, renderer=renderer)
    for block in blocks:
        print(format_block(block), file=out)
    failed = [block for block in blocks if block.failed]
    warned = [block for block in blocks if block.findings and not block.failed]
    print(f'{len(blocks)} diagram(s): {len(failed)} failed, {len(warned)} with warnings',
          file=out)
    if failed:
        print('rules: flowchart must be LR with at most %d columns and %d rows, edge labels '
              'within %d visual columns and node labels within %d lines x %d visual columns; '
              'every diagram type must fit %dx%d px on the page'
              % (max_columns, max_rows, EDGE_LABEL_WIDTH, NODE_LABEL_LINES,
                 NODE_LABEL_WIDTH, max_width, max_height), file=out)
    return 1 if failed else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse the command line and run the lint."""
    parser = argparse.ArgumentParser(description='Lint Mermaid fences with the Livefile renderer.')
    parser.add_argument('paths', nargs='+', help='Markdown files or directories')
    parser.add_argument('--max-width', type=int, default=MAX_WIDTH_PX,
                        help='largest allowed on-page width in px (default %(default)s)')
    parser.add_argument('--max-height', type=int, default=MAX_HEIGHT_PX,
                        help='largest allowed on-page height in px (default %(default)s)')
    parser.add_argument('--max-columns', type=int, default=MAX_COLUMNS,
                        help='largest allowed flowchart column count (default %(default)s)')
    parser.add_argument('--max-rows', type=int, default=MAX_ROWS,
                        help='largest allowed flowchart row count (default %(default)s)')
    parser.add_argument('--allow-vertical', action='store_true',
                        help='downgrade a vertical diagram from an error to a warning')
    parser.add_argument('--no-render', action='store_true',
                        help='run the static rules only; sizes are not verified')
    args = parser.parse_args(argv)
    return run(args.paths, max_width=args.max_width, max_height=args.max_height,
               max_columns=args.max_columns, max_rows=args.max_rows,
               allow_vertical=args.allow_vertical, render=not args.no_render)


if __name__ == '__main__':
    sys.exit(main())
