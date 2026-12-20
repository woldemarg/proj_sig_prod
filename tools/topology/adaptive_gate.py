"""S2.3's live gate (`docs/plans/adaptive-centring.md`, «S2.3 The live gate»; its rules in `design-adaptive.json`'s
`gate`, committed before the load): the stream `mg` loaded into the stack in waves, its first wave's draw retired
after the second (`tools/compose/waves.py`), each step's state read from the database, and the stack held to the
harness's seed-42 arm of the finalist (`matched`: bit for bit, but for the scales and the run's float markers, held
within `gate.same`). `waves.py` is run once a step, with the directories up to that step's (and from the retirement
on, `--retire <results>/retired.json --after 2`): it resumes at the first step without its file, and a step's
`snapshot` is taken before the next step is loaded.

    python adaptive_gate.py retire <design> <results>
        the harness's draw as titles, `<results>/retired.json`, for `waves.py --retire`
    IG_ADMIN_DATABASE_URL=<administrator> python adaptive_gate.py snapshot <design> <dir> <corpus> <step>
        once `waves.py` has served the step (`<dir>/<step>.json`) and the corpus has no open job: the active growth
        run's frame, concepts and memberships, the served run with its cold replay (`gate.stack`), and the passports
        of the served epoch with their medoids recomputed under the frame; `<dir>/gate.<step>.npz` and `.json`
    IG_ADMIN_DATABASE_URL=<administrator> python adaptive_gate.py export <design> <dir> <corpus>
        the live export, `<dir>/<live corpus>-<embedder>.npz`, and each row's add and retire batch beside it
    python adaptive_gate.py control <design> <dir> <results>
        the live export against the harness's (`<results>`); each step against the reference arm's mark, the
        harness's own when the exports are equal, else its replay on the live export, grown once into `<dir>`; the
        live reads; the replay's readings against the finalist's seed range; `<dir>/gate.json`
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import adaptive
import gate
import numpy as np
import topology
from ig_analytics import detect
from ig_common import centring

MARKERS = ("communities_l1", "communities_l2", "share_max_l2", "resolution_l2")  # the cold replay's, as `gate.RUN`
HEALTH = ("centring_prior_weight", "centring_pending_drift", "centring_shift_count")
ROWS = ("ends", "documents", "titles", "hashes")  # an export's rows; its vectors are compared apart
IDLE, POLLS = 15.0, 240  # seconds between two reads of the corpus's open jobs; reads before the snapshot gives up

GROWTH = """
SELECT r.growth_run, r.applied_batch_seq, r.script_stats, r.script_means, r.shifts, p.config
FROM graph.growth_runs r JOIN pipeline_api.profiles_v1 p ON p.profile_id = r.growth_profile
WHERE r.corpus_id = %(corpus)s AND r.state = 'active'
"""
CONCEPTS = """
SELECT concept_id, centroid::real[], member_count, updated_batch_seq, anchor_scale, script_shares
FROM graph.concepts WHERE growth_run = %(run)s ORDER BY run_ordinal
"""
MEMBERS = """
SELECT a.row - 1, c.run_ordinal, m.activation, m.assigned_batch_seq FROM (
    SELECT chunk_id, row_number() OVER (ORDER BY batch_seq, position) AS row
    FROM ingestion_api.batch_chunks_v1 WHERE corpus_id = %(corpus)s AND op = 'add') a
JOIN graph.chunk_concepts m ON (m.corpus_id, m.chunk_id) = (%(corpus)s, a.chunk_id)
JOIN graph.concepts c ON c.concept_id = m.concept_id AND c.growth_run = %(run)s
ORDER BY 1, 2
"""  # each membership's row in the export's order (`topology.VECTORS`)
RETIRING = """
SELECT a.batch_seq, r.batch_seq FROM ingestion_api.batch_chunks_v1 a
LEFT JOIN ingestion_api.batch_chunks_v1 r ON (r.corpus_id, r.chunk_id, r.op) = (a.corpus_id, a.chunk_id, 'retire')
WHERE a.corpus_id = %(corpus)s AND a.op = 'add' ORDER BY a.batch_seq, a.position
"""
OPEN = "SELECT count(*) FROM pipeline.jobs WHERE corpus_id = %(corpus)s AND status IN ('queued', 'running')"
PASSPORTS = """
SELECT p.node_ref, p.medoid_chunks, c.concept_id FROM description.passports p
JOIN graph.concepts c ON p.node_ref = 'concept:' || c.concept_id AND c.growth_run = %(run)s
WHERE p.corpus_id = %(corpus)s AND (p.basis ->> 'epoch')::bigint = %(epoch)s ORDER BY 1
"""
PASSPORT = """
SELECT p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p ON p.profile_id = b.profile_id
WHERE b.corpus_id = %(corpus)s AND b.kind = 'passport'
"""


def live_of(design: dict[str, Any]) -> dict[str, Any]:
    """The design with the live stream: the gate's `live` name as a set of its own export, labelled as the base
    stream's, waved as it is and retired as the stack retired it (`adaptive.stream_of`'s `"retired": "stack"`)."""
    rule = design["gate"]
    corpus, live = design["sets"][design["streams"][rule["base"]]["set"]]["corpus"], rule["live"]
    return design | {
        "sets": design["sets"] | {live: {"corpus": live}},
        "labels": design["labels"] | {live: design["labels"][corpus]},
        "streams": design["streams"] | {live: {"set": live, "tails": ["retired"], "retired": "stack"}},
    }


def named(design: dict[str, Any], stream: str) -> str:
    """A stream's export, `<corpus>-<embedder>`."""
    return f"{design['sets'][design['streams'][stream]['set']]['corpus']}-{design['embedder']}"


