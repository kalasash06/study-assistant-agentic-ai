import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# Keep CrewAI quiet and offline apart from the LLM itself.
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


def course_dir() -> Path:
    p = Path(env("COURSE_DIR", "data/course"))
    return p if p.is_absolute() else ROOT / p


def state_dir() -> Path:
    p = Path(env("STATE_DIR", str(ROOT / "state")))
    p.mkdir(parents=True, exist_ok=True)
    return p


MAX_REVISIONS = int(env("MAX_REVISIONS", "2"))
TOP_K = int(env("TOP_K", "6"))
