"""Observe a Codex session and resume a verified checkpoint on its Orca worktree."""

import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import UUID

from session import ROOT, ROUTES, SUPPORT, identifier, session_budget, state_path


@dataclass(frozen=True)
class Usage:
    tokens: int
    window: int | None


class Rollout:
    def __init__(self, stream, thread, worktree):
        self.stream = stream
        self.active_turn = None
        self.usage = None
        self.completed = None
        header = json.loads(stream.readline())
        meta = header.get("payload", {})
        if (header.get("type") != "session_meta" or meta.get("id") != thread
                or Path(meta.get("cwd", "")).resolve() != worktree):
            raise ValueError("The Codex log belongs to another session or checkout.")

    def update(self):
        while True:
            start = self.stream.tell()
            line = self.stream.readline()
            if not line.endswith(b"\n"):
                self.stream.seek(start)
                return
            event = json.loads(line)
            payload = event.get("payload", {})
            if event.get("type") == "compacted":
                self.usage = None
            if event.get("type") != "event_msg":
                continue
            kind = payload.get("type")
            if kind == "task_started":
                self.active_turn = payload.get("turn_id")
                self.usage = None
                self.completed = None
            elif kind == "token_count" and self.active_turn:
                info = payload.get("info") or {}
                tokens = (info.get("last_token_usage") or {}).get("total_tokens")
                window = info.get("model_context_window")
                if type(tokens) is int and tokens >= 0:
                    self.usage = Usage(tokens, window if type(window) is int and window > 0 else None)
            elif kind == "task_complete" and self.active_turn and payload.get("turn_id") == self.active_turn:
                self.completed = (self.active_turn, self.usage)
                self.active_turn = None
            elif kind in ("turn_aborted", "task_aborted"):
                self.active_turn = None
                self.usage = None
                self.completed = None


def checkpoint(path, thread, turn):
    labels = {}
    with path.open(encoding="utf-8") as source:
        for label, value in re.findall(r"^\*\*([^*]+)\*\* ([^\n]+)$", source.read(8193), re.M):
            if label in labels:
                raise ValueError(f"Duplicate checkpoint field: {label}")
            labels[label] = value
    if labels.get("Sessão de origem") != thread or labels.get("Turno de origem") != turn:
        return None
    for label in ("Etapa e resultado", "Verificação", "Próxima ação"):
        if not labels.get(label, "").strip():
            raise ValueError(f"Missing checkpoint field: {label}")
    profile = re.fullmatch(r"([a-z0-9][a-z0-9_-]{0,79}) · (\d+) · ([a-z]+)", labels.get("Perfil", ""))
    if not profile or int(profile[2]) <= 0 or profile[3] not in ROUTES:
        raise ValueError("The checkpoint must include a profile ID, revision and task.")
    return profile.groups()


def launch(args, turn, profile):
    git_path = subprocess.check_output([
        "git", "rev-parse", "--path-format=absolute", "--git-path", "rogp-context-rotation"
    ], cwd=ROOT, text=True).strip()
    receipts = Path(git_path)
    receipts.mkdir(mode=0o700, exist_ok=True)
    reservation = receipts / f"{args.thread}.json"
    try:
        with reservation.open("x", encoding="utf-8") as receipt:
            json.dump({"status": "reserved", "turn": turn, "checkpoint": args.checkpoint}, receipt)
    except FileExistsError:
        return "launch_already_reserved"

    entity, revision, task = profile
    result = subprocess.run([
        sys.executable, str(SUPPORT / "tools/session.py"), "prepare", args.task,
        "--resume", args.checkpoint, "--goal", args.goal, "--agent", "codex",
        "--profile-id", entity, "--profile-revision", revision, "--profile-task", task,
    ], cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        return "launch_unverified"
    response = json.loads(result.stdout)
    started = response.get("result", {}).get("launch", {})
    delivery = started.get("prompt", {}).get("outcome")
    if response.get("ok") is not True or delivery not in ("journaled", "handed-to-terminal"):
        return "launch_unverified"
    confirmed = reservation.with_suffix(".confirmed.json")
    with confirmed.open("x", encoding="utf-8") as receipt:
        json.dump({"checkpoint": args.checkpoint, "turn": turn, "delivery": delivery,
                   "handle": started.get("outcome", {}).get("handle")}, receipt)
    return "successor_started"


def observe(args, stream):
    rollout = Rollout(stream, args.thread, ROOT)
    path = state_path(f"state/{args.checkpoint}.md")
    opened = os.fstat(stream.fileno())
    previous = None
    while True:
        current = args.rollout.stat()
        if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino) or current.st_size < stream.tell():
            raise ValueError("The monitored log was replaced or truncated.")
        rollout.update()
        turn, usage = rollout.completed or (None, rollout.usage)
        budget = session_budget(usage.tokens if usage else None, usage.window if usage else None)
        status = "observing"
        if budget["acao"] in ("registrar_e_rotacionar", "rotacao_necessaria"):
            status = "waiting_for_turn" if not turn else "waiting_for_checkpoint"
            profile = checkpoint(path, args.thread, turn) if turn and path.is_file() else None
            if profile:
                status = "ready_to_resume"
                # Apply only after the most recent event and a complete, bound checkpoint.
                if args.apply and stream.tell() == args.rollout.stat().st_size:
                    status = launch(args, turn, profile)
        report = {"status": status, "turn": turn or rollout.active_turn, **budget}
        if report != previous:
            print(json.dumps(report), flush=True)
            previous = report
        if not args.watch or status in {"successor_started", "launch_unverified", "launch_already_reserved"}:
            return int(status == "launch_unverified")
        time.sleep(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rollout", type=Path)
    parser.add_argument("--thread", required=True, type=lambda text: str(UUID(text)))
    parser.add_argument("--checkpoint", required=True, type=identifier)
    parser.add_argument("--task", default="prepare-session")
    parser.add_argument("--goal", required=True)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        with args.rollout.open("rb") as stream:
            return observe(args, stream)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Context monitor unavailable: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
