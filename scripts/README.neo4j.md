# Neo4j Aura migration (VPS only)

This is the data-migration foundation for moving the **VPS** deployment from
PostgreSQL to Neo4j Aura. Local development stays on its existing database. Do
not start a local Neo4j server and do not commit Aura credentials.

## Graph shape

`scripts/neo4j_migrate.py` reads every table in PostgreSQL's `public` schema and
creates:

- one node labelled `Row` and `T_<table>` per row, for example
  `(:Row:T_django_app_wordbankitem)`;
- stable properties: `_key` (table plus encoded primary key), `_table`, `_pk`,
  and `_hash` (SHA-256 of the row's data properties);
- the original columns as properties. `NULL` values are omitted. Dates,
  datetimes, UUIDs, and binary values become ISO-8601/base64 strings.
  Datetimes are normalized to fixed-width UTC (`...000000Z`) so Cypher string
  ordering matches chronological ordering. JSON objects and arrays are stored
  as canonical JSON strings;
- one `(:Row)-[:FK {column, name}]->(:Row)` edge for each non-null foreign key.
  Composite primary keys are supported. All current foreign keys target a
  parent primary key; the script fails if that assumption stops being true.

This preserves every row and relationship and makes the import independently
verifiable. It is a migration representation, not a redesigned domain graph.

## Aura setup

1. Create a Neo4j AuraDB instance. AuraDB Free fits the current data volume, but
   choose the tier appropriate for production availability and support.
2. On the VPS, save the connection settings before touching production:

   ```bash
   umask 077
   ${EDITOR:-nano} ~/.config/easy-english/neo4j.env
   ```

   Required keys:

   ```dotenv
   NEO4J_URI=neo4j+s://<instance-id>.databases.neo4j.io
   NEO4J_USERNAME=neo4j
   NEO4J_DATABASE=neo4j
   NEO4J_PASSWORD=<instance password>
   ```

   Keep the file mode `600`. Do not paste the password into chat, tickets, or a
   repository. The Aura instance accepts connections from the VPS; its URI and
   password must never be placed in mobile/admin client bundles.

   Keep only shell-safe `NEO4J_*` lines in this file. The connection snippet
   downloaded from Aura can include `AURA_INSTANCENAME=... instance` with an
   unquoted space, which makes bash `source` stop before exporting the Neo4j
   variables. Those informational `AURA_*` lines are not needed.

3. Aura Free has one database. Run the first import only while the app is still
   serving from PostgreSQL and confirm that the target is empty before using
   `--allow-replace`. `--allow-replace` deletes every `Row` node and `FK` edge
   (only in the selected `NEO4J_DATABASE`) before importing.

## Run the import

The migration must run where both the authoritative PostgreSQL database and the
internet are reachable, normally the VPS. Use the live Django `DB_*` settings
and the Aura settings together. Do not echo the environment files.

```bash
cd /home/admin/projects/current/django_backend
set -a
. ~/.config/easy-english/django.env
. ~/.config/easy-english/neo4j.env
set +a

# 1. Validate the export without opening a Neo4j connection.
.venv/bin/python scripts/neo4j_migrate.py --dry-run \
  --output /tmp/easy-neo4j-export

# 2. Import into an empty Aura database.
.venv/bin/python scripts/neo4j_migrate.py --apply --allow-replace

# 3. Compare keys, every row hash, and every FK edge.
.venv/bin/python scripts/neo4j_migrate.py --verify
```

`--verify` must print `RESULT PASS`. A passing run checks all imported tables,
all row contents, and all foreign-key edges. Import is idempotent when rerun
without `--allow-replace`; stale rows are not removed by an upsert, so
`--verify` will report extras if data was deleted at the source.

`_hash` is import-verification metadata. Runtime writes from the new
Django/Go data paths omit or remove it, so run `--verify` against the snapshot
being cut over, before applications start writing to Aura. It is not a live
source-to-target consistency check after cutover.

For a subset during development, pass `--tables table_a,table_b`. Foreign-key
edges are only created when both ends are in the selected tables.

## Cutover gates

The import alone does not move the application. Before switching public
traffic:

1. Both Django and Go must read and write Aura through their new data-access
   paths. PostgreSQL-backed models in Django cannot run on a Neo4j connection.
2. Authentication, sessions, notifications, and all lesson/progress workflows
   must pass integration tests against the Aura instance.
3. Pause writes, take a fresh PostgreSQL dump, rerun the import, and require
   `--verify` to pass.
4. Only then point the VPS Go and Django environment at Aura and stop the VPS
   PostgreSQL service. Keep the final PostgreSQL dump as a rollback artifact.

No Aura credential belongs in the repository, systemd unit text, or process
arguments. Use an EnvironmentFile with mode `600`.

## Django feature conversion status

Feature code selects its backend with `graph_backend_enabled()` in
`django_app/shared/graph.py`. The ORM remains the default. Normal test runs
always use their relational test database, even when `NEO4J_URI` is exported;
graph integration tests opt in with `TEST_NEO4J=1` (and a disposable Aura
target/database).

Converted so far:

- feedback submission/admin API (`features/feedback/store.py`);
- reading and listening ModelViewSets (`shared/graph_views.py`);
- speaking/writing prompt ModelViewSets and their `/api/v1/content/...prompts/`
  listings (`features/content/views.py`).
- achievements (read-only, with nested achievement details) and curriculum
  topics/roadmap/unlock (including stage hydration and the default roadmap
  seed) via forward `select_related` support in GraphRepository.
- gateway identity resolution/lazy user creation, student profile CRUD, and
  account-deletion cascade (`shared/authentication/gateway.py`,
  `features/identity/views.py`, `shared/account_deletion.py`).
- learning memory personalization (`features/personalization/store.py`) and
  subscription verify/restore/premium activation
  (`features/subscriptions/store.py`).
- daily learning-path plans (`features/learning_path/store.py`) and
  streak/badge/motivation overview (`features/motivation/store.py`).
- unified content search and suggestions (`features/search/services.py`) using
  graph `icontains`/`istartswith` across the existing content fields.
- sentence builder submission CRUD, prompt selection, prompt text, and
  free-sentence word-bank matching (`features/sentence_builder/`), including
  graph-backed DRF relation-field validation for writable foreign keys.
- shared event logging (`shared/events/bus.py`) and the AI memory / SRS
  Celery tasks (`tasks/ai_tasks.py`, `tasks/srs_tasks.py`).
- Telegram membership linking, challenge expiry, membership checks, and exit
  recording (`features/identity/telegram_store.py`).
- vocabulary word bank, mastery/review, knowledge graph, and quiz APIs
  (`features/vocabulary/`).
- grammar topics, categories, exercises, mistakes, evaluation, and published/
  admin grammar breakdowns (`features/grammar/`).
- practice content, attempts, logging/progress, and unified progress
  (`features/practice/`).
- placement diagnostics, test results, mock exams, mock results, and the
  assessment engine (`features/assessment/`).
- daily quests, calendars, schedules, completion checks, and streaks
  (`features/daily_quest/`).
- analytics events, daily/weekly summaries, dashboard overview, skill
  progress, and analytics Celery tasks (`features/analytics/`,
  `tasks/analytics_tasks.py`).
- recommendation engines and content recommendations
  (`features/recommendation/`).
- ChatGPT practice sessions, imports, history, MCP actions, and OAuth grants
  (`features/chatgpt_practice/`).

All API/service runtime paths now have graph branches. Remaining non-test ORM
references are intentional fallback branches used when `NEO4J_URI` is absent,
plus the manual `manage.py seed_grammar_breakdown` seeding command (not used by
the API). The Django admin/session framework tables are planned for a
persistent SQLite file on the VPS; see the cutover checklist below.

## VPS cutover checklist (native NixOS host)

The current VPS runs native systemd user units under the `admin` account, not
the Docker Compose stack. Relevant units are `easy-english-go`,
`easy-english-django`, `easy-english-ai`, `easy-english-postgres`, and
`easy-english-redis`; configuration lives in
`/home/admin/.config/easy-english/`.

### 2026-12-27 cutover record

Completed on this host:

- Releases `django_backend/20261227-neo4j` and `go_backend/20261227-neo4j` were
  built from the local working tree and made current; the previous release
  pointers are recorded in `~/cutover-backups/20261227-neo4j/current-*.txt`.
- Final Aura import from the VPS PostgreSQL database: 550 rows, 301 FK edges,
  `RESULT PASS` (65 tables). The final custom-format PostgreSQL backup is
  `~/cutover-backups/20261227-neo4j/easy_live_final.dump` (mode 600).
- Django uses `/home/admin/.local/state/easy-english/django-framework.sqlite3`
  for its framework tables and Aura for all business data. Go uses Aura for
  users, sessions, notifications, and job tasks.
- `easy-english-postgres.service` is disabled and inactive; its data directory
  remains for rollback. The host's separate system PostgreSQL 17 listener is
  unrelated and was not stopped.
- `GET https://api.easy-english.uz/api/v1/ping` and the public grammar topic
  endpoint returned HTTP 200; graph-authenticated profile and grammar checks
  through the VPS loopback returned HTTP 200. The gateway log records
  “Neo4j Aura connected and user/notification schema initialized successfully”.

Operational note: this cutover used manually staged releases because the local
working trees contained uncommitted changes. Those changes still need to be
reviewed, committed, and pushed before relying on the normal GitHub/NixOS
deployment pipeline again; otherwise a future deployment from `master` could
replace the Aura-aware releases with older code.

Do not start this cutover until every feature above is converted and the
graph-mode tests pass. Deploy the code with `NEO4J_URI` still unset first, so
the deployed app keeps behaving exactly as before while the new script and
graph paths become available.

1. Freeze writes and take a final PostgreSQL backup. Source the Django env for
   the database settings, then run `pg_dump -Fc` into a mode-600 file outside
   the release tree. Keep it until the cutover has been validated.
2. Run the final import from the deployed Django release. Source both
   `django.env` and `neo4j.env`, then run
   `.venv/bin/python scripts/neo4j_migrate.py --apply` and
   `.venv/bin/python scripts/neo4j_migrate.py --verify`. `--verify` must print
   `RESULT PASS`; use `--allow-replace` only with the API frozen and the Aura
   target known to contain only old imported rows.
3. Add `USE_SQLITE=True` and
   `SQLITE_DB_PATH=/home/admin/.local/state/easy-english/django-framework.sqlite3`
   to `django.env`. This SQLite file holds only Django framework tables
   (admin, sessions, content types, permissions). All converted business data
   is in Aura. Keep the file outside the release symlink so deployments do not
   replace it.
4. Load `/home/admin/.config/easy-english/neo4j.env` from both the Django and Go
   user units (systemd `EnvironmentFile=`), and remove
   `easy-english-postgres.service` from their `Requires`/`After` lines. Keep
   Redis. Make sure the env file contains only shell-safe `NEO4J_*` lines and
   has mode `600`.
5. Run `systemctl --user daemon-reload`, restart Django and Go, and confirm the
   Django `migrate` pre-start succeeds against the new SQLite file. Create a
   Django-admin superuser in that file only if `/admin/` is still needed; API
   users are authenticated from the graph via the gateway headers.
6. Verify loopback health, `/api/v1/ping`, a signed-in identity/profile request,
   a representative learning request, and the public HTTPS API. Only then run
   `systemctl --user disable --now easy-english-postgres.service`.
7. For rollback, restore the prior unit and env files, re-enable PostgreSQL,
   and restart Django and Go. Any writes accepted by Aura after cutover must
   be reconciled before the PostgreSQL copy is treated as current again.

The old Docker Compose docs remain in `deploy/README.md`; they are not the
procedure for this host.
