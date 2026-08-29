"""Repository policy: PostgreSQL with pgvector is the only database stack."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SCAN_ROOTS = (
    ROOT / "backend",
    ROOT / "benchmarks",
    ROOT / "deploy",
    ROOT / "docker",
    ROOT / "docs",
    ROOT / "scripts",
    ROOT / "README.md",
    ROOT / ".gitignore",
    ROOT / "idea.md",
)
SKIP_DIRS = {
    ".git", ".hypothesis", ".pytest_cache", ".venv", "node_modules", "dist",
    "build", "__pycache__",
}
TEXT_SUFFIXES = {
    "", ".ini", ".md", ".ps1", ".py", ".sh", ".toml", ".txt", ".yaml", ".yml",
}


def _files():
    for root in SCAN_ROOTS:
        if not root.exists():
            continue
        candidates = [root] if root.is_file() else root.rglob("*")
        for path in candidates:
            if path.is_file() and not SKIP_DIRS.intersection(path.parts):
                if path.suffix.lower() in TEXT_SUFFIXES:
                    yield path


def test_repository_has_no_legacy_database_traces():
    old_name = "sqli" + "te"
    forbidden = (old_name, "json_" + "extract", "pra" + "gma foreign_keys")
    violations = []
    for path in _files():
        relative = path.relative_to(ROOT)
        folded_path = str(relative).casefold()
        text = path.read_text(encoding="utf-8", errors="ignore").casefold()
        hits = sorted(token for token in forbidden if token in folded_path or token in text)
        if hits:
            violations.append(f"{relative}: {', '.join(hits)}")
    assert not violations, "Legacy database traces remain:\n" + "\n".join(violations)


def test_ci_migrates_postgres_before_running_backend_tests():
    """CI must enable required extensions via the real baseline migration."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )
    migration = 'alembic -x url="$FRAMEWISE_TEST_DATABASE_URL" upgrade head'
    test_run = "uv run --no-sync pytest"

    assert migration in workflow
    assert workflow.index(migration) < workflow.index(test_run)
