from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from baloo.dashboard.auth import verify_credentials
from baloo.dashboard.router import router


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[verify_credentials] = lambda: "tester"
    return app


def test_dashboard_overview_renders() -> None:
    app = _build_app()
    stats = {
        "total_reviews": 12,
        "reviews_today": 3,
        "avg_duration": 14.2,
        "approval_rate": 75.0,
        "severity": {"MEDIUM": 2},
        "recent_reviews": [
            SimpleNamespace(
                id=1,
                repo_full_name="example-org/example-repo",
                pr_number=42,
                pr_title="Fix dashboard rendering",
                review_status="approved",
                duration_seconds=12.5,
                started_at=datetime(2026, 4, 14, 12, 0, tzinfo=timezone.utc),
            )
        ],
        "errors_total": 0,
        "errors_today": 0,
        "error_rate": 0.0,
        "error_categories": {},
        "recent_failures": [],
        "hourly_activity": [],
    }

    with patch(
        "baloo.dashboard.router.DashboardService.get_overview_stats",
        new=AsyncMock(return_value=stats),
    ):
        client = TestClient(app)
        response = client.get("/dashboard/")

    assert response.status_code == 200
    assert "Overview" in response.text
    assert "example-org/example-repo" in response.text


def test_dashboard_settings_renders_sanitized_values(monkeypatch) -> None:
    from baloo.config.settings import reset_settings

    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+asyncpg://dbuser:dbpass@db.example.com:5432/baloo"
        "?sslmode=require&password=query-secret&sslpassword=ssl-secret",
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-secret")
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "webhook-secret")
    monkeypatch.setenv("DASHBOARD_PASSWORD", "dashboard-secret")
    monkeypatch.setenv("APP_ENVIRONMENT", "production")
    reset_settings()

    app = _build_app()
    client = TestClient(app)
    response = client.get("/dashboard/settings")

    assert response.status_code == 200
    assert "Settings" in response.text
    assert "APP_ENVIRONMENT" in response.text
    assert "production" in response.text
    assert "DATABASE_URL" in response.text
    assert (
        "postgresql+asyncpg://db.example.com:5432/baloo"
        "?sslmode=require&amp;password=%5BREDACTED%5D&amp;sslpassword=%5BREDACTED%5D"
        in response.text
    )
    assert "Configured (redacted)" in response.text
    assert "dbuser" not in response.text
    assert "dbpass" not in response.text
    assert "query-secret" not in response.text
    assert "ssl-secret" not in response.text
    assert "sk-ant-test-secret" not in response.text
    assert "webhook-secret" not in response.text
    assert "dashboard-secret" not in response.text


def test_every_setting_is_categorized() -> None:
    """No setting should fall into the catch-all 'Other' bucket — each new
    field must be assigned a category so it surfaces under a real heading."""
    from baloo.dashboard.router import _settings_rows

    uncategorized = sorted(r["name"] for r in _settings_rows() if r["category"] == "Other")
    assert uncategorized == [], f"settings missing a category: {uncategorized}"


def test_repo_provisioning_settings_are_grouped() -> None:
    from baloo.dashboard.router import _settings_rows

    by_name = {r["name"]: r["category"] for r in _settings_rows()}
    for name in (
        "repo_cache_enabled",
        "repo_cache_root",
        "repo_cache_max_disk_gb",
        "repo_sandbox_mode",
    ):
        assert by_name[name] == "Repo Provisioning"


def test_documentation_drift_settings_are_grouped() -> None:
    from baloo.dashboard.router import _settings_rows

    by_name = {r["name"]: r["category"] for r in _settings_rows()}
    for name in (
        "documentation_drift_enabled",
        "documentation_drift_catalog_path",
        "documentation_drift_model",
    ):
        assert by_name[name] == "Documentation Drift"


