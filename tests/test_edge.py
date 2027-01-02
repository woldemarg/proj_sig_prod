"""The edge of the Compose project (11 §6, PL-36), as far as it is read from the files: the proxy is the only way into
the APIs, it serves the web application's files from a read-only mount (PL-82), and no process reports a credential in
its diagnostics (11 §4). tools/compose/edge.py checks the running proxy: tokens, identities, routes, files and
refusals."""

import itertools
import json
import re
from pathlib import Path
from typing import Any

import yaml
from ig_agent import __main__ as agent
from ig_agent import turns
from ig_analytics import __main__ as analytics
from ig_common import migrate
from ig_coordinator import __main__ as coordinator
from ig_coordinator import api
from ig_description import __main__ as description
from ig_entity import __main__ as entity
from ig_entity import mentions
from ig_graph import __main__ as graph
from ig_ingestion import __main__ as ingestion
from ig_ingestion import journal
from ig_llm_gateway import __main__ as gateway
from ig_llm_gateway import stub
from ig_llm_gateway.embedder import PORT as EMBEDDINGS_PORT
from ig_navigation import __main__ as navigation
from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "deploy" / "compose" / "compose.yaml"
PLACES = ("", ".remote")  # where a model runs: the file models.yaml includes for it, by its address (PL-122)
PROCESSES = (
    coordinator,
    entity,
    mentions,
    graph,
    analytics,
    description,
    ingestion,
    journal,
    gateway,
    stub,
    navigation,
    agent,
    migrate,
)


def test_only_the_proxy_and_the_database_publish_a_port() -> None:
    services = load("compose.yaml")["services"]
    assert {name for name, service in services.items() if "ports" in service} == {"proxy", "postgres"}


def test_the_proxy_serves_the_web_application_read_only() -> None:
    volumes = load("compose.yaml")["services"]["proxy"]["volumes"]
    assert "../../web:/srv/web:ro" in volumes
    assert (COMPOSE.parents[2] / "web" / "index.html").is_file()


def test_ingestion_alone_reads_the_demonstrations_and_no_service_reads_an_answer() -> None:
    services = load("compose.yaml")["services"]
    others = [one.name for one in COMPOSE.parent.glob("*.yaml") if one.name != "compose.yaml"]
    assert others and not [name for name in others if "evals" in (COMPOSE.parent / name).read_text(encoding="utf-8")]
    mounts = {
        name: [v for v in service.get("volumes", []) if "evals" in v or v.startswith("../..:")]
        for name, service in services.items()
    }
    folder = services["ingestion"]["environment"]["IG_INGESTION_DEMONSTRATIONS"]
    assert mounts.pop("ingestion") == [f"../../evals/demos:{folder}:ro"] and not any(mounts.values())
    assert not list((ROOT / "evals" / "demos").rglob("truth.json"))


def test_every_credential_a_process_loads_is_a_secret_its_diagnostics_leave_out() -> None:
    credentials = ("database_url", "token", "password", "secret", "key")
    for process in PROCESSES:
        fields = process.Settings.model_fields
        named = {name for name in fields if any(word in name for word in credentials)}
        assert {name for name in named if not fields[name].exclude} == set(), process.__name__


def test_the_agent_ends_on_a_signal_though_a_thread_of_a_turn_still_waits_for_its_model() -> None:
    assert load("compose.yaml")["services"]["agent"]["init"] is True  # as process 1 it would wait for that thread


def load(name: str) -> dict[str, Any]:
    """A Compose file of `deploy/compose`, as written."""
    loaded: dict[str, Any] = yaml.safe_load(COMPOSE.with_name(name).read_text(encoding="utf-8"))
    return loaded


def test_every_service_with_a_health_probe_comes_back_after_a_host_restart() -> None:
    for places in itertools.product(PLACES, PLACES):
        merged: dict[str, dict[str, object]] = {}  # the base file, then the model override and its models' files
        models = ("models.yaml", f"embedder{places[0]}.yaml", f"extractor{places[1]}.yaml")
        names = ("compose.yaml", *models, "tracing.yaml")
        for name in names:
            for service, keys in load(name)["services"].items():
                merged[service] = merged.get(service, {}) | keys
        probed = {name for name, keys in merged.items() if "healthcheck" in keys}  # all but the one-shots
        assert {"postgres", "entity"} <= probed and ("embeddings" in probed) == (places[0] == ""), places
        assert {name for name in probed if merged[name].get("restart") != "unless-stopped"} == set(), places


DEFAULT = "${IG_EMBEDDER:-qwen3}"  # unset: Qwen3 (PL-132)
PROVIDERS = ("", "anthropic", "openrouter")  # IG_CHAT_PROVIDER: empty, no chat model


