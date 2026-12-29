"""Terminal console and a line-delimited machine representation of the same commands."""

import argparse
import json
import os
import shutil
import sys
import textwrap
from pathlib import Path

from .control import Platform
from .runtime import Unavailable

HELP = [
    "deploy APP VERSION [LIMIT]   preview a healthy candidate",
    "drill APP VERSION            preview a failed health check",
    "start APP   stop APP         preview a change in desired state",
    "rollback APP                 preview the previous healthy release",
    "confirm PLAN                 approve one exact numbered plan",
    "route APP                    make a health-checked HTTP request",
    "status   reconcile           inspect or repair the two services",
    "history   incidents   audit  inspect operation and health records",
    "quit                         close owned services and save targets",
]


def render(report, width):
    width = max(32, min(width, 100))
    lines = []

    def line(text=""):
        lines.extend(textwrap.wrap(text, width, subsequent_indent="  ") or [""])

    rule = "─" * width
    line("CLOUDSTATION   /   Operations console")
    line("Local · 127.0.0.1     Catalog and Forecast · v1 / v2")
    line(rule)
    for name, info in report["apps"].items():
        desired = f"v{info['version']}" if info["running"] else "off"
        version = info["observed_version"]
        actual = f"v{version}" if version else "—"
        line(f"{name.upper()}   desired {desired}   observed {actual}   {info['observed']}")
        sample = next(
            (x for x in report["log"] if x["app"] == name and x["kind"] == "request"), None
        )
        ms = f"{sample['ms']:.2f} ms" if sample else "—"
        line(f"{info['endpoint'] or 'offline'}   limit {info['n']}   prior {info['prior'] or '—'}")
        line(f"Requests {info['requests']}    errors {info['errors']}    last {ms}")
        line()
    line(rule)
    line("RECENT PLANS   /   confirm <id> to approve a preview")
    if not report["plans"]:
        line("Try deploy catalog 1")
    for plan in report["plans"][:5]:
        line(f"#{plan['id']}  {plan['app']}  {plan['action']} v{plan['version']}  {plan['state']}")
    line(rule)
    line("INCIDENTS")
    incidents = [x for x in report["log"] if x["kind"] == "incident"]
    if not incidents:
        line("No incidents recorded in the retained window.")
    for item in incidents[:3]:
        line(f"{item['stamp']}   {item['app']}   {item['detail']}")
    line(rule)
    line("rollback APP   ·   route APP   ·   help   ·   quit")
    return "\n".join(lines)


def dispatch(platform, text):
    if len(text) > 100 or not text.isascii():
        raise ValueError("invalid input")
    match text.split():
        case ["help"]:
            return HELP
        case ["deploy" as action, app, version] | ["drill" as action, app, version]:
            return platform.preview(app, version=int(version), fault=action == "drill")
        case ["deploy", app, version, limit]:
            return platform.preview(app, version=int(version), limit=int(limit))
        case [("start" | "stop" | "rollback") as action, app]:
            return platform.preview(app, action)
        case ["confirm", pid]:
            return platform.confirm(int(pid))
        case ["route", app]:
            return platform.route(app)
        case ["reconcile"]:
            platform.reconcile()
            return platform.status()
        case ["status"]:
            return platform.status()
        case ["history"]:
            return platform.status()["plans"]
        case ["incidents"]:
            return [e for e in platform.status()["log"] if e["kind"] == "incident"]
        case ["audit"]:
            return platform.status()["log"]
        case _:
            raise ValueError("unknown command, enter help")


def present(value, width):
    """Format operator output without truncating an approval binding."""
    width = max(32, min(width, 100))
    lines = []

    def line(text):
        lines.extend(textwrap.wrap(text, width, subsequent_indent="  ") or [""])

    if isinstance(value, list):
        if not value:
            line("No retained entries.")
        for item in value:
            if isinstance(item, str):
                line(item)
            elif "action" in item:
                line(
                    f"#{item['id']}   {item['created']}   {item['app']}   "
                    f"{item['action']} v{item['version']}   {item['state']}"
                )
            else:
                ms = f"   {item['ms']:.2f} ms" if item["ms"] is not None else ""
                line(f"{item['stamp']}   {item['app']}   {item['kind']}   {item['detail']}{ms}")
    elif "error" in value:
        line("Could not continue · " + value["error"])
    elif "action" in value:
        line(f"PLAN #{value['id']}    {value['state'].upper()}")
        line(
            f"{value['action']}   {value['app']} v{value['version']}   "
            f"limit {value['n']}   generation {value['generation']}"
        )
        if value["fault"]:
            line("DRILL · candidate will return an unhealthy response")
        line("SHA-256   " + value["digest"])
        if value["state"] == "preview":
            line(f"To approve this exact plan, enter confirm {value['id']}")
        else:
            line(value["reason"])
    elif "app" in value:
        line(f"HTTP 200   {value['app']} v{value['version']}   worker {value['pid']}")
        line("  ·  ".join(value.get("items", value.get("outlook", []))))
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Launch the local Cloudstation operator console")
    parser.add_argument("--json", action="store_true", help="one JSON object per input command")
    args = parser.parse_args()
    width = shutil.get_terminal_size().columns
    with Platform(Path.cwd() / ".scratch" / "cloudstation") as platform:
        if args.json:
            print(json.dumps({"controller": os.getpid()}), flush=True)
        else:
            print(render(platform.status(), width))
        while True:
            if not args.json:
                print("station › ", end="", flush=True)
            command = sys.stdin.readline(102)
            if not command or command.strip() == "quit" or len(command) > 101:
                break
            width = shutil.get_terminal_size().columns
            try:
                response = dispatch(platform, command.strip())
            except (ValueError, Unavailable) as error:
                response = {"error": str(error)}
            if args.json:
                print(json.dumps(response), flush=True)
            elif command.strip() in ("status", "reconcile"):
                print(render(response, width))
            else:
                print(present(response, width))
                if command.startswith("confirm "):
                    print(render(platform.status(), width))
    receipt = dict(
        children=[p.pid for p in platform.children],
        reaped=all(p.poll() is not None for p in platform.children),
    )
    if args.json:
        print(json.dumps(receipt), flush=True)
    elif receipt["reaped"]:
        print("All owned services stopped. Desired state saved.")


if __name__ == "__main__":
    main()
