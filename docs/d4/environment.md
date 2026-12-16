# Execution environment and incident review

Times in this note use Istanbul time (UTC+03) on 15 December 2026. Runner timestamps use UTC.

## Earlier Docker incident

The Docker Desktop backend log recorded a WSL bootstrap exit with status 1 and DockerDesktop/Wsl/ExecError at 17:59:51. The build history listener reported EOF. At 18:00:09 the backend attempted to terminate the docker-desktop distribution. The WSL version probe timed out at 18:00:19 while WSL reported that an upgrade was finishing. These events support a WSL interruption. They do not prove what initiated it.

The earlier regression started at 17:57:47, lasted 59.444 seconds and logged successful teardown. The following checks finished before the interruption, at approximately 17:58:56. A fresh replay after recovery also passed. The disposable database had already been removed. No retained per-query PostgreSQL log from that container was available. There is no evidence that the interruption invalidated a recorded result. No historical measurement enters this report.

## Current controls

Docker Desktop initially had no active engine pipe. Once started, the Linux engine reported Docker 29.10.1 and Compose 5.8.1 on WSL 2. The runner rejects remote Docker contexts, allocates a unique project, checks for conflicting resources, binds PostgreSQL to a random loopback port and checks the effective binding. Each database uses a memory-backed data directory and the pinned pgvector image from compose.yaml. Only the assigned project is taken down. No existing volume is removed.

The runner constructs a restricted child environment. It provides generated credentials, suppresses Compose dotenv loading and omits external database and provider settings. Live extraction and tracing are disabled. Each database-backed phase records the PostgreSQL and vector versions, zero initial users and four checks for migration 007 in its log. A nonzero install or missing dashboard object aborts the phase. The four true flags correspond to embedding_states, start_edit, retry_embedding and report_activity.

The baseline uses the original application tree at 23f5f69 with the isolated test launcher and the Compose-project selector in tests/test_database.py. The failing defect reproduction adds the focused test module. The post-correction logs identify the tested commit and clean application and test paths.
