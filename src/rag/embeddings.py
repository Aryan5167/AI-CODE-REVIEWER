"""
Embedding Service — Converts code text into vectors for similarity search.

WHY EMBEDDINGS:
Text is unstructured. You can't search "find code similar to this diff" in a
database. But if you convert text into a vector (list of numbers), similar
text produces similar vectors. Then vector search is just finding the nearest
neighbors in a high-dimensional space — which pgvector does very efficiently.

HOW IT WORKS:
1. You send a piece of code to an embedding model
2. It returns a vector of N numbers (e.g., 1024 dimensions)
3. We store that vector in the `embedding` column of CodeChunk
4. At query time, we embed the search query and find the closest stored vectors

PROVIDER STRATEGY:
We use the same Factory pattern as LLM providers. This lets you:
- Use Ollama (free, local) during development
- Use OpenAI/Voyage (paid, better quality) in production
- Switch without changing any other code

BATCHING:
Embedding APIs support batch requests (send 100 texts, get 100 vectors back
in one call). This is much faster and cheaper than sending one at a time.
We always batch when possible.
"""

from abc import ABC, abstractmethod
from typing import List
from openai import AsyncOpenAI
from src.config import settings


class EmbeddingProvider(ABC):
    """Interface for embedding providers. Same pattern as LLMProvider."""

    @abstractmethod
    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """
        Convert a list of texts into embedding vectors.
        Returns a list of vectors, one per input text.
        Each vector is a list of floats (e.g., 1024 dimensions).
        """
        pass

    async def embed_single(self, text: str) -> List[float]:
        """Convenience method for embedding a single text."""
        results = await self.embed_texts([text])
        return results[0]


class OllamaEmbedding(EmbeddingProvider):
    """
    Embeds text using a local Ollama server via its native /api/embed endpoint.

    WHY NATIVE API (not OpenAI-compatible):
    Ollama's OpenAI-compatible endpoint doesn't support the `options` parameter.
    We need `num_batch: 8192` to handle code chunks >512 tokens — without it,
    Ollama panics with "caching disabled but unable to fit entire input in a batch".

    HOW TO SET UP:
    1. Install Ollama: https://ollama.ai (or `docker run -d -p 11434:11434 ollama/ollama`)
    2. Pull the model: `ollama pull nomic-embed-text`
    3. It runs on http://localhost:11434 by default
    """

    def __init__(self):
        import httpx
        self.http_client = httpx.AsyncClient(timeout=60)
        self.base_url = settings.OLLAMA_BASE_URL
        self.model = "nomic-embed-text"

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        response = await self.http_client.post(
            f"{self.base_url}/api/embed",
            json={
                "model": self.model,
                "input": texts,
                "options": {"num_ctx": 8192, "num_batch": 8192},
            },
        )
        response.raise_for_status()
        data = response.json()
        return data["embeddings"]


class OpenAIEmbedding(EmbeddingProvider):
    """
    Embeds text using OpenAI's API.

    WHY OPENAI:
    - text-embedding-3-small is very cheap ($0.02 per 1M tokens)
    - Good quality for code
    - Easy to set up (just need API key)

    NOTE: Returns 1536 dimensions by default, but we can truncate to 1024
    to match our pgvector column. OpenAI supports this natively via the
    `dimensions` parameter.
    """

    def __init__(self):
        self.client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        self.model = "text-embedding-3-small"

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        response = await self.client.embeddings.create(
            model=self.model,
            input=texts,
            dimensions=768,  # Truncate to match our Vector(768) column
        )
        sorted_data = sorted(response.data, key=lambda x: x.index)
        return [item.embedding for item in sorted_data]


class VoyageEmbedding(EmbeddingProvider):
    """
    Embeds text using Voyage AI's API.

    WHY VOYAGE:
    - voyage-code-3 is specifically trained on code
    - Best embedding quality for code search
    - 1024 dimensions (matches our column exactly)

    Voyage uses an OpenAI-compatible API, so we reuse AsyncOpenAI client.
    """

    def __init__(self):
        self.client = AsyncOpenAI(
            base_url="https://api.voyageai.com/v1",
            api_key=settings.VOYAGE_API_KEY,
        )
        self.model = "voyage-code-3"

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        response = await self.client.embeddings.create(
            model=self.model,
            input=texts,
        )
        sorted_data = sorted(response.data, key=lambda x: x.index)
        return [item.embedding for item in sorted_data]


class MockEmbedding(EmbeddingProvider):
    """
    Mock embedding provider for testing.

    WHY A MOCK:
    During development and testing, you don't always have Ollama running
    or want to burn API credits. This generates deterministic vectors
    based on a hash of the input text — so the same text always gets
    the same vector. Not useful for real similarity search, but perfect
    for testing the full pipeline (chunk → embed → store → retrieve).

    The vectors are normalized (length = 1.0) just like real embeddings,
    so pgvector's cosine distance queries work correctly.
    """

    def __init__(self, dimensions: int = 768):
        self.dimensions = dimensions

    async def embed_texts(self, texts: List[str]) -> List[List[float]]:
        import hashlib
        import random

        embeddings = []
        for text in texts:
            # Use SHA-256 hash as seed for deterministic random numbers
            # WHY deterministic: same code → same embedding → tests are reproducible
            seed = int(hashlib.sha256(text.encode()).hexdigest(), 16) % (2**32)
            rng = random.Random(seed)
            values = [rng.gauss(0, 1) for _ in range(self.dimensions)]

            # Normalize to unit length (like real embeddings)
            magnitude = sum(v * v for v in values) ** 0.5
            if magnitude > 0:
                values = [v / magnitude for v in values]

            embeddings.append(values)
        return embeddings


def get_embedding_provider() -> EmbeddingProvider:
    """
    Factory function — returns the right provider based on config.
    Same pattern as get_llm_client() in src/llm/factory.py.
    """
    provider = getattr(settings, "EMBEDDING_PROVIDER", "ollama")

    if provider == "ollama":
        return OllamaEmbedding()
    if provider == "openai":
        return OpenAIEmbedding()
    if provider == "voyage":
        return VoyageEmbedding()
    if provider == "mock":
        return MockEmbedding()

    raise ValueError(f"Unknown embedding provider: {provider}")
