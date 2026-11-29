"""Waits for a click on one notification, outside the hub (plan desktop-notifications 5.2).

The hub starts this as a transient systemd user unit (`systemd-run --user`), so a `gaifa restart` doesn't kill it
and the notification's buttons keep working however long it stays (the day's list stays until closed). It runs
`notify-send --print-id --activation-token-fd=…` with the actions, tells the hub the server's id
(`POST /api/desktop/notes/{ref}` `{event: "shown", id}`) and, once the notification closes, what was chosen, its
route and the activation token for the click (`{event: "closed", action, route, token}`). The hub opens the page
(a hub restarted since knows the route from this message); if the hub doesn't answer, a click opens the page here,
in the desktop session. Standard library only.

    python waiter.py --hub http://127.0.0.1:7000 --ref <ref> --route '#/calendar' -- notify-send …
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

OPEN_ACTIONS = ("default", "open")


def post(hub: str, ref: str, body: dict, timeout: float = 5) -> bool:
    req = urllib.request.Request(f"{hub.rstrip('/')}/api/desktop/notes/{ref}", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300
    except OSError:
        return False


def run(args: argparse.Namespace, cmd: list[str], post_fn=post, opener=None) -> dict:
    r_tok, w_tok = os.pipe()
    cmd = [*cmd[:1], f"--activation-token-fd={w_tok}", *cmd[1:]]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, pass_fds=(w_tok,), text=True)
    os.close(w_tok)
    assert p.stdout is not None
    first = p.stdout.readline().strip()
    nid = int(first) if first.isdigit() else None
    post_fn(args.hub, args.ref, {"event": "shown", "id": nid})
    rest = p.stdout.read().strip()
    p.wait()
    with os.fdopen(r_tok, "rb") as f:
        token = f.read().decode(errors="replace").strip() or None
    action = rest.splitlines()[-1].strip() if rest else None
    told = post_fn(args.hub, args.ref, {"event": "closed", "id": nid, "action": action, "route": args.route, "token": token})
    opened = None
    if not told and action in OPEN_ACTIONS and args.route:
        if opener is None:
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
            from utils.desktop.session import open_url as opener   # noqa: PLC0415
        opened = opener(f"{args.hub.rstrip('/')}/{args.route}", token)
    return {"id": nid, "action": action, "token": token, "told": told, "opened": opened, "code": p.returncode}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "--" not in argv:
        print("usage: waiter.py --hub URL --ref REF [--route '#/…'] -- notify-send …", file=sys.stderr)
        return 2
    i = argv.index("--")
    ap = argparse.ArgumentParser()
    ap.add_argument("--hub", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--route")
    args = ap.parse_args(argv[:i])
    out = run(args, argv[i + 1:])
    return 0 if out["code"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
