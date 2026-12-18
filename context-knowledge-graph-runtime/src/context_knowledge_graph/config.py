import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    mongo_uri: str = os.getenv("CONTEXT_KNOWLEDGE_GRAPH_MONGODB_URI", "")
    database: str = os.getenv("CONTEXT_KNOWLEDGE_GRAPH_DATABASE", "context_knowledge_graph_demo")
    lexical_index: str = os.getenv(
        "CONTEXT_KNOWLEDGE_GRAPH_LEXICAL_INDEX", "context_knowledge_graph_rules_lexical"
    )
    demo_mode: bool = os.getenv("CONTEXT_KNOWLEDGE_GRAPH_DEMO_MODE", "true").lower() == "true"
    max_runs: int = int(os.getenv("CONTEXT_KNOWLEDGE_GRAPH_MAX_CONCURRENT_RUNS", "4"))