def test_models_in_use_includes_haiku_roles(monkeypatch) -> None:
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings
    from baloo.dashboard.router import _models_in_use

    monkeypatch.setenv("AGENT_MODEL", "sonnet")
    monkeypatch.setenv("FP_VERIFICATION_MODEL", "haiku")
    monkeypatch.setenv("THREAD_AGENT_MODEL", "haiku")
    monkeypatch.setenv("DOCUMENTATION_DRIFT_MODEL", "sonnet")
    reset_settings()
    reset_runtime_settings_cache()

    by_role = {row["role"]: row for row in _models_in_use()}
    assert "Fallback" not in by_role
    assert by_role["Primary review"]["configured"] == "sonnet"
    assert by_role["Primary review"]["resolved"] == "anthropic/claude-sonnet-5-5"
    assert by_role["FP verification"]["configured"] == "haiku"
    assert by_role["FP verification"]["resolved"] == "anthropic/claude-haiku-5-5"
    assert by_role["Thread agent"]["configured"] == "haiku"
    assert by_role["Fidelity analysis"]["resolved"] == by_role["Primary review"]["resolved"]
    assert by_role["Documentation drift"]["configured"] == "sonnet"


def test_dashboard_settings_shows_models_in_use(monkeypatch) -> None:
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("FP_VERIFICATION_MODEL", "haiku")
    monkeypatch.setenv("THREAD_AGENT_MODEL", "haiku")
    reset_settings()
    reset_runtime_settings_cache()

    with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
        app = _build_app()
        client = TestClient(app)
        response = client.get("/dashboard/settings")

    assert response.status_code == 200
    assert "Models in use" in response.text
    assert "FP verification" in response.text
    assert "Thread agent" in response.text
    assert "AGENT_FALLBACK_MODEL" not in response.text
    assert "haiku" in response.text
    assert "claude-haiku-5-5" in response.text


def test_settings_rows_mark_mutable_keys() -> None:
    from baloo.config.runtime_settings import MUTABLE_KEYS
    from baloo.dashboard.router import _settings_rows

    by_name = {r["name"]: r for r in _settings_rows()}
    for key in MUTABLE_KEYS:
        assert by_name[key]["mutable"] is True
    assert by_name["database_url"]["mutable"] is False


def test_agent_provider_row_has_labeled_selector_choices() -> None:
    from baloo.dashboard.router import _settings_rows

    provider = next(row for row in _settings_rows() if row["name"] == "agent_provider")
    assert provider["choices"] == (
        ("anthropic", "Anthropic (direct API)"),
        ("amazon-bedrock", "Amazon Bedrock"),
        ("google", "Google Gemini"),
        ("openai", "OpenAI"),
        ("azure", "Azure OpenAI (Foundry)"),
        ("databricks", "Databricks AI Gateway"),
        ("openrouter", "OpenRouter (ZDR endpoints only)"),
    )


def test_dashboard_settings_renders_provider_selector(monkeypatch) -> None:
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    monkeypatch.setenv("AGENT_PROVIDER", "anthropic")
    reset_settings()
    reset_runtime_settings_cache()

    with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
        app = _build_app()
        response = TestClient(app).get("/dashboard/settings")

    assert response.status_code == 200
    assert "<select" in response.text
    assert 'name="value"' in response.text
    assert 'aria-label="AGENT_PROVIDER"' in response.text
    assert '<option value="anthropic" selected>Anthropic (direct API)</option>' in response.text
    assert '<option value="amazon-bedrock" >Amazon Bedrock</option>' in response.text
    assert "Applies to all Baloo agents" in response.text


def test_dashboard_settings_post_sets_override(monkeypatch) -> None:
    from baloo.agent.provider_smoke import SmokeResult
    from baloo.config.runtime_settings import reset_runtime_settings_cache, resolve_setting
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    monkeypatch.setenv("AGENT_PROVIDER", "anthropic")
    reset_settings()
    reset_runtime_settings_cache()

    async def fake_set(key: str, value: str, *, updated_by: str | None = None) -> str:
        import baloo.config.runtime_settings as rs

        rs._cache = {**(rs._cache or {}), key: value}
        rs._cache_loaded_at = 10**12
        return value

    smoke = SmokeResult(
        ok=True,
        provider="amazon-bedrock",
        model="claude-sonnet-4-6",
        duration_seconds=0.1,
        message="Smoke test passed",
    )
    with patch("baloo.dashboard.router.set_override", side_effect=fake_set):
        with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
            with patch(
                "baloo.agent.provider_smoke.smoke_test_provider",
                new=AsyncMock(return_value=smoke),
            ):
                app = _build_app()
                client = TestClient(app)
                response = client.post(
                    "/dashboard/settings",
                    data={"key": "agent_provider", "value": "amazon-bedrock", "action": "save"},
                    follow_redirects=False,
                )
                assert response.status_code == 303
                location = response.headers["location"]
                assert location.startswith("/dashboard/settings?flash=")
                # User-controlled values must not appear in the redirect URL.
                assert "amazon-bedrock" not in location
                assert "AGENT_PROVIDER" not in location

                follow = client.get(location)

    assert resolve_setting("agent_provider") == "amazon-bedrock"
    assert "Updated 1 setting" in follow.text
    assert "Smoke test passed" in follow.text


