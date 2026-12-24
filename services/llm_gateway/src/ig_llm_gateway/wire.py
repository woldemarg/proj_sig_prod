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


class TextMessage(Strict):
    role: Literal["system", "user"]
    content: str


class CalledFunction(Strict):
    name: str
    arguments: str = Field(description="The arguments as a JSON text.")


class ToolCall(Strict):
    id: str
    type: Literal["function"]
    function: CalledFunction


class AssistantMessage(Strict):
    """A turn of the model, which the caller sends back as it came."""

    role: Literal["assistant"]
    content: str
    tool_calls: list[ToolCall] | None = None
    replay: dict[str, Any] | None = None  # the provider's own message of the turn, opaque to the caller


class ToolMessage(Strict):
    role: Literal["tool"]
    tool_call_id: str
    content: str
    is_error: bool = False


class ToolFunction(Strict):
    name: str
    description: str
    parameters: dict[str, Any] = Field(description="A JSON Schema of an object.")
    strict: bool = True  # a provider bounds what the strict tools of a request hold together (08 §6)


class Tool(Strict):
    type: Literal["function"]
    function: ToolFunction


ChatMessage = Annotated[TextMessage | AssistantMessage | ToolMessage, Field(discriminator="role")]
Finish = Literal["stop", "length", "content_filter", "tool_calls"]


class ChatRequest(Strict):
    model: RouteKey
    messages: list[ChatMessage] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)  # an `anthropic` backend is not sent it (08 §6)
    max_tokens: int | None = Field(default=None, ge=1)
    stream: bool = False
    tools: list[Tool] = []
    tool_choice: Literal["auto", "none"] = "auto"  # read with `tools`

    def refusal(self) -> str | None:
        """Why no provider would take these messages, or None: what a schema cannot say of them (08 §6)."""
        spoken = [message for message in self.messages if message.role != "system"]
        if not spoken or spoken[-1].role == "assistant":
            return "a chat request ends with a user or a tool message"
        if not self.tools:
            used = any(m.role == "tool" or m.role == "assistant" and (m.tool_calls or m.replay) for m in spoken)
            return "a history of tool calls needs its tools" if used else None
        if self.stream:
            return "an answer with tools is not streamed"
        if any(message.role == "system" for message in self.messages[len(self.messages) - len(spoken) :]):
            return "with tools, the system messages come before the others"  # a later one would change the prefix
        waiting: list[str] = []  # the calls of the last turn that no message has answered yet
        for message in spoken:
            if message.role == "tool":
                if message.tool_call_id not in waiting:
                    return f"no call {message.tool_call_id} waits for an answer"
                waiting.remove(message.tool_call_id)
            elif waiting:
                break
            elif message.role == "assistant" and message.tool_calls:
                if not message.replay:
                    return "a turn with tool calls goes back with its replay"
                waiting = [call.id for call in message.tool_calls]
        return f"call {waiting[0]} is not answered" if waiting else None


class ChatUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cached_prompt_tokens: int | None = Field(default=None, ge=0)


class ChatChoice(BaseModel):
    index: int = Field(ge=0)
    message: AssistantMessage
    finish_reason: Finish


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
    finish_reason: Finish | None = None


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


class RouteInfo(BaseModel):
    """What a caller reads of a route: not its timeouts, concurrency, fallback or callers."""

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