def routes_file(template: str, embedder: str, provider: str) -> str:
    """The routes file a mount's `template` names for IG_EMBEDDER `embedder` and IG_CHAT_PROVIDER `provider`."""
    named = template.replace(DEFAULT, embedder)
    return named.replace("${IG_CHAT_PROVIDER:+-}${IG_CHAT_PROVIDER:-}", f"-{provider}" if provider else "")


def routes(name: str) -> dict[str, Any]:
    held: dict[str, Any] = json.loads(COMPOSE.with_name(name).read_text(encoding="utf-8"))
    return held


def test_the_model_override_gives_the_gateway_every_variable_of_each_routes_file() -> None:
    base, models = (load(name)["services"]["llm-gateway"] for name in ("compose.yaml", "models.yaml"))
    environment = base["environment"] | models["environment"]
    [mount, credentials] = models["volumes"]
    assert credentials == "${IG_VERTEX_CREDENTIALS:-/dev/null}:/config/vertex.json:ro"  # a file to bind without one
    assert environment["IG_VERTEX_CREDENTIALS"] == "/config/vertex.json"
    named = set()
    for embedder, provider in itertools.product(("gemini", "qwen3"), PROVIDERS):
        name = routes_file(mount.rsplit(":", 2)[0].removeprefix("./"), embedder, provider)
        read = set(re.findall(r"IG_\w+", COMPOSE.with_name(name).read_text(encoding="utf-8")))
        assert read and read <= set(environment), (name, read - set(environment))
        named.add(name)
    others = {"gateway.gate.json"}  # the retrieval gate's own
    assert named == {path.name for path in COMPOSE.parent.glob("gateway.*.json")} - others  # none is left unused


def test_a_routes_file_differs_from_its_twin_by_the_chat_provider_alone() -> None:
    for embedder, provider in itertools.product(("gemini", "qwen3"), PROVIDERS[1:]):
        plain, keyed = routes(f"gateway.{embedder}.json"), routes(f"gateway.{embedder}-{provider}.json")
        chat = {key: keyed["routes"].pop(key) for key in ("summary", "agent")}
        assert {route["backend"] for route in chat.values()} == {provider}
        backend = keyed["backends"].pop(provider)
        assert backend["key_variable"] == f"IG_{provider.upper()}_API_KEY"
        assert [keyed["callers"].pop(who) for who in ("description", "agent")]  # who has no route is no caller
        assert keyed == plain
    pinned = routes("gateway.qwen3-openrouter.json")["backends"]["openrouter"]
    assert (pinned["type"], pinned["hosts_variable"]) == ("openai", "IG_OPENROUTER_HOSTS")


def test_a_wait_for_a_model_ends_before_the_one_that_waits_for_it() -> None:
    process = load("compose.yaml")["services"]["description"]["environment"]
    deadline, lease = (
        float(process[name].removeprefix(f"${{{name}:-").removesuffix("}"))
        for name in ("IG_DESCRIPTION_REQUEST_DEADLINE", "IG_DESCRIPTION_GENERATING_LEASE")
    )
    held = description.Settings.model_fields  # the process alone, without a stack, has the same two
    assert held["description_request_deadline"].default == deadline
    assert held["description_generating_lease"].default == lease
    assert lease >= deadline + 60  # the difference is how long a claim waits for a free place
    named = [f".{embedder}-{provider}" for embedder in ("gemini", "qwen3") for provider in PROVIDERS[1:]]
    for file in ("", *named):
        read = {k: r["timeouts"]["read"] for k, r in routes(f"gateway{file}.json")["routes"].items()}
        assert read["summary"] < deadline, file  # else a slow answer is asked for, paid for and lost
        assert read["agent"] < turns.CALL, file


