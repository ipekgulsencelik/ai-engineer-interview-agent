"""Map free-text skills to the eight interview categories.

CVs and LLM extractions name the same competence in many ways ("LangGraph",
"agentic workflows", "function calling"). The interview, the question bank and
the gap analysis all speak in QuestionCategory, so every skill is resolved
through this one taxonomy.

Matching is case-insensitive on word boundaries, so "rag" does not match
"storage" and "ml" style abbreviations are avoided entirely.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from functools import cache
from types import MappingProxyType

from src.domain.enums.question_category import QuestionCategory

C = QuestionCategory

INTERVIEW_CATEGORIES: tuple[QuestionCategory, ...] = (
    C.LLM_FUNDAMENTALS,
    C.PROMPT_ENGINEERING,
    C.RAG,
    C.VECTOR_DATABASES,
    C.LANGCHAIN_AGENTS,
    C.MLOPS,
    C.EVALUATION,
    C.FINE_TUNING,
)

SKILL_TAXONOMY: Mapping[QuestionCategory, tuple[str, ...]] = MappingProxyType(
    {
        C.LLM_FUNDAMENTALS: (
            "llm", "llms", "large language model", "large language models",
            "transformer", "transformers", "gpt", "llama", "mistral", "claude",
            "gemini", "openai", "groq", "tokenization", "tokenizer",
            "attention mechanism", "self-attention", "nlp",
            "natural language processing", "generative ai", "genai",
            "hugging face", "huggingface", "quantization", "vllm",
        ),
        C.PROMPT_ENGINEERING: (
            "prompt engineering", "prompting", "prompt design", "few-shot",
            "chain-of-thought", "chain of thought", "system prompt",
            "structured output", "json mode", "prompt injection", "guardrails",
            "dspy",
        ),
        C.RAG: (
            "rag", "retrieval-augmented generation",
            "retrieval augmented generation", "retrieval", "reranking",
            "re-ranking", "reranker", "hybrid search", "bm25", "chunking",
            "semantic search", "llamaindex", "llama index", "knowledge base",
        ),
        C.VECTOR_DATABASES: (
            "vector database", "vector databases", "vector db", "vector store",
            "embeddings", "embedding", "chromadb", "chroma", "pinecone",
            "weaviate", "qdrant", "milvus", "faiss", "pgvector",
            "sentence-transformers", "sentence transformers", "hnsw",
            "similarity search", "elasticsearch", "opensearch",
        ),
        C.LANGCHAIN_AGENTS: (
            "langchain", "langgraph", "agent", "agents", "ai agents",
            "agentic", "multi-agent", "function calling", "tool calling",
            "tool use", "crewai", "autogen", "semantic kernel", "react agent",
            "mcp", "model context protocol", "openai assistants",
        ),
        C.MLOPS: (
            "mlops", "llmops", "docker", "kubernetes", "k8s", "ci/cd",
            "github actions", "mlflow", "weights & biases", "wandb",
            "monitoring", "observability", "langsmith", "fastapi", "aws",
            "gcp", "azure", "sagemaker", "vertex ai", "terraform",
            "model deployment", "model serving", "prometheus", "grafana",
        ),
        C.EVALUATION: (
            "evaluation", "llm evaluation", "ragas", "llm-as-a-judge",
            "llm as a judge", "benchmarking", "a/b testing", "ab testing",
            "deepeval", "trulens", "human evaluation", "golden dataset",
            "faithfulness", "hallucination detection",
        ),
        C.FINE_TUNING: (
            "fine-tuning", "fine tuning", "finetuning", "lora", "qlora",
            "peft", "rlhf", "dpo", "sft", "instruction tuning", "unsloth",
            "axolotl", "distillation", "pytorch", "deepspeed",
        ),
    }
)


@cache
def _patterns() -> tuple[tuple[QuestionCategory, str, re.Pattern[str]], ...]:
    compiled = []
    for category, aliases in SKILL_TAXONOMY.items():
        for alias in aliases:
            # Word boundaries that also work for aliases with symbols (ci/cd).
            pattern = re.compile(rf"(?<![\w]){re.escape(alias)}(?![\w])", re.IGNORECASE)
            compiled.append((category, alias, pattern))
    return tuple(compiled)


def categories_for_skill(skill: str) -> frozenset[QuestionCategory]:
    """Categories a single skill string belongs to (may be empty or several)."""
    return frozenset(category for category, _, p in _patterns() if p.search(skill))


def find_skills_in_text(text: str) -> dict[QuestionCategory, tuple[str, ...]]:
    """Return, per category, the taxonomy terms that appear in the text."""
    found: dict[QuestionCategory, list[str]] = {}
    for category, alias, pattern in _patterns():
        if pattern.search(text):
            found.setdefault(category, []).append(alias)
    return {category: tuple(aliases) for category, aliases in found.items()}


def categorize_skills(
    skills: Iterable[str],
) -> dict[QuestionCategory, tuple[str, ...]]:
    """Group skill strings by the categories they evidence."""
    grouped: dict[QuestionCategory, list[str]] = {}
    for skill in skills:
        for category in categories_for_skill(skill):
            bucket = grouped.setdefault(category, [])
            if skill not in bucket:
                bucket.append(skill)
    return {category: tuple(values) for category, values in grouped.items()}
