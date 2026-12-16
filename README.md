# Lost on Campus

Lost on Campus is an AI-assisted lost-and-found web application for university campuses. Users can report lost items, while security staff register found items and review suggested matches. The system extracts structured details from descriptions and photos, uses semantic search to identify potential matches, and notifies users after security approval. Ownership is verified by security staff before an item is returned.

## Backend

See the [API guide](docs/api.md) for setup, role access, report revisions, photos, match decisions, notifications and verified returns. The [component contracts](docs/component_contracts.md) cover extraction, normalization, validation and approval. Run the [isolated integration suite](tests/run_integration.py) against a disposable PostgreSQL cluster.

## Frontend

See the [frontend guide](frontend/README.md) for running the campus and security dashboards locally on Windows or macOS and deploying them as a static site.

## Private hosting

See the [Ubuntu deployment guide](deployment/README.md) for private local photo storage, authentication and encrypted backups. The [separate dashboard demo](deployment/README.md#shared-dashboard-demo) runs on port 8081 with sample data, a role switcher and an optional temporary Cloudflare link.
