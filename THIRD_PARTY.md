# Third-party components

Livefile vendors Waitress and declares the rest through `requirements.txt`.
Third-party code remains under its own license; the repository's internal-use
policy does not change those terms.

| Component | Version | License | Use | Source |
|---|---:|---|---|---|
| Waitress | 3.0.2 | ZPL 2.1 | Vendored WSGI server under `vendor/`; keep its `LICENSE.txt` | https://github.com/Pylons/waitress |
| Flask | 3.1.2 | BSD-3-Clause | Declared in `requirements.txt`; not vendored | https://github.com/pallets/flask |
| beautifulsoup4 | 4.14.3 | MIT | Declared in `requirements.txt`; not vendored | https://www.crummy.com/software/BeautifulSoup/ |
| Markdown | 3.7 | BSD-3-Clause | Declared in `requirements.txt`; not vendored | https://github.com/Python-Markdown/markdown |
| pymdown-extensions | 10.15 | MIT | Declared in `requirements.txt`; not vendored | https://github.com/facelessuser/pymdown-extensions |
| latex2mathml | 3.77.0 | MIT | Declared in `requirements.txt`; not vendored | https://github.com/roniemartinez/latex2mathml |
| @mermaid-js/mermaid-cli | 12.2.0 | MIT | External runtime install at `~/.local/share/livefile/mermaid`; not vendored | https://github.com/mermaid-js/mermaid-cli |
| Pygments | 2.19.2 | BSD-2-Clause | Declared in `requirements.txt`; not vendored | https://github.com/pygments/pygments |
| PyYAML | 6.0.4 | MIT | Declared in `requirements.txt`; not vendored | https://github.com/yaml/pyyaml |
| tinycss2 | 1.2.1 | BSD-3-Clause | Declared in `requirements.txt`; not vendored | https://github.com/Kozea/tinycss2 |

Install dependencies from `requirements.txt`; preserve the vendored Waitress
license notice when redistributing that component inside the organization.
