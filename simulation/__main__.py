"""CLI: python -m simulation {list,show,validate,run,foundry-export,foundry-check}."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import brain, foundry
from .channels import DryRunTransport, MailpitTransport, WorkbenchClient
from .personas import load_all, load_cast, resolve, system_prompt
from .runner import run_cast


def _env(name: str, default: str) -> str:
    return os.environ.get(name) or default


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m simulation", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="personas in the library")
    show = sub.add_parser("show", help="a persona's resolved system prompt")
    show.add_argument("persona")
    sub.add_parser("validate", help="load every persona and the cast")
    run = sub.add_parser("run", help="drive the cast through intake and the workbench")
    run.add_argument("--cast-file", type=Path, help="cast YAML (default simulation/cast.yaml or $SIM_CAST)")
    run.add_argument("--cast", action="append", default=[], metavar="SEAT=PERSONA[@VERSION]",
                     help="swap who fills a seat, e.g. --cast adjuster=rushed-adjuster (repeatable)")
    run.add_argument("--seat", action="append", help="only these seats (repeatable)")
    run.add_argument("--claim", help="override the cast's claim id")
    run.add_argument("--turns", type=int, default=1, help="messages per external persona")
    run.add_argument("--ai", choices=["offline", "gateway"], default=_env("SIM_AI", "offline"))
    run.add_argument("--dry-run", action="store_true", help="send nothing; internal seats are skipped")
    run.add_argument("--api", default=_env("API_BASE_URL", "http://localhost:8000"))
    run.add_argument("--out", type=Path, help="also append transcript JSONL here")
    sub.add_parser("foundry-export", help="regenerate simulation/foundry/agents/*.agent.json")
    sub.add_parser("foundry-check", help="fail if any committed Foundry definition is stale")
    args = p.parse_args(argv)

    if args.cmd == "list":
        for persona in load_all().values():
            print(f"{persona.ref:38} {persona.kind:8} {persona.role:16} {persona.channel:5} tier-{persona.tier}")
        return 0
    if args.cmd == "show":
        print(system_prompt(resolve(args.persona)))
        return 0
    if args.cmd == "validate":
        library = load_all()
        cast = load_cast()
        for ref in cast.seats.values():
            resolve(ref)
        print(f"ok: {len(library)} personas, cast seats {sorted(cast.seats)}")
        return 0
    if args.cmd == "foundry-export":
        for path in foundry.export():
            print(path)
        return 0
    if args.cmd == "foundry-check":
        stale = foundry.stale()
        if stale:
            print(f"stale Foundry definitions: {stale}; run python -m simulation foundry-export", file=sys.stderr)
            return 1
        print("ok")
        return 0

    cast = load_cast(args.cast_file, args.cast)
    if args.claim:
        cast.claim_id = args.claim
    if args.dry_run:
        transport, workbench = DryRunTransport(), None
    else:
        transport = MailpitTransport(_env("MAILPIT_SMTP_HOST", "localhost"), int(_env("MAILPIT_SMTP_PORT", "1025")),
                                     _env("MAILPIT_BASE_URL", "http://localhost:8025"))
        workbench = WorkbenchClient(args.api)
    sink = args.out.open("a") if args.out else None
    run_id = None
    for record in run_cast(cast, brain.make(args.ai), transport=transport, workbench=workbench, turns=args.turns,
                           seats=args.seat):
        run_id = record["run_id"]
        line = json.dumps(record, default=str)
        print(line)
        if sink:
            sink.write(line + "\n")
    if run_id:
        print(json.dumps({"event": "summary", "run_id": run_id, "delivered_to_intake": transport.delivered(run_id)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