def test_each_stack_names_default_profiles_it_can_run_and_a_chat_model_s_only_with_a_provider() -> None:
    configs = {
        (profile["kind"], profile["name"]): profile["config"]
        for path in ROOT.glob("services/*/src/ig_*/*.json")
        if path.name in ("profiles.json", "live.json")
        for profile in json.loads(path.read_text(encoding="utf-8"))
    }
    base, models = (load(name)["services"] for name in ("compose.yaml", "models.yaml"))
    variable = "IG_COORDINATOR_DEFAULT_PROFILES"
    with_chat = "${IG_CHAT_PROVIDER:+,summary=default,agent=${IG_AGENT_PROFILE:-window-200k}}"
    held_by = {p: load(f"extractor{p}.yaml")["services"]["entity"]["environment"]["IG_ENTITY_MODEL"] for p in PLACES}
    listed, extractor = models["coordinator"]["environment"][variable], held_by[""]
    assert held_by[".remote"] == extractor  # a remote server serves the profile the stack binds, as the GPU does
    mount = models["llm-gateway"]["volumes"][0].rsplit(":", 2)[0].removeprefix("./")
    stacks = {  # each stack's defaults, the extractor its entity process holds and its gateway's routes file
        "stub": (base["coordinator"]["environment"][variable], "stub", "gateway.json"),
    } | {
        f"{embedder} {provider}".strip(): (
            listed.replace(DEFAULT, embedder).replace(
                with_chat, ",summary=default,agent=window-200k" if provider else ""
            ),
            extractor,
            routes_file(mount, embedder, provider),
        )
        for embedder, provider in itertools.product(("gemini", "qwen3"), PROVIDERS)
    }
    chosen = "${IG_EXTRACTOR:-multilingual}"  # one value for the extractor the coordinator binds and the process holds
    assert chosen in listed and extractor == chosen
    assert {
        (k, v) for k in ("chunking", "extractor") for v in ("multilingual", "parity")
    } <= configs.keys()  # its values
    stacks = {
        stack: (value.replace(chosen, "multilingual"), held.replace(chosen, "multilingual"), file)
        for stack, (value, held, file) in stacks.items()
    }
    assert "IG_ENTITY_MODEL" not in base["entity"].get("environment", {})  # the process's default: `stub`
    defaults = {}
    for stack, (value, held, file) in stacks.items():
        named = defaults[stack] = TypeAdapter(api.DefaultProfiles).validate_python(value)
        assert set(named.items()) <= configs.keys(), (stack, set(named.items()) - configs.keys())
        assert named["extractor"] == held, stack  # entity.extract refuses a job of another extractor profile
        bound = configs["extractor", held].get("max_chunk_chars", configs["chunking", named["chunking"]]["chunk_size"])
        assert configs["chunking", named["chunking"]]["chunk_size"] <= bound, stack  # else the binding refuses it
        served = routes(file)["routes"]
        wanted = {configs[pair]["route"] for pair in named.items() if "route" in configs[pair]}
        assert wanted <= served.keys(), (stack, wanted - served.keys())  # else its jobs wait for a route for ever
        if summary := configs.get(("summary", named.get("summary"))):  # the route lets its longest answer through
            assert summary["output"]["max_tokens"] <= served[summary["route"]]["max_tokens"], stack
    answering = [f"{embedder} {provider}" for embedder in ("gemini", "qwen3") for provider in PROVIDERS[1:]]
    assert [stack for stack, named in defaults.items() if "summary" in named] == ["stub", *answering]
    assert [stack for stack, named in defaults.items() if "agent" in named] == answering  # no model: none to talk to
    assert [(defaults[stack]["embedding"], defaults[stack]["growth"]) for stack in ("gemini", "qwen3")] == [
        ("gemini", "gemini-multilingual"),  # each embedder with its growth profile centred by script (PL-121)
        ("qwen3", "qwen3-multilingual"),
    ]
    beside = json.loads(COMPOSE.with_name("gateway.gemini.json").read_text(encoding="utf-8"))["routes"]
    assert "embedding_qwen3" in beside  # a corpus bound to Qwen3 keeps its route under Gemini
    sample = (ROOT / "env.sample").read_text(encoding="utf-8").splitlines()
    assert "IG_EMBEDDER=qwen3" in sample  # the sample names the files' default (PL-132)
    assert {"IG_CHAT_PROVIDER=", "IG_OPENROUTER_HOSTS=", "IG_AGENT_PROFILE=window-200k"} <= set(sample)


