"""CrewAI helpers shared by the main workflow and the reviewer service."""
import json
import re

from app.config import env
from crewai import LLM, Agent, Crew, Process, Task


def llm() -> LLM:
    return LLM(
        model=env("LLM_MODEL", "openai/gpt-oss-120b"),
        provider="openai",  # Groq exposes an OpenAI-compatible API
        base_url=env("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        api_key=env("LLM_API_KEY") or "missing-key",
        temperature=0.2,
        timeout=300,
        max_retries=6,  # waits and retries when Groq rate-limits
    )


def agent(role: str, goal: str, backstory: str) -> Agent:
    return Agent(role=role, goal=goal, backstory=backstory, llm=llm(),
                 allow_delegation=False, verbose=False, max_iter=3)


def parse_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply (tolerates code fences and chatter)."""
    text = re.sub(r"```(?:json)?", "", text)
    decoder = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text[m.start():])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    raise ValueError(f"Model did not return JSON: {text[:300]!r}")


def run_crew(steps: list[tuple[Agent, str]]) -> list[dict]:
    """Run agents sequentially; each task receives the earlier tasks' output as context."""
    tasks = []
    for who, description in steps:
        tasks.append(Task(description=description, agent=who,
                          expected_output="A single JSON object and nothing else.",
                          context=list(tasks) if tasks else []))
    Crew(agents=[a for a, _ in steps], tasks=tasks, process=Process.sequential, verbose=False).kickoff()
    return [parse_json(t.output.raw) for t in tasks]


def passages_block(passages: list[dict]) -> str:
    return "\n\n".join(f"[{p['id']}] ({p['source']}, {p['location']})\n{p['text']}" for p in passages)