def test_dashboard_settings_post_clear_override(monkeypatch) -> None:
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    reset_settings()
    reset_runtime_settings_cache()

    with patch("baloo.dashboard.router.clear_override", new=AsyncMock(return_value=True)) as clear:
        with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
            app = _build_app()
            client = TestClient(app)
            response = client.post(
                "/dashboard/settings",
                data={"key": "agent_model", "value": "", "action": "clear"},
                follow_redirects=False,
            )

    assert response.status_code == 303
    assert response.headers["location"].startswith("/dashboard/settings?flash=")
    clear.assert_awaited_once_with("agent_model")


def test_dashboard_settings_post_rejects_non_mutable(monkeypatch) -> None:
    from baloo.config.runtime_settings import RuntimeSettingsError, reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    reset_settings()
    reset_runtime_settings_cache()

    async def boom(*args, **kwargs):
        raise RuntimeSettingsError("Setting is not mutable at runtime: database_url")

    with patch("baloo.dashboard.router.set_override", side_effect=boom):
        with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
            app = _build_app()
            client = TestClient(app)
            response = client.post(
                "/dashboard/settings",
                data={"key": "database_url", "value": "x", "action": "save"},
                follow_redirects=False,
            )
            assert response.status_code == 303
            location = response.headers["location"]
            assert location.startswith("/dashboard/settings?flash=")
            assert "database_url" not in location
            follow = client.get(location)

    assert "not mutable" in follow.text


def test_dashboard_settings_test_connection(monkeypatch) -> None:
    from baloo.agent.provider_smoke import SmokeResult
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    reset_settings()
    reset_runtime_settings_cache()

    smoke = SmokeResult(
        ok=True,
        provider="anthropic",
        model="claude-sonnet-4-6",
        duration_seconds=0.5,
        message="Smoke test passed for anthropic/claude-sonnet-4-6 in 0.5s",
    )
    with patch(
        "baloo.agent.provider_smoke.smoke_test_provider",
        new=AsyncMock(return_value=smoke),
    ):
        with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
            app = _build_app()
            client = TestClient(app)
            response = client.post(
                "/dashboard/settings",
                data={"key": "agent_model", "value": "", "action": "test_connection"},
                follow_redirects=False,
            )
            assert response.status_code == 303
            location = response.headers["location"]
            assert location.startswith("/dashboard/settings?flash=")
            follow = client.get(location)

    assert "Smoke test passed for anthropic/claude-sonnet-4-6" in follow.text


def test_dashboard_settings_rejects_unknown_action(monkeypatch) -> None:
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    reset_settings()
    reset_runtime_settings_cache()

    with patch("baloo.dashboard.router.set_override", new=AsyncMock()) as set_mock:
        with patch("baloo.dashboard.router.clear_override", new=AsyncMock()) as clear_mock:
            with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
                app = _build_app()
                client = TestClient(app)
                response = client.post(
                    "/dashboard/settings",
                    data={"key": "agent_model", "value": "opus", "action": "delete"},
                    follow_redirects=False,
                )
                assert response.status_code == 303
                follow = client.get(response.headers["location"])

    set_mock.assert_not_awaited()
    clear_mock.assert_not_awaited()
    assert "Unknown action" in follow.text


