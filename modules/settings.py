import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).parent.parent          # modules/settings.py → repo root

# The UI in dev (Vite) and when the harness serves the built UI itself.
DEFAULT_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
)


@dataclass(frozen=True)
class Settings:
    llama_url: str
    ollama_url: str | None
    data_dir: Path
    workspace_dir: Path
    mcp_config: Path
    allowed_origins: tuple[str, ...]
    public_url: str
    scenarios: bool
    jobs: str
    launcher_socket: Path


def load_settings() -> Settings:
    ollama = os.environ.get("AXOL_OLLAMA_URL", "http://localhost:11434/v1")

    return Settings(
        llama_url=os.environ.get("AXOL_LLAMA_URL", "http://localhost:8080/v1"),
        ollama_url=ollama or None,
        data_dir=Path(os.environ.get("AXOL_DATA_DIR", REPO_ROOT)),
        workspace_dir=Path(os.environ.get("AXOL_WORKSPACE_DIR", REPO_ROOT / "workspace")),
        mcp_config=Path(os.environ.get("AXOL_MCP_CONFIG", REPO_ROOT / "mcp_server.json")),
        allowed_origins=_origins(os.environ.get("AXOL_ALLOWED_ORIGINS")),
        # Where people open the UI: the setup link printed at first start points here.
        public_url=os.environ.get("AXOL_PUBLIC_URL", "http://localhost:5173").rstrip("/"),
        # End-to-end UI tests only: "/scenario <name>" runs a scripted turn, no model.
        scenarios=os.environ.get("AXOL_SCENARIOS", "") == "1",
        # Where the agent's file tools run: "sandbox" (a container per job, through the
        # launcher) or "local" (in this process, for development and tests).
        jobs=_jobs_mode(os.environ.get("AXOL_JOBS", "sandbox")),
        launcher_socket=Path(os.environ.get("AXOL_LAUNCHER_SOCKET", "/run/axol/launcher.sock")),
    )


def _jobs_mode(value: str) -> str:
    if value not in ("sandbox", "local"):
        raise ValueError(f"AXOL_JOBS must be sandbox or local, not {value!r}")
    return value


def _origins(value: str | None) -> tuple[str, ...]:
    """Split "a, b/" into ("a", "b"). Unset gives the defaults."""
    if value is None:
        return DEFAULT_ORIGINS
    return tuple(o.strip().rstrip("/") for o in value.split(",") if o.strip())
