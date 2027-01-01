from codex_programs.paths import host_codex_home

from ..project_files import document, rows


def projects():
    home = host_codex_home()
    db = home / "state_5.sqlite"
    yield from rows(
        db,
        "SELECT r.path, p.name FROM project_roots r JOIN projects p ON p.id=r.project_id",
    )

    state = document(home / ".codex-global-state.json")
    roots = state.get("electron-saved-workspace-roots")
    labels = state.get("electron-workspace-root-labels")
    if isinstance(roots, list):
        for path in roots:
            if isinstance(path, str):
                yield path, labels.get(path) if isinstance(labels, dict) else None

    configured = document(home / "config.toml").get("projects")
    if isinstance(configured, dict):
        for path, entry in configured.items():
            yield path, entry.get("name") if isinstance(entry, dict) else None
    yield from rows(db, "SELECT DISTINCT cwd, NULL FROM threads WHERE archived=0")
