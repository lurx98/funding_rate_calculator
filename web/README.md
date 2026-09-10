# Funding Lab frontend

The Python service serves these static files and the `/api` routes from the same origin. Open the service URL instead of opening `index.html` directly. See the repository README for Docker and local startup.

Chart.js and Lucide are bundled in `vendor/`; no Node build or external CDN is needed at runtime. Their embedded license notices are preserved.

The frontend sends simulation parameters to `POST /api/simulate`. Funding calculations and history pagination run on the server. Charts, date grouping, pagination, and CSV export use the returned settlement records.

Failed requests preserve the previous result with an explicit status message. Responses for settings changed during a request are discarded.
