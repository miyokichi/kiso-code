"""Small reproducible coding probes. Never execute model-generated code."""

from __future__ import annotations

import copy
import hashlib
import statistics
import tempfile
from pathlib import Path

from .agent import Agent
from .config import BACKENDS, Config, loopback_url
from .engine import Options
from .permissions import Policy
from .providers import Script
from .types import Call, Reply
from .util import KisoError, dumps, number, split_list, terminal


def cases(i):
    code = hashlib.sha256(f"kiso-v1-{i}".encode()).hexdigest()[:10]
    ms = str(2000 + i * 100)
    return [
        (
            "lookup",
            "Read build.txt and return just its build ID, without quotes.",
            {"build.txt": "build_id=" + code + "\n"},
            None,
            code,
        ),
        (
            "edit",
            "Read calc.py. Fix the addition bug by changing just the minus sign to a plus sign. Preserve all other bytes.",
            {"calc.py": "def add(a, b):\n    return a - b\n"},
            ("calc.py", "a - b", "a + b"),
            None,
        ),
        (
            "multi",
            "Read policy.txt and client.ini. Set timeout_ms in client.ini to the number of milliseconds required by policy.txt. Change the digits only.",
            {
                "policy.txt": f"Required timeout_ms = {ms}\n",
                "client.ini": "[api]\ntimeout_ms=1500\nattempts=2\n",
            },
            ("client.ini", "1500", ms),
            None,
        ),
    ]


def fixture(files, edit, answer):
    steps = [Reply(calls=[Call("Read", {"file_path": n})]) for n in files]
    if edit:
        name, old, new = edit
        steps.append(
            Reply(calls=[Call("Edit", {"file_path": name, "old_string": old, "new_string": new})])
        )
    return Script([*steps, answer or "done"])


def trial(
    route, case, *, scripted=False, max_turns=8, cap=None, tuning="auto", deny=(), guided=False
):
    name, prompt, files, edit, answer = case
    with tempfile.TemporaryDirectory(prefix="kiso-bench-") as tmp:
        base = Path(tmp)
        root = base / "task"
        root.mkdir()
        # Ensure a caller-supplied temp dir inside another git repository
        # never expands this task's allowed workspace.
        (root / ".git").mkdir()
        (root / ".git/HEAD").touch()
        for f, content in files.items():
            (root / f).write_bytes(content.encode())
        c = Config.load(root, home=base / "state", bare=True, restricted=True, env_file=False)
        tools = "Read,Edit" if edit else "Read"
        policy = Policy(
            c, mode="dontAsk", tools=tools, allow=[f"Edit(/{edit[0]})"] if edit else [], deny=deny
        )
        opts = Options(
            persist=False,
            max_turns=max_turns,
            max_depth=0,
            max_budget=cap,
            disable_slash=True,
            strict_mcp=True,
            tuning=tuning,
            required_tools=tools.split(",") if guided else [],
            auto_compact=0,
        )
        provider = fixture(files, edit, answer) if scripted else None
        with Agent(c, route=route, provider=provider, options=opts, policy=policy) as agent:
            res = agent.query(prompt, manual=False)
            reads = set(agent.files.seen)
        expected = dict(files)
        if edit:
            path, old, new = edit
            expected[path] = files[path].replace(old, new)
        correct = all((root / f).read_bytes() == v.encode() for f, v in expected.items())
        if res.is_error:
            status = res.subtype
        elif res.permission_denials:
            status = "denied"
        elif not all(root.resolve() / f in reads for f in files) or res.tool_successes.get(
            "Read", 0
        ) < len(files):
            status = "missing_read"
        elif not correct or (answer is not None and res.result.strip() != answer):
            status = "wrong_result"
        else:
            status = "passed"
        u = res.usage
        return {
            "case": name,
            "status": status,
            "turns": res.num_turns,
            "duration_ms": res.duration_ms,
            "api_ms": res.duration_api_ms,
            "input_tokens": u.input_tokens
            + u.cache_read_input_tokens
            + u.cache_creation_input_tokens,
            "output_tokens": u.output_tokens,
            "estimated": u.estimated,
            "cost_usd": res.total_cost_usd,
        }


