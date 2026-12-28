# Rendering and Reflection

## Livefile reader checks

The livefile reader changes the presentation surface. It may constrain the rendered canvas, impose reader-level typography, sanitize active HTML, or rewrite local resources. Do not assume which behavior applies: inspect the actual `/view` page, its iframe, and computed styles before choosing a fix. A local-file preview does not prove the `/view` page looks the same.

Before editing, confirm `documents.path` points to the source file and preserve its ID, alias, and comments. Follow the `livefile` skill's source-of-truth rules.

For a readable HTML/Markdown report:

- Open the actual LAN `/view/<alias>` in a browser at desktop (~1440×900) and narrow mobile (~390×844); add a tablet width when the layout has a breakpoint around it.
- Inspect screenshots and computed layout inside the reader iframe, using the iframe's actual visible height rather than the browser window height. Check heading wraps, top-section height, repeated summaries, cards, disclosure states, tables, figures, links, and horizontal overflow.
- Keep the opening viewport to a short title, one-line purpose, a few compact status chips, one brief evidence boundary, optional collapsed orientation/glossary, and the first useful section.
- Avoid stacking a long essay, multiple dense callouts, many open glossary cards, and a multi-card flow before the first core section. Avoid repeating the same process once as a rail and again as detailed cards unless the two views serve distinct reader tasks.
- Use native `<details><summary>` for optional background when scripts are stripped. Keep essential instructions visible.
- On small screens, wrap/scroll chips and navigation; use a two-column or one-column card grid; horizontally scroll wide tables. Do not shrink all body copy to make an overcrowded opening appear to fit.
- Do not assume component typography follows the body size: inspect computed styles for the actual hero, navigation, chips, cards, and section headings. A 15px body can coexist with unreadable 5px component text.
- Keep each source stylesheet readable and maintain one rule set per breakpoint. Do not append successive media-query overrides to a minified stylesheet. If a change does not appear in computed styles, stop and inspect the reader render/CSS sanitizer instead of stacking another override.
- Keep reader-default body text readable (about 14–16px desktop and 13–15px mobile). Never reduce the whole article to 6–9px to force the first viewport to fit. Use compact components only for short labels, collapse optional content, remove duplicated orientation, or restructure the viewport.
- Inspect the saved screenshot at original resolution after every final CSS change. DOM presence and `scrollWidth` equality do not prove text is visually legible or that important content appears soon enough.
- Verify after the final edit: local source SHA matches the live raw endpoint, `/render` and `/view` return 200, expected content is present, and comments remain under the same document ID. New comments must use the current source hash.

## Reflection record

After every livefile source edit, compare the defect, cause, fix, and verification to `learned-patterns.md`. Add a new pattern only if it helps future documents; otherwise note that existing guidance covered it. Reflect on content design, rendering, code/build behavior, and verification where relevant, but do not force an unrelated category into the record. A useful entry contains:

```text
Date and artifact type:
Relevant experience categories (content / design / implementation / verification):
Observed defect:
Reader and viewport:
Evidence for cause:
Source-level fix:
Verification:
Reusable lesson and scope:
```

Reflection does not authorize inspecting unrelated sessions, private files, or logs. Keep reader-service bugs separate from source-document fixes.