def test_where_each_model_runs_is_its_address_and_a_remote_model_has_nothing_in_the_stack() -> None:
    base, models = load("compose.yaml")["services"], load("models.yaml")
    assert models["include"] == [  # empty, in the stack; with an address, on that server
        "embedder${IG_EMBEDDER_URL:+.remote}.yaml",
        "extractor${IG_EXTRACTOR_URL:+.remote}.yaml",
    ]
    assert {"embeddings", "entity"}.isdisjoint(models["services"])  # each place's file holds the whole of it
    files = models["services"]["model-init"]["environment"]  # blank: `local`, the setting's default
    assert (files["IG_MODEL_EMBEDDER"], files["IG_MODEL_EXTRACTOR"]) == (
        "${IG_EMBEDDER_URL:+remote}",
        "${IG_EXTRACTOR_URL:+remote}",
    )
    gateway_ = models["services"]["llm-gateway"]
    assert gateway_["environment"]["IG_EMBEDDER_URL"] == f"${{IG_EMBEDDER_URL:-http://embeddings:{EMBEDDINGS_PORT}/v1}}"
    assert gateway_["depends_on"]["embeddings"]["required"] is False  # not in the stack with an address
    assert gateway_["depends_on"]["model-init"] == {"condition": "service_completed_successfully"}  # `up --wait`
    embeddings, entity = load("embedder.yaml")["services"]["embeddings"], load("extractor.yaml")["services"]["entity"]
    assert (entity["image"], entity["build"]) == (embeddings["image"], embeddings["build"])  # one model image
    offline = {k: v for k, v in embeddings["environment"].items() if not k.startswith("IG_")}
    assert offline and offline.items() <= entity["environment"].items()  # both read their files offline
    for local in (embeddings, entity):
        assert local["gpus"] == "all" and local["volumes"] == ["models:/var/lib/insightgraph/models:ro"]
        assert local["depends_on"] == {"model-init": {"condition": "service_completed_successfully"}}
    assert load("embedder.remote.yaml")["services"] == {"embeddings": {"profiles": ["on-a-server"]}}  # never started
    assert base["entity"]["build"]["args"] == {"PACKAGE": "ig-entity"}  # no model extra: no library, no `torch`
    remote = load("extractor.remote.yaml")["services"]["entity"]
    assert set(remote) == {"environment"}  # that image, without a GPU, the model volume or `model-init`
    assert remote["environment"]["IG_ENTITY_EXTRACTOR_URL"] == "${IG_EXTRACTOR_URL}"
    assert remote["environment"]["IG_ENTITY_EXTRACTOR_KEY"] == "${IG_EXTRACTOR_KEY:-}"
    sample = (ROOT / "env.sample").read_text(encoding="utf-8").splitlines()
    addresses = [line for line in sample if line.startswith(("IG_EMBEDDER_URL=", "IG_EXTRACTOR_URL="))]
    assert addresses == ["IG_EMBEDDER_URL=", "IG_EXTRACTOR_URL="]  # nobody's server: the operator sets both
    assert {"IG_EMBEDDER_KEY=", "IG_EXTRACTOR_KEY="} <= set(sample)  # nor anybody's key
    extractors = [p["config"] for p in mentions.PROFILES if p["kind"] == "extractor" and p["name"] != "stub"]
    models_of = [config["models"]["default"] for config in extractors]
    read = {part["name"] for m in models_of for part in (m, m.get("labels_encoder"), m.get("encoder")) if part}
    manifest = json.loads(COMPOSE.with_name("models.json").read_text(encoding="utf-8"))["models"]
    assert {m["repository"] for m in manifest if m["process"] == "entity"} == read  # with an address, none laid out
    route = json.loads(COMPOSE.with_name("gateway.qwen3.json").read_text(encoding="utf-8"))["routes"]["embedding_qwen3"]
    assert [m["repository"] for m in manifest if m["process"] == "embeddings"] == [route["model"]]  # the server's
    for routes in COMPOSE.parent.glob("gateway.*.json"):  # the files the model override mounts: Qwen3 where it runs
        backends = json.loads(routes.read_text(encoding="utf-8"))["backends"]
        assert backends.get("embeddings", {"base_url": "${IG_EMBEDDER_URL}"})["base_url"] == "${IG_EMBEDDER_URL}"


def test_the_sample_environment_file_names_every_variable_the_compose_files_read() -> None:
    texts = [path.read_text(encoding="utf-8") for path in COMPOSE.parent.glob("*.yaml")]
    read = {name for text in texts for name in re.findall(r"\$\{(?!COMPOSE_)(\w+)", text)}  # not Compose's own
    lines = (ROOT / "env.sample").read_text(encoding="utf-8").splitlines()
    named = [line.split("=", 1)[0] for line in lines if line.strip() and not line.startswith("#")]
    assert sorted(named) == sorted(read)


def test_the_processor_override_keeps_an_embedding_request_inside_the_read_time_out() -> None:
    class Loader(yaml.SafeLoader):  # knows Compose's `!reset`
        pass

    Loader.add_constructor("!reset", lambda loader, node: "!reset")
    services = yaml.load(COMPOSE.with_name("cpu.yaml").read_text(encoding="utf-8"), Loader)["services"]
    for name, device in (("embeddings", "IG_EMBEDDER_DEVICE"), ("entity", "IG_ENTITY_DEVICE")):
        environment = services[name]["environment"]
        assert services[name]["gpus"] == "!reset" and environment[device] == "cpu", name
        assert environment["OMP_NUM_THREADS"] > 1, name  # the image's one thread misses the read time-out
    assert services["ingestion"]["environment"]["IG_INGESTION_EMBED_REQUEST_TEXTS"] == 8