def draw(design: dict[str, Any], results: Path) -> list[str]:
    """The titles of the harness's draw on its own export, in the documents' order."""
    data = adaptive.stream_of(design, results, design["gate"]["base"]).data
    return [str(t) for t in data["titles"][np.unique(data["documents"][adaptive.retired(data, design)])]]


def save(found: dict[str, Any], directory: Path, step: str) -> None:
    arrays: dict[str, Any] = {k: v for k, v in found.items() if isinstance(v, np.ndarray)}
    np.savez(directory / f"gate.{step}.npz", **arrays)
    rest = {k: v for k, v in found.items() if not isinstance(v, np.ndarray)}
    (directory / f"gate.{step}.json").write_text(json.dumps(rest, indent=1, default=str), encoding="utf-8")


def loaded(directory: Path, step: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((directory / f"gate.{step}.json").read_text(encoding="utf-8"))
    with np.load(directory / f"gate.{step}.npz") as arrays:
        return found | dict(arrays)


def idle(conn: Any, corpus: str) -> None:
    """Until the corpus has no open job on two reads in a row: the served epoch's passports are written."""
    quiet = 0
    for _ in range(POLLS):
        [(count,)] = conn.execute(OPEN, {"corpus": corpus}).fetchall()
        if (quiet := quiet + 1 if count == 0 else 0) == 2:
            return
        time.sleep(IDLE)
    raise SystemExit(f"corpus {corpus} still has open jobs after {POLLS} reads")


def snapshot(url: str, directory: Path, corpus: str, step: str) -> dict[str, Any]:
    """A served step of the stack, read when the corpus is idle, in the harness's row and concept order."""
    import psycopg
    from ig_description import concepts as described
    from ig_description import passport
    from ig_graph.adaptive import centring_of

    epoch = json.loads((directory / f"{step}.json").read_text(encoding="utf-8"))["epoch"]
    with psycopg.connect(url, autocommit=True) as conn:
        idle(conn, corpus)
        [(run, applied, stats, means, shifts, config)] = conn.execute(GROWTH, {"corpus": corpus}).fetchall()
        if applied != epoch["through_batch_seq"]:
            raise SystemExit(f"{step}: the run applied batch {applied}, the served epoch is on another")
        rule = centring_of(config)
        if rule is None:
            raise SystemExit(f"{step}: the corpus's growth profile is not adaptively centred")
        frame = rule.frame(stats, means, shifts)
        concepts = conn.execute(CONCEPTS, {"run": run}, binary=True).fetchall()
        members = np.array(conn.execute(MEMBERS, {"corpus": corpus, "run": run}).fetchall(), dtype=np.float64)
        if not concepts or not len(members):
            raise SystemExit(f"{step}: the run holds no concept or no membership")
        ids, centroids, counts, updated, scales, shares = zip(*concepts, strict=True)
        [(profile,)] = conn.execute(PASSPORT, {"corpus": corpus}).fetchall()
        chosen, differ = profile["medoids"], []
        through, frame_means = epoch["through_batch_seq"], means or config["script_means"]
        written = conn.execute(PASSPORTS, {"corpus": corpus, "run": run, "epoch": epoch["epoch"]}).fetchall()
        for node, stored, concept in written:  # the description's own reads of the members and the centroid
            rows = conn.execute(described.MEMBERS, {"corpus": corpus, "concept": concept, "through": through})
            held = rows.fetchall()
            read = described.frame(conn, run, [concept], through, False)
            if read is None or concept not in read[0]:
                differ.append(node)
                continue
            vectors = np.array([v for *_, v in held], dtype=np.float64).reshape(len(held), len(read[0][concept]))
            x = centring.centred(vectors, [text for _, text, *_ in held], frame_means)
            again = passport.medoids(
                [chunk for chunk, *_ in held],
                x,
                np.array(read[0][concept]),
                chosen["candidates"],
                chosen["count"],
                chosen["diversity"],
            )
            if json.loads(json.dumps(again)) != stored:
                differ.append(node)
    found = {
        "run": run,
        "applied": applied,
        "epoch": epoch["epoch"],
        "prior": frame.prior,
        "count": frame.count,
        "total": frame.total,
        "active": frame.active,
        "shifts": frame.shifts,
        "centroids": np.array(centroids, dtype=np.float32),
        "counts": np.array(counts, dtype=np.int64),
        "updated": np.array(updated, dtype=np.int64),
        "scales": np.array(scales, dtype=np.float64),
        "shares": np.array(shares, dtype=np.float32).reshape(len(ids), len(frame.prior)),
        "rows": members[:, 0].astype(np.int64),
        "ordinals": members[:, 1].astype(np.int64),
        "activation": members[:, 2],
        "assigned": members[:, 3].astype(np.int64),
        "passports": {"checked": len(written), "differ": differ},
        "stack": gate.stack(url, epoch["run"]["run_id"]),
    }
    save(found, directory, step)
    return found


def export(url: str, design: dict[str, Any], directory: Path, corpus: str) -> None:
    """The live corpus's export, and beside it each row's add batch (`seqs`) and retire batch (`retiring`, -1: none)."""
    import psycopg

    name = named(live_of(design), design["gate"]["live"])
    topology.export(url, corpus, directory / f"{name}.npz", False)
    with psycopg.connect(url) as conn:
        rows = conn.execute(RETIRING, {"corpus": corpus}).fetchall()
    seqs, retiring = np.array([a for a, _ in rows]), np.array([-1 if r is None else r for _, r in rows])
    np.savez(directory / f"{name}.retiring.npz", seqs=seqs, retiring=retiring)


def bits(a: np.ndarray, b: np.ndarray) -> bool:
    return bool(a.dtype == b.dtype and a.shape == b.shape and a.tobytes() == b.tobytes())


def close(a: np.ndarray, b: np.ndarray) -> bool:
    """Equal as `gate.same` holds the product's and the harness's float sums: a scale is a two-term sum that one
    machine's BLAS fuses (FMA) and another's does not, so it may differ in its last bit."""
    return bool(a.shape == b.shape and all(gate.same(x, y) for x, y in zip(a.tolist(), b.tolist(), strict=True)))


def matched(
    step: dict[str, Any], state: dict[str, Any], panel: dict[str, Any], design: dict[str, Any]
) -> dict[str, bool]:
    """A step against the harness's mark: the frame, the concepts with their counts, their shares and the memberships
    with their activations, bit for bit, the scales within `close`; the latent graph's counts, the cold replay's
    detection and the served run's resolution factors, those the concept count gives."""
    stack, profile = step["stack"], adaptive.analytics_of(design)
    report = {(row["layer"], row["marker"]): row["value"] for row in stack["report"]}

    def pairs(rows: np.ndarray, concepts: np.ndarray, weights: np.ndarray) -> list[tuple[int, int, float]]:
        return sorted(
            zip(rows.tolist(), concepts.tolist(), np.asarray(weights, dtype=np.float64).tolist(), strict=True)
        )

    factors = detect.scaled(profile, panel["concepts"])[:2]
    return {
        "frame": all(bits(step[k], state[k]) for k in ("count", "total", "active"))
        and step["shifts"] == state["shifts"],
        "concepts": bits(step["centroids"], state["centroids"]) and bits(step["counts"], state["chunk_counts"]),
        "anchors": bits(step["shares"], state["shares"]) and close(step["scales"], state["scales"]),
        "members": pairs(step["rows"], step["ordinals"], step["activation"])
        == pairs(state["act_chunk"], state["act_concept"], state["act_weight"]),
        "graph": all(stack["graph"][key] == panel[key] for key in gate.GRAPH),
        "detection": all(gate.same(stack["replay"][key], panel[gate.RUN[key]]) for key in MARKERS),
        "factors": all(
            gate.same(report.get(("supergraph", f"resolution_factor_l{level}")), factor)
            for level, factor in zip((1, 2), factors, strict=True)
        ),
    }


def stamped(before: dict[str, Any] | None, after: dict[str, Any]) -> dict[str, Any]:
    """Live read 1, between two steps: a concept whose stamp moved was pulled or minted into (it holds a membership
    assigned after the earlier step's batch) or lost a member; a centroid that moved without its stamp did so in a
    move of the means. Nothing to read at the first step."""
    if before is None:
        return {"restamped": 0, "unexplained": 0, "drifted": 0, "moves": 0, "holds": True}
    n = len(before["updated"])
    fresh = set(after["ordinals"][after["assigned"] > before["applied"]].tolist())
    left = set(zip(before["rows"].tolist(), before["ordinals"].tolist(), strict=True))
    left -= set(zip(after["rows"].tolist(), after["ordinals"].tolist(), strict=True))
    explained = fresh | {concept for _, concept in left}
    restamped = np.flatnonzero(after["updated"][:n] != before["updated"])
    unexplained = [u for u in restamped.tolist() if u not in explained]
    same = after["updated"][:n] == before["updated"]
    drifted = int(np.sum(same & np.any(after["centroids"][:n] != before["centroids"], axis=1)))
    moves = int(after["shifts"]) - int(before["shifts"])
    holds = not unexplained and (moves > 0 or not drifted)
    return {
        "restamped": len(restamped),
        "unexplained": len(unexplained),
        "drifted": drifted,
        "moves": moves,
        "holds": holds,
    }


def healthy(step: dict[str, Any], n0: float) -> bool:
    """Live read 2: the served run's report holds the three markers of the frame, as the run's columns give them."""
    latent = {row["marker"]: row["value"] for row in step["stack"]["report"] if row["layer"] == "latent"}
    frame = centring.Frame(step["prior"], step["count"], step["total"], step["active"], int(step["shifts"]))
    weight = max(n0 / (n0 + n) if n0 + n else 1.0 for n in frame.count.tolist())
    wanted = {"centring_prior_weight": weight, "centring_pending_drift": frame.drift(n0)}
    wanted["centring_shift_count"] = frame.shifts
    return all(gate.same(latent.get(marker), wanted[marker]) for marker in HEALTH)


def exports(design: dict[str, Any], directory: Path, results: Path) -> dict[str, Any]:
    """The live export against the harness's: its rows (batch ends, documents, titles, text hashes) each equal; the
    rows the stack retired the harness's draw, in one batch between the retired wave's and the next, its documents
    the draw's titles; the rows whose vectors are equal and the largest difference of the rest; the export's hash.
    `equal`: the rows and every vector, so the harness's own arm is the reference."""
    rule, design = design["gate"], live_of(design)
    name = named(design, rule["live"])
    live, base = topology.load(directory, name), topology.load(results, named(design, rule["base"]))
    stream = adaptive.stream_of(design, directory, rule["live"])
    [gone] = [rows for segment in stream.segments for kind, rows in segment.events if kind == "retire"]
    with np.load(directory / f"{named(design, rule['live'])}.retiring.npz") as saved:
        seqs, retiring = saved["seqs"], saved["retiring"]
    bound = adaptive.wave_ends(stream.data, design["waves"])[design["retire"]["after"]]
    batches = set(retiring[retiring >= 0].tolist())
    placed = len(batches) == 1 and seqs[bound - 1] < min(batches) < seqs[bound]
    titles = {str(t) for t in stream.data["titles"][np.unique(stream.data["documents"][gone])]}
    drawn = set(json.loads((results / "retired.json").read_text(encoding="utf-8")))
    rows = {key: bool(key in live and key in base and np.array_equal(live[key], base[key])) for key in ROWS}
    shaped = live["x"].shape == base["x"].shape
    apart = np.abs(live["x"].astype(np.float64) - base["x"]).max(axis=1) if shaped else np.ones(1)
    found = {"rows": rows, "draw": bool(np.array_equal(gone, adaptive.retired(stream.data, design)))}
    found |= {"placed": bool(placed), "titles": titles == drawn}
    found |= {"vectors": {"equal": int(np.sum(apart == 0)) if shaped else 0, "largest": float(apart.max())}}
    found["sha256"] = hashlib.sha256((directory / f"{name}.npz").read_bytes()).hexdigest()
    return found | {"equal": all(rows.values()) and shaped and not apart.any()}


def readings(design: dict[str, Any], results: Path, mine: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The replay's readings at the last step, each within the finalist's range over the gate's seeds, widened by the
    tolerance of `profile`'s on the same stream and mark (`adaptive.tolerance`)."""
    rule, floors = design["gate"], design["rule"]["floors"]
    found, mark = adaptive.results(results), list(rule["steps"].values())[-1]
    arm, base = f"{rule['arm']}@{rule['base']}", f"profile@{rule['base']}"
    read = {}
    for key, floor in rule["readings"].items():
        values = [adaptive.point(found, arm, seed, mark)[key] for seed in rule["seeds"]]
        bases = [adaptive.point(found, base, seed, mark)[key] for seed in rule["seeds"]]
        t = adaptive.tolerance(bases, floors[floor], design["rule"]["quantile"])
        low, high = min(values), max(values)
        read[key] = {
            "value": mine[key],
            "range": [low, high],
            "tolerance": t,
            "holds": low - t <= mine[key] <= high + t,
        }
    return read


def control(design: dict[str, Any], path: Path, directory: Path, results: Path) -> dict[str, Any]:
    """The gate's control and live reads (module docstring), each step's checks with their details."""
    rule, seed, design = design["gate"], design["gate"]["seed"], live_of(design)
    checked = exports(design, directory, results)
    equal = checked["equal"]
    where, arm = (results, f"{rule['arm']}@{rule['base']}") if equal else (directory, f"{rule['arm']}@{rule['live']}")
    replay, exported = where / f"{arm}.{seed}.json", directory / f"{named(design, rule['live'])}.npz"
    if not replay.exists() or (not equal and replay.stat().st_mtime < exported.stat().st_mtime):
        adaptive.grow(design, path, directory, arm, seed)  # a replay older than the export is grown again
    grown = json.loads(replay.read_text(encoding="utf-8"))
    n0 = adaptive.form_of(rule["arm"]).n0
    steps, details, before = {}, {}, None
    for step, mark in rule["steps"].items():
        found = loaded(directory, step)
        index = design["detections"].index(found["stack"]["run"]["seed"])  # the served run's detection seed
        with np.load(where / f"{arm}.{seed}.{mark}.state.npz") as saved:
            state: dict[str, Any] = dict(saved) | {"shifts": int(saved["shifts"])}
        stamps = stamped(before, found)
        steps[step] = matched(found, state, grown["marks"][mark]["panels"][index], design)
        steps[step] |= {
            "stamps": stamps["holds"],
            "health": healthy(found, n0),
            "passports": not found["passports"]["differ"],
        }
        scales = np.abs(found["scales"] - state["scales"]) if found["scales"].shape == state["scales"].shape else None
        differ = (
            None if scales is None else {"differ": int(np.sum(scales > 0)), "largest": float(scales.max(initial=0))}
        )
        details[step] = {"stamps": stamps, "passports": found["passports"], "scales": differ}
        before = found
    last = list(rule["steps"].values())[-1]
    read = None if equal else readings(design, results, adaptive.point(adaptive.results(directory), arm, seed, last))
    passed = all(checked["rows"].values()) and checked["draw"] and checked["placed"] and checked["titles"]
    passed = passed and all(all(c.values()) for c in steps.values())
    passed = passed and any(d["passports"]["checked"] for d in details.values())
    passed = passed and all(r["holds"] for r in (read or {}).values())
    return {
        "exports": checked,
        "reference": arm,
        "steps": steps,
        "details": details,
        "readings": read,
        "passed": passed,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("retire", "snapshot", "export", "control"))
    parser.add_argument("design", type=Path)
    parser.add_argument("dir", type=Path)
    parser.add_argument("rest", nargs="*", help="snapshot: <corpus> <step>; export: <corpus>; control: <results>")
    args = parser.parse_args()
    design = json.loads(args.design.read_text(encoding="utf-8"))
    url = os.environ.get("IG_ADMIN_DATABASE_URL", "")
    wanted = {"retire": 0, "snapshot": 2, "export": 1, "control": 1}[args.command]
    if len(args.rest) != wanted or (args.command in ("snapshot", "export") and not url):
        parser.error(f"{args.command} takes {wanted} more arguments; snapshot and export need IG_ADMIN_DATABASE_URL")
    if args.command == "retire":
        (args.dir / "retired.json").write_text(json.dumps(draw(design, args.dir), indent=1), encoding="utf-8")
    elif args.command == "snapshot":
        found = snapshot(url, args.dir, *args.rest)
        print(
            json.dumps({"shifts": found["shifts"], "passports": found["passports"], "replay": found["stack"]["replay"]})
        )
    elif args.command == "export":
        export(url, design, args.dir, args.rest[0])
    else:
        found = control(design, args.design, args.dir, Path(args.rest[0])) | {
            "provenance": topology.provenance(args.design)
        }
        (args.dir / "gate.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
        print(
            json.dumps({key: found[key] for key in ("exports", "reference", "steps", "readings", "passed")}, indent=1)
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
