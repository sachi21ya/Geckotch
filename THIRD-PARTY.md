# Third-party licences

Geckotch itself is licensed under the Apache License 2.0 (Apache-2.0, see `LICENSE`). This lists what `uv sync --no-dev` (the install step of the README) puts in on Windows for running Geckotch (the packages in `uv.lock` without the development group), with the licence each package declares in its metadata. All are permissive; none is copyleft.

The Godot add-on (`godot_addon/`) is Geckotch's own code and contains no third-party code. Godot itself (MIT) is not included: you use your own.

| Package | Version | Licence |
| --- | --- | --- |
| annotated-doc | 0.0.5 | MIT |
| annotated-types | 0.8.0 | MIT |
| anthropic | 2.8.0 | Apache-2.0 |
| anyio | 4.16.0 | MIT |
| attrs | 26.1.0 | MIT |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.0 | BSD-3-Clause |
| colorama | 0.4.6 | BSD (classifier) |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause |
| docstring-parser | 0.18.0 | MIT |
| greenlet | 3.5.6 | MIT AND PSF-2.0 |
| h11 | 0.16.0 | MIT |
| httpcore2 | 2.16.0 | BSD-3-Clause |
| httpx2 | 2.16.0 | BSD-3-Clause |
| idna | 3.20 | BSD-3-Clause |
| jinja2 | 3.1.6 | BSD (classifier; BSD-3-Clause upstream) |
| jiter | 0.19.0 | MIT |
| jsonschema | 4.26.0 | MIT |
| jsonschema-specifications | 2025.9.1 | MIT |
| markdown-it-py | 4.2.0 | MIT |
| markupsafe | 3.0.4 | BSD-3-Clause |
| mcp | 2.3.0 | MIT |
| mcp-types | 2.3.0 | MIT |
| mdurl | 0.1.2 | MIT |
| opentelemetry-api | 1.45.2 | Apache-2.0 |
| playwright | 1.64.0 | Apache-2.0 (the browsers are not downloaded unless you run `playwright install`) |
| pycparser | 3.12 | BSD-3-Clause |
| pydantic | 2.14.1 | MIT |
| pydantic-core | 2.50.1 | MIT |
| pyee | 14.0.0 | MIT |
| pygments | 2.21.0 | BSD-2-Clause |
| pyjwt | 2.15.1 | MIT |
| python-multipart | 0.0.33 | Apache-2.0 |
| pywin32 | 312 | PSF |
| referencing | 0.37.0 | MIT |
| rich | 15.0.0 | MIT |
| rpds-py | 2026.9.1 | MIT |
| ruamel-yaml | 0.19.1 | MIT |
| shellingham | 1.5.4 | ISC |
| sniffio | 1.3.1 | MIT OR Apache-2.0 |
| sse-starlette | 3.7.0 | BSD-3-Clause |
| starlette | 1.10.0 | BSD-3-Clause |
| truststore | 0.10.5 | MIT |
| typer | 0.27.3 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.4 | MIT |
| uvicorn | 0.54.0 | BSD-3-Clause |

`httpx2-jsfetch` 1.0 is in `uv.lock` for other platforms and is not installed on Windows.