def benchmarks(c, ns):
    from .cli import make_route

    runs = number(ns.bench_runs, "bench runs", minimum=1, maximum=10, integer=True)
    turns = number(
        ns.max_turns if ns.max_turns is not None else 8,
        "max turns",
        minimum=1,
        maximum=50,
        integer=True,
    )
    cap = (
        number(ns.max_budget_usd, "max budget", minimum=1e-9)
        if ns.max_budget_usd is not None
        else None
    )
    if ns.script or ns.demo or ns.verify or ns.verify_command or ns.auto_route:
        raise KisoError(
            "Use bench fixture for the offline self-test. Verification and routing are fixed."
        )
    if ns.prompt and any((ns.backend, ns.model, ns.base_url, ns.api_key_env is not None)):
        raise KisoError("Use profiles as positional targets or one explicit --backend, not both")
    if not ns.backend and any((ns.model, ns.base_url, ns.api_key_env is not None)):
        raise KisoError("Specify --backend together with individual connection options")
    targets = ns.prompt or ([None] if ns.backend else ["fixture"])
    if len(targets) > 12:
        raise KisoError("Compare up to 12 targets")
    routes = []
    for target in targets:
        opts = copy.copy(ns)
        if target == "fixture":
            opts.backend = "demo"
        elif target in BACKENDS or target in c.data.get("profiles", {}):
            opts.backend = target
        elif target:
            if not c.qualified(target):
                raise KisoError("Choose a profile name or backend:model")
            opts.model = target
        r = make_route(c, opts)
        if r.backend == "script" or (r.backend == "demo" and target != "fixture"):
            raise KisoError("Use bench fixture to run scripted probes")
        if target != "fixture" and not loopback_url(r.base) and not ns.allow_remote_bench:
            raise KisoError(
                "Remote benchmarks may incur charges. Set --allow-remote-bench for external model requests."
            )
        if cap and r.prices is None:
            raise KisoError("Set prices for every target before a budgeted benchmark")
        routes.append((target == "fixture", r))
    report = {
        "suite": "kiso-v1",
        "runs": runs,
        "guided": ns.bench_guided,
        "tuning": ns.tuning,
        "targets": [],
    }
    spent = 0
    denied = split_list([c.data.get("permissions", {}).get("deny", []), ns.deny])
    for scripted, r in routes:
        rows = []
        for i in range(runs):
            for case in cases(i):
                if cap and spent >= cap:
                    row = {"case": case[0], "status": "budget_exhausted", "cost_usd": 0}
                else:
                    row = trial(
                        r,
                        case,
                        scripted=scripted,
                        max_turns=turns,
                        cap=cap - spent if cap else None,
                        tuning=ns.tuning,
                        deny=denied,
                        guided=ns.bench_guided,
                    )
                rows.append({"run": i + 1, **row})
                spent += row["cost_usd"] or 0.0
        costs = [x["cost_usd"] for x in rows]
        times = [x["duration_ms"] for x in rows if "duration_ms" in x]
        passed = sum(x["status"] == "passed" for x in rows)
        report["targets"].append(
            {
                "model": "fixture (scripted)" if scripted else r.name,
                "passed": passed,
                "total": len(rows),
                "pass_rate": round(passed / len(rows), 4),
                "median_ms": statistics.median(times) if times else None,
                "tokens": sum(x.get("input_tokens", 0) + x.get("output_tokens", 0) for x in rows),
                "cost_usd": None if None in costs else sum(costs),
                "cases": rows,
            }
        )
    if ns.output_format != "text":
        print(dumps(report))
    else:
        print("Kiso bench  ·  kiso-v1  ·  " + ("必須ツールあり" if ns.bench_guided else "通常"))
        print("モデル                   成功数    中央値(ms)   トークン   推定 USD")
        for entry in report["targets"]:
            cost = entry["cost_usd"]
            fees = "不明" if cost is None else f"{cost:.6f}"
            print(
                terminal(
                    f"{entry['model']:<23} {entry['passed']}/{entry['total']}       {entry['median_ms']!s:<10}  {entry['tokens']:<9}  {fees}"
                )
            )
            for row in entry["cases"]:
                if row["status"] != "passed":
                    print(terminal(f"  {row['case']} #{row['run']}  {row['status']}"))
        if any(s for s, _ in routes):
            print("fixture は固定応答で採点を検査します。実モデルの性能値には含めません。")
    return int(any(t["passed"] != t["total"] for t in report["targets"]))
