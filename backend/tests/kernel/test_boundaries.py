"""Boundary gate: current repo clean, known bad sample detected."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.check_boundaries import main, scan

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def test_current_repository_has_zero_violations() -> None:
    violations, file_count = scan(BACKEND_ROOT)
    assert file_count > 0
    assert violations == [], "\n".join(item.render() for item in violations)


def test_tmp_violation_sample_is_detected(tmp_path: Path) -> None:
    bad_module = tmp_path / "app" / "modules" / "bad"
    bad_module.mkdir(parents=True)
    (bad_module / "__init__.py").write_text("", encoding="utf-8")
    (bad_module / "api.py").write_text(
        "\n".join(
            [
                "import openai",
                "import fitz",
                "from app.modules.example.models import ExampleNote",
                "",
                "def route(stage):",
                "    if stage == 'college':",
                "        return None",
                "    return openai",
            ]
        ),
        encoding="utf-8",
    )
    agents = tmp_path / "app" / "agents"
    agents.mkdir(parents=True)
    (agents / "workflow.py").write_text(
        "\n".join(
            [
                "def write(conn):",
                "    conn.execute('INSERT INTO attempt_events (attempt_id) VALUES (1)')",
                "    return conn.execute('UPDATE attempt_events SET is_correct = true')",
            ]
        ),
        encoding="utf-8",
    )

    violations, file_count = scan(tmp_path)
    rules = {item.rule for item in violations}
    assert file_count >= 2
    assert "vendor-sdk-outside-adapters" in rules
    assert "local-ai-import" in rules
    assert "cross-module-internal-import" in rules
    assert "hardcoded-stage-provider-branch" in rules
    assert "agent-raw-sql" in rules
    assert "attempt-events-direct-sql" in rules

    for item in violations:
        rendered = item.render()
        assert f"{item.path}:{item.line}:" in rendered
        assert f": {item.rule}: " in rendered


def test_cli_exit_code_and_json(tmp_path: Path, capsys) -> None:
    bad = tmp_path / "app" / "modules" / "bad"
    bad.mkdir(parents=True)
    (bad / "api.py").write_text("import anthropic\n", encoding="utf-8")
    exit_code = main(["--root", str(tmp_path), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert exit_code == 1
    assert payload["count"] >= 1
    assert payload["violations"][0]["rule"] == "vendor-sdk-outside-adapters"


def test_cli_passes_on_repo(capsys) -> None:
    exit_code = main(["--root", str(BACKEND_ROOT)])
    output = capsys.readouterr().out
    assert exit_code == 0
    assert "0 boundary violations" in output


def test_attempt_events_sql_allowed_in_module_store(tmp_path: Path) -> None:
    store = tmp_path / "app" / "modules" / "attempts"
    store.mkdir(parents=True)
    (store / "store.py").write_text(
        "\n".join(
            [
                "def save(conn):",
                "    conn.execute('INSERT INTO attempt_events (attempt_id) VALUES (1)')",
            ]
        ),
        encoding="utf-8",
    )
    violations, _ = scan(tmp_path)
    assert violations == []


# ---------------------------------------------------------------------------
# Migration write-scope gate (UPDATE/DELETE need space_id or data_scope: global)
# ---------------------------------------------------------------------------
def _write_migration(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_unscoped_python_migration_update_is_a_violation(tmp_path: Path) -> None:
    _write_migration(
        tmp_path,
        "alembic/versions/900_bad_update.py",
        "\n".join(
            [
                "from alembic import op",
                "",
                "def upgrade():",
                "    op.execute(\"UPDATE questions SET status = 'archived'\")",
            ]
        ),
    )

    violations, file_count = scan(tmp_path)

    assert file_count == 1
    assert len(violations) == 1
    violation = violations[0]
    assert violation.rule == "migration-write-scope"
    assert violation.path == "alembic/versions/900_bad_update.py"
    assert violation.line == 4
    assert "data_scope: global" in violation.message


def test_sql_migration_with_data_scope_global_is_allowed(tmp_path: Path) -> None:
    _write_migration(
        tmp_path,
        "migrations/sql/900_global_write.sql",
        "\n".join(
            [
                "-- data_scope: global：一次性修复全库公开题状态",
                "UPDATE questions SET status = 'archived' WHERE scope = 'public';",
                "DELETE FROM question_versions WHERE question_id IS NULL;",
            ]
        ),
    )

    violations, _ = scan(tmp_path)
    assert violations == []


def test_sql_migration_space_id_filter_required_for_writes(tmp_path: Path) -> None:
    _write_migration(
        tmp_path,
        "migrations/sql/901_bad_delete.sql",
        "DELETE FROM questions WHERE scope = 'public';",
    )
    _write_migration(
        tmp_path,
        "migrations/sql/902_scoped_update.sql",
        "UPDATE tasks SET status = 'pending' WHERE space_id = '00000000-0000-0000-0000-000000000000';",
    )

    violations, file_count = scan(tmp_path)

    assert file_count == 2
    assert len(violations) == 1
    assert violations[0].path == "migrations/sql/901_bad_delete.sql"
    assert violations[0].rule == "migration-write-scope"


# ---------------------------------------------------------------------------
# Appendix D rules (one positive + one narrow negative case per rule)
# ---------------------------------------------------------------------------
def _write_source(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _rules_for(root: Path) -> set[str]:
    violations, _ = scan(root)
    return {item.rule for item in violations}


def test_vendor_http_direct_flags_requests_and_llm_endpoint(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/tutor/fast_path.py",
        "\n".join(
            [
                "import requests",
                "",
                "CHAT_PATH = '/v1/chat/completions'",
                "",
                "def call(url: str) -> object:",
                "    return requests.post(url)",
            ]
        ),
    )

    rules = _rules_for(tmp_path)

    assert "vendor-http-direct" in rules


def test_vendor_http_direct_allows_adapters_and_descriptive_docstrings(
    tmp_path: Path,
) -> None:
    _write_source(
        tmp_path,
        "app/adapters/llm_gateway.py",
        "import httpx\n\n\ndef call(client: httpx.Client) -> object:\n    return client.post('/v1/chat/completions')\n",
    )
    _write_source(
        tmp_path,
        "app/modules/tutor/nodes.py",
        '"""Docstring mentions httpx.MockTransport and /v1/chat/completions only."""\n\nVALUE = 1\n',
    )

    assert "vendor-http-direct" not in _rules_for(tmp_path)


def test_raw_question_sql_flags_direct_questions_query(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/knowledge/repo.py",
        "from sqlalchemy import text\n\n\ndef load(conn):\n"
        "    return conn.execute(text('SELECT id FROM questions LIMIT 10'))\n",
    )

    rules = _rules_for(tmp_path)

    assert "raw-question-sql" in rules


def test_raw_question_sql_allows_owner_module(tmp_path: Path) -> None:
    query = "SELECT id FROM questions WHERE space_id = :sid"
    _write_source(
        tmp_path,
        "app/modules/questions/repo.py",
        f"def load(conn):\n    return conn.execute({query!r})\n",
    )
    _write_source(
        tmp_path,
        "app/modules/knowledge/ask.py",
        '"""A docstring may say: SELECT id FROM questions."""\n\nVALUE = 1\n',
    )

    assert "raw-question-sql" not in _rules_for(tmp_path)


def test_embedding_order_flags_bare_column_order(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/knowledge/similar.py",
        "SQL = 'SELECT id FROM knowledge_chunks ORDER BY embedding LIMIT 5'\n",
    )

    rules = _rules_for(tmp_path)

    assert "embedding-order" in rules


def test_embedding_order_ignores_embedding_vec_and_comments(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/ingestion/retrieval.py",
        "\n".join(
            [
                "# the only sanctioned ordering lives here: ORDER BY embedding",
                'SQL = "SELECT id FROM knowledge_chunks ORDER BY embedding_vec <=> :vec LIMIT 5"',
                'FLAT = "SELECT id FROM knowledge_chunks ORDER BY sort_key LIMIT 5"',
            ]
        ),
    )

    assert "embedding-order" not in _rules_for(tmp_path)


def test_cache_key_space_flags_prompt_key_without_space(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/tutor/cache.py",
        "\n".join(
            [
                "def build(task_type: str) -> str:",
                "    cache_key = f'tutor:prompt:{task_type}'",
                "    return cache_key",
            ]
        ),
    )

    rules = _rules_for(tmp_path)

    assert "cache-key-space" in rules


def test_cache_key_space_accepts_interpolated_space_id(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/tutor/cache.py",
        "\n".join(
            [
                "def build(space_id: str, prompt_version: str) -> str:",
                "    cache_key = f'{space_id}:prompt:{prompt_version}'",
                "    other_key = f'prompt:{prompt_version}'",
                "    return cache_key + other_key",
            ]
        ),
    )

    rules = _rules_for(tmp_path)

    # ``other_key`` is not a key-typed target name, so it is out of scope by
    # design (documented threshold); ``cache_key`` carries space_id.
    assert "cache-key-space" not in rules


def test_external_tool_cost_requires_ceiling(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/platform/catalogue.py",
        "from app.kernel.contracts.config import ToolPolicy\n\n\n"
        "POLICY = ToolPolicy(tool_name='web_search', external_api=True)\n",
    )

    rules = _rules_for(tmp_path)

    assert "external-tool-cost" in rules


def test_external_tool_cost_accepts_declared_ceiling(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/platform/catalogue.py",
        "from app.kernel.contracts.config import ToolPolicy\n\n\n"
        "POLICY = ToolPolicy(tool_name='web_search', external_api=True, max_cost_per_call=0.5)\n"
        "LOCAL = ToolPolicy(tool_name='clock', external_api=False)\n"
        "DYNAMIC = ToolPolicy(tool_name='row', external_api=bool(1))\n",
    )

    assert "external-tool-cost" not in _rules_for(tmp_path)


def test_agents_write_sql_flags_statement_and_core_constructor(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/agents/workflow.py",
        "\n".join(
            [
                "from sqlalchemy import insert",
                "",
                "def store(conn, plan):",
                "    conn.execute('UPDATE plans SET status = :s', {'s': 'done'})",
                "    conn.execute(insert(plan))",
            ]
        ),
    )

    rules = _rules_for(tmp_path)

    assert "agents-write-sql" in rules


def test_agents_write_sql_ignores_prose_and_missing_package(tmp_path: Path) -> None:
    _write_source(
        tmp_path,
        "app/modules/tutor/nodes.py",
        "def route(plan):\n    plan.update({'step': 1})\n    return 'insert into the queue'\n",
    )

    assert "agents-write-sql" not in _rules_for(tmp_path)


def test_disable_accepts_new_rule_ids(tmp_path: Path, capsys) -> None:
    _write_source(
        tmp_path,
        "app/modules/knowledge/similar.py",
        "SQL = 'SELECT id FROM knowledge_chunks ORDER BY embedding LIMIT 5'\n",
    )

    assert main(["--root", str(tmp_path), "--disable", "embedding-order"]) == 0
    capsys.readouterr()