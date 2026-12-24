"""What the gateway's callers send and read (`docs/ssd/contracts/llm-gateway.openapi.yaml`): the requests and answers of
embeddings and chat, a streamed chunk, and what a route publishes of itself."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

RouteKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,62}$")]
Caller = Literal["ingestion", "navigation", "description", "agent"]
Text = Annotated[str, StringConstraints(min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


InputType = Literal["query", "passage"]


class EmbeddingsRequest(Strict):
    model: RouteKey
    input: Text | Annotated[list[Text], Field(min_length=1)]
    input_type: InputType


class Embedding(BaseModel):
    index: int = Field(ge=0)
    embedding: list[float]


class EmbeddingsUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)


class EmbeddingsResponse(BaseModel):
    object: Literal["list"]
    data: list[Embedding]
    model: str
    route: RouteKey
    provider: str
    dimensions: int = Field(ge=1)
    usage: EmbeddingsUsage


class ChatMessage(Strict):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(Strict):
    model: RouteKey
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)  # accepted and not sent (08 §6)
    max_tokens: int | None = Field(default=None, ge=1)
    stream: bool = False


class ChatUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cached_prompt_tokens: int | None = Field(default=None, ge=0)


class ChatChoice(BaseModel):
    index: int = Field(ge=0)
    message: ChatMessage
    finish_reason: Literal["stop", "length", "content_filter"]


class ChatResponse(BaseModel):
    id: str
    object: Literal["chat.completion"]
    created: int = Field(description="Unix time in seconds.")
    model: str = Field(description="The provider model that answered.")
    route: RouteKey
    provider: str = Field(description="Name of the backend that answered.")
    choices: list[ChatChoice] = Field(min_length=1)
    usage: ChatUsage


class ChunkDelta(BaseModel):
    role: Literal["assistant"] | None = None
    content: str | None = None


class ChunkChoice(BaseModel):
    index: int = Field(ge=0)
    delta: ChunkDelta
    finish_reason: Literal["stop", "length", "content_filter"] | None = None


class ChatChunk(BaseModel):
    """A chunk of a streamed completion (WP8.2), declared beside the completion so the contract holds one operation."""

    id: str
    object: Literal["chat.completion.chunk"]
    created: int
    model: str
    route: RouteKey
    provider: str
    choices: list[ChunkChoice]
    usage: ChatUsage | None = None


def inlined(model: type[BaseModel]) -> dict[str, Any]:
    """`model`'s JSON schema with its nested models written in place, for a media type outside the response model."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolved(node: Any) -> Any:
        if isinstance(node, dict):
            return (
                resolved(defs[node["$ref"].rsplit("/", 1)[1]])
                if "$ref" in node
                else {key: resolved(value) for key, value in node.items()}
            )
        return [resolved(item) for item in node] if isinstance(node, list) else node

    return dict(resolved(schema))


# what a caller reads of a route besides its key and provider: not its timeouts, concurrency, fallback or callers
PUBLISHED = {
    "capability",
    "model",
    "max_tokens",
    "context_tokens",
    "dimensions",
    "normalize",
    "query_prefix",
    "passage_prefix",
    "max_batch",
}


class RouteInfo(BaseModel):
    route: RouteKey
    capability: Literal["chat", "embeddings"]
    provider: str
    model: str
    max_tokens: int | None = Field(default=None, ge=1)
    context_tokens: int | None = Field(default=None, ge=1)
    dimensions: int | None = Field(default=None, ge=1)
    normalize: bool | None = None
    query_prefix: str | None = None
    passage_prefix: str | None = None
    max_input_tokens: int | None = Field(default=None, ge=1)  # not checked before Stage 5 (plan), so never set yet
    max_batch: int | None = Field(default=None, ge=1)


class Routes(BaseModel):
    routes: list[RouteInfo]
