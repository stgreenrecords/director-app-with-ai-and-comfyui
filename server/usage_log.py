"""Local CLI counters. Never persist provider output or the contents of a request."""
from __future__ import annotations

from contextlib import contextmanager, closing
from contextvars import ContextVar
import hashlib
import json
import logging
from pathlib import Path
import re
import sqlite3
import time
import uuid

_scope = ContextVar("usage_scope", default=None)
_attempt = ContextVar("usage_attempt", default=None)
FIELDS = ("input", "uncached", "cache_read", "cache_write", "output", "reasoning")
BUILD = hashlib.sha256(b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()[:16]


def new_run():
    return uuid.uuid4().hex


def _label(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,160}", value) else "unknown"


@contextmanager
def scope(project, stage, run_id=None):
    key = hashlib.sha256(str(project).encode()).hexdigest()[:24]
    token = _scope.set((key, _label(stage), _label(run_id or uuid.uuid4().hex)))
    try:
        yield _scope.get()
    finally:
        _scope.reset(token)


def counters(provider, usage):
    def n(key):
        v = usage.get(key)
        return v if type(v) is int and v >= 0 else None
    raw = n("input_tokens")
    if provider == "codex":
        read, write = n("cached_input_tokens"), n("cache_write_input_tokens")
        total = raw
        uncached = raw - read if raw is not None and read is not None and read <= raw else None
    else:
        read, write = n("cache_read_input_tokens"), n("cache_creation_input_tokens")
        uncached = raw
        total = None if None in (raw, read, write) else raw + read + write
    return dict(zip(FIELDS, (total, uncached, read, write, n("output_tokens"), n("reasoning_output_tokens"))))


def capture(provider, stdout):
    row = _attempt.get()
    if row is None or not stdout:
        return
    text = stdout.decode("utf8", errors="replace") if isinstance(stdout, bytes) else stdout
    turns = []
    for line in text.splitlines() if provider == "codex" else [text]:
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        if provider == "codex" and event.get("type") != "turn.completed":
            continue
        usage = event.get("usage")
        turns.append(counters(provider, usage if isinstance(usage, dict) else {}))
    row["turns"] = len(turns)
    for field in FIELDS:
        values = [t[field] for t in turns]
        row[field] = sum(values) if values and None not in values else None


def _db(folder):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    return sqlite3.connect(folder / "assistant-usage.sqlite3", timeout=5)


@contextmanager
def attempt(folder, provider, model, effort, retry):
    parent = _scope.get() or ("unassigned", "other", uuid.uuid4().hex)
    row = dict(project=parent[0], stage=parent[1], run=parent[2], provider=provider, build=BUILD,
               model=_label(model), effort=_label(effort), retry=retry, started=time.time(), result="error", turns=0)
    token = _attempt.set(row)
    start = time.monotonic()
    try:
        yield
        row["result"] = "ok"
    except Exception as exc:
        reason = str(exc).lower()
        if isinstance(exc, TimeoutError) or type(exc).__name__ == "TimeoutExpired":
            row["result"] = "timeout"
            capture(provider, getattr(exc, "stdout", None))
        elif isinstance(exc, FileNotFoundError):
            row["result"] = "cli_missing"
        elif any(k in reason for k in ("rate limit", "usage limit", "quota", "rate_limit")):
            row["result"] = "limit"
        raise
    finally:
        _attempt.reset(token)
        row["elapsed_ms"] = round((time.monotonic() - start) * 1000)
        if folder:
            try:
                with closing(_db(folder)) as db, db:
                    db.execute("CREATE TABLE IF NOT EXISTS calls(project TEXT, payload TEXT)")
                    db.execute("INSERT INTO calls VALUES (?,?)", (row["project"], json.dumps(row)))
            except (OSError, sqlite3.Error):
                logging.warning("Could not save assistant usage.")


def summary(folder, project, group="stage"):
    key = hashlib.sha256(str(project).encode()).hexdigest()[:24]
    totals = {}
    if not (Path(folder) / "assistant-usage.sqlite3").is_file():
        return []
    with closing(_db(folder)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='calls'").fetchone():
            return []
        for (raw,) in db.execute("SELECT payload FROM calls WHERE project=?", (key,)):
            row = json.loads(raw)
            name = row[group] if group in ("run", "stage") else "total"
            entry = totals.setdefault(name, dict(name=name, calls=0, failed=0, retries=0, elapsed_ms=0,
                                                 started=row["started"], profiles=[], stages=[], outcomes={},
                                                 known={k: 0 for k in FIELDS}, **dict.fromkeys(FIELDS)))
            entry["started"] = min(entry["started"], row["started"])
            profile = [row["provider"], row["model"], row["effort"]]
            if profile not in entry["profiles"]:
                entry["profiles"].append(profile)
            if row["stage"] not in entry["stages"]:
                entry["stages"].append(row["stage"])
            results = entry["outcomes"]
            results[row["result"]] = results.get(row["result"], 0) + 1
            entry["calls"] += 1
            entry["failed"] += row["result"] != "ok"
            entry["retries"] += int(bool(row["retry"]))
            entry["elapsed_ms"] += row["elapsed_ms"]
            for k in FIELDS:
                if row.get(k) is not None:
                    entry[k] = (entry[k] or 0) + row[k]
                    entry["known"][k] += 1
    return list(totals.values())
