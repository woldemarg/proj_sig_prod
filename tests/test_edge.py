"""The edge of the Compose project (11 §6, PL-36), as far as it is read from the files: the proxy is the only way into
the APIs, it serves the web application's files from a read-only mount (PL-82), and no process reports a credential in
its diagnostics (11 §4). tools/compose/edge.py checks the running proxy: tokens, identities, routes, files and
refusals."""

import json
import re
from pathlib import Path

import yaml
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
from ig_navigation import __main__ as navigation
from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "deploy" / "compose" / "compose.yaml"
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
    migrate,
)


def test_only_the_proxy_and_the_database_publish_a_port() -> None:
    services = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]
    assert {name for name, service in services.items() if "ports" in service} == {"proxy", "postgres"}


def test_the_proxy_serves_the_web_application_read_only() -> None:
    volumes = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))["services"]["proxy"]["volumes"]
    assert "../../web:/srv/web:ro" in volumes
    assert (COMPOSE.parents[2] / "web" / "index.html").is_file()


def test_every_credential_a_process_loads_is_a_secret_its_diagnostics_leave_out() -> None:
    credentials = ("database_url", "token", "password", "secret", "key")
    for process in PROCESSES:
        fields = process.Settings.model_fields
        named = {name for name in fields if any(word in name for word in credentials)}
        assert {name for name in named if not fields[name].exclude} == set(), process.__name__


def test_every_service_with_a_health_probe_comes_back_after_a_host_restart() -> None:
    merged: dict[str, dict[str, object]] = {}  # the base file, then the model override over it
    for name in ("compose.yaml", "models.yaml"):
        for service, keys in yaml.safe_load(COMPOSE.with_name(name).read_text(encoding="utf-8"))["services"].items():
            merged[service] = merged.get(service, {}) | keys
    probed = {name for name, keys in merged.items() if "healthcheck" in keys}  # all but the one-shots
    assert "postgres" in probed and "embeddings" in probed
    assert {name for name in probed if merged[name].get("restart") != "unless-stopped"} == set()


def test_the_model_override_gives_the_gateway_every_variable_of_either_routes_file() -> None:
    base, models = (
        yaml.safe_load(COMPOSE.with_name(name).read_text(encoding="utf-8"))["services"]["llm-gateway"]
        for name in ("compose.yaml", "models.yaml")
    )
    environment = base["environment"] | models["environment"]
    [mount] = models["volumes"]
    for suffix in ("", "-chat"):  # the key unset or empty, and set: `${IG_ANTHROPIC_API_KEY:+-chat}`
        name = mount.rsplit(":", 2)[0].removeprefix("./").replace("${IG_ANTHROPIC_API_KEY:+-chat}", suffix)
        read = set(re.findall(r"IG_\w+", COMPOSE.with_name(name).read_text(encoding="utf-8")))
        assert read and read <= set(environment), (name, read - set(environment))


def test_each_stack_names_default_profiles_it_can_run_and_summary_only_with_a_key() -> None:
    configs = {
        (profile["kind"], profile["name"]): profile["config"]
        for path in ROOT.glob("services/*/src/ig_*/*.json")
        if path.name in ("profiles.json", "live.json")
        for profile in json.loads(path.read_text(encoding="utf-8"))
    }
    base, models = (
        yaml.safe_load(COMPOSE.with_name(name).read_text(encoding="utf-8"))["services"]
        for name in ("compose.yaml", "models.yaml")
    )
    variable, key = "IG_COORDINATOR_DEFAULT_PROFILES", "${IG_ANTHROPIC_API_KEY:+,summary=default}"
    listed, extractor = (
        models["coordinator"]["environment"][variable],
        models["entity"]["environment"]["IG_ENTITY_MODEL"],
    )
    stacks = {  # each stack's defaults, the extractor its entity process holds and its gateway's routes file
        "stub": (base["coordinator"]["environment"][variable], "stub", "gateway.json"),
        "models": (listed.replace(key, ""), extractor, "gateway.models.json"),
        "models with a key": (listed.replace(key, ",summary=default"), extractor, "gateway.models-chat.json"),
    }
    assert "IG_ENTITY_MODEL" not in base["entity"].get("environment", {})  # the process's default: `stub`
    defaults = {}
    for stack, (value, held, routes) in stacks.items():
        named = defaults[stack] = TypeAdapter(api.DefaultProfiles).validate_python(value)
        assert set(named.items()) <= configs.keys(), (stack, set(named.items()) - configs.keys())
        assert named["extractor"] == held, stack  # entity.extract refuses a job of another extractor profile
        served = json.loads(COMPOSE.with_name(routes).read_text(encoding="utf-8"))["routes"]
        wanted = {configs[pair]["route"] for pair in named.items() if "route" in configs[pair]}
        assert wanted <= served.keys(), (stack, wanted - served.keys())  # else its jobs wait for a route for ever
    assert [stack for stack, named in defaults.items() if "summary" in named] == ["stub", "models with a key"]
    assert defaults["models"]["embedding"] == "qwen3"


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
