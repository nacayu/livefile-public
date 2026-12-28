# Livefile example

This file is a live source file. Editing it and refreshing the reader updates the page without republishing.

- Original Markdown stays in place.
- The reader renders it in memory.
- Comments are anchored to the source text.

Try publishing it:

```bash
./deploy/lf publish examples/hello.md \
  --alias demo/hello.html \
  --title 'Livefile Hello' \
  --project 'Demo' --category 'Examples'
```

The public URL comes from `~/.config/livefile/env`; use `./deploy/lf url demo/hello.html` instead of hardcoding an IP or port.
