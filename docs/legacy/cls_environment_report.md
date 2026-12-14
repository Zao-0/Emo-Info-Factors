# CLS environment audit — 2026-09-15

- Windows 11 build 26200; PowerShell.
- Python 3.14.6: C:/Users/mika_/miniconda3/python.exe.
- Available: requests, httpx, pandas, sqlite3.
- Missing, optional for a minimal probe: aiohttp, pyarrow, duckdb, tenacity.
- No packages installed for this task.
- Chrome 152.0.7977.83 and Edge 153.0.4234.32 detected.
- HTTP_PROXY/HTTPS_PROXY/ALL_PROXY environment variables absent, but system proxy
  configuration has http/https/ftp entries. Addresses and credentials are not recorded.
- Company network and VPN requirements: not established.
- GET https://www.cls.cn/telegraph returned HTTP 200 and 17889 bytes without supplying
  account credentials. This proves HTML reachability, not the news API or login requirements.
- CUA browser inventory failed with `nodeRepl.fetch request failed`.
- BrowserAct and uv commands are absent. No installation attempted.
- GET of the telegraph JavaScript asset on wwwjs.cls.cn timed out during TLS setup
  through the configured proxy. Certificate verification was not disabled.

Live Network inspection, API cookie requirements and current account state remain unverified.