def test_dashboard_settings_save_runs_smoke_for_provider(monkeypatch) -> None:
    from baloo.agent.provider_smoke import SmokeResult
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    monkeypatch.setenv("AGENT_PROVIDER", "anthropic")
    reset_settings()
    reset_runtime_settings_cache()

    async def fake_set(key: str, value: str, *, updated_by: str | None = None) -> str:
        return value

    smoke = SmokeResult(
        ok=False,
        provider="amazon-bedrock",
        model="us.anthropic.x",
        duration_seconds=1.0,
        message="Smoke test failed for amazon-bedrock/us.anthropic.x: auth",
        error="auth",
    )
    with patch("baloo.dashboard.router.set_override", side_effect=fake_set):
        with patch(
            "baloo.agent.provider_smoke.smoke_test_provider",
            new=AsyncMock(return_value=smoke),
        ):
            with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
                app = _build_app()
                client = TestClient(app)
                response = client.post(
                    "/dashboard/settings",
                    data={
                        "key": "agent_provider",
                        "value": "amazon-bedrock",
                        "action": "save",
                    },
                    follow_redirects=False,
                )
                assert response.status_code == 303
                location = response.headers["location"]
                assert location.startswith("/dashboard/settings?flash=")
                follow = client.get(location)

    assert "Updated 1 setting" in follow.text
    assert "Smoke test failed for amazon-bedrock" in follow.text


def test_env_only_rows_explain_why_they_are_not_editable(monkeypatch) -> None:
    # An empty, uneditable field with an em-dash source reads as a bug. Env-only
    # settings must say so and name the variable to set.
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    monkeypatch.setenv("AGENT_PROVIDER", "anthropic")
    reset_settings()
    reset_runtime_settings_cache()

    with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
        app = _build_app()
        response = TestClient(app).get("/dashboard/settings")

    assert response.status_code == 200
    assert "env only" in response.text
    assert "cannot be changed from this page" in response.text
    # DATABRICKS_HOST is the row that prompted this: env-only and often empty.
    assert "DATABRICKS_HOST" in response.text


def test_dashboard_settings_save_skips_unchanged_booleans(monkeypatch) -> None:
    # The toggle inputs submit "true"/"false", but ``str(True)`` is "True", so a
    # raw string compare made every boolean look changed and a no-JS full-form
    # save converted every env-sourced toggle into a permanent db override.
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    monkeypatch.setenv("REVIEW_AUTO_APPROVE", "false")
    monkeypatch.setenv("THREAD_AGENT_ENABLED", "true")
    reset_settings()
    reset_runtime_settings_cache()

    with patch("baloo.dashboard.router.set_override", new=AsyncMock()) as set_mock:
        with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
            app = _build_app()
            client = TestClient(app)
            response = client.post(
                "/dashboard/settings",
                data={
                    "key": ["review_auto_approve", "thread_agent_enabled"],
                    "value": ["false", "true"],
                    "action": "save",
                },
                follow_redirects=False,
            )
            assert response.status_code == 303
            follow = client.get(response.headers["location"])

    set_mock.assert_not_awaited()
    assert "No changes to save" in follow.text


def test_dashboard_settings_save_writes_flipped_boolean(monkeypatch) -> None:
    from baloo.config.runtime_settings import reset_runtime_settings_cache
    from baloo.config.settings import reset_settings

    monkeypatch.setenv("DATABASE_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")
    monkeypatch.setenv("REVIEW_AUTO_APPROVE", "false")
    monkeypatch.setenv("THREAD_AGENT_ENABLED", "true")
    reset_settings()
    reset_runtime_settings_cache()

    async def fake_set(key: str, value: str, *, updated_by: str | None = None) -> str:
        return value

    with patch("baloo.dashboard.router.set_override", side_effect=fake_set) as set_mock:
        with patch("baloo.dashboard.router.ensure_fresh_cache", new=AsyncMock()):
            app = _build_app()
            client = TestClient(app)
            response = client.post(
                "/dashboard/settings",
                data={
                    "key": ["review_auto_approve", "thread_agent_enabled"],
                    "value": ["true", "true"],
                    "action": "save",
                },
                follow_redirects=False,
            )
            assert response.status_code == 303
            follow = client.get(response.headers["location"])

    assert set_mock.await_count == 1
    assert set_mock.await_args.args[:2] == ("review_auto_approve", "true")
    assert "Updated 1 setting" in follow.text
