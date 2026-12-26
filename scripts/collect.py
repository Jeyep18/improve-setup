"""Extract the user's own messages and tool-failure counts from T3 Code's thread database (read-only)."""
import argparse
import collections
import datetime as dt
import json
import pathlib
import re
import sqlite3
import sys
import urllib.parse

HOME = pathlib.Path.home()
DB = HOME / ".t3/userdata/statev2.sqlite"
LEDGER = HOME / ".agents/improve-setup/ledger.jsonl"
PREFIX = "orchestration_v2_projection_"
HUMAN_SOURCES = {"web", "mobile"}
FIRST_RUN_DAYS = 30
FILE_CHARS = 45_000
MESSAGE_CHARS = 500
REPLY_CHARS = 160
QUOTE_CHARS = 90

INJECTED = re.compile(
    r"<(assistant_citations|t3_context|system-reminder|task-notification)\b.*?</\1>", re.S
)
QUOTE = re.compile(r"\[Assistant quote\]\(t3-citation://[^)\s]*?[?&]text=([^&)\s]*)[^)\s]*\)")
REFERENCE = re.compile(r"\]\(t3-(?:context|thread|citation)://[^)\s]*\)")
SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\b(?:sk|pk|rk|gh[oprsu]|hf|GOCSPX|github_pat|glpat|xox[abps]|npg|whsec)[-_][A-Za-z0-9_-]{12,}"),
    re.compile(r"\bre_[A-Za-z0-9_]{12,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    re.compile(r"(?<=://)[^\s/@:]*:[^\s/@]+(?=@)"),
    re.compile(r"(?i)\b((?:bearer|basic) )[A-Za-z0-9._~+/=-]{12,}"),
    re.compile(
        r"""(?i)\b((?:[a-z0-9]+[_-])*(?:password|passwd|passphrase|secret|token|api[ _-]?key)["']?\s*(?:[:=]|\bis\b)\s*)"""
        r"""(?:"[^"]+"|'[^']+'|(?=[^\s,;]*[\d_=])[^\s,;]{4,}|(?<=[:=])[^\s,;]{4,}|(?<=[:=]\s)[^\s,;]{4,})"""
    ),
]


def shorten_quote(match):
    return f'[quoting: "{clip(redact(urllib.parse.unquote_plus(match.group(1))), QUOTE_CHARS)}"]'


def redact(text):
    for pattern in SECRETS:
        text = pattern.sub(lambda m: (m.group(1) if m.lastindex else "") + "[redacted]", text)
    return text


def clean(text):
    text = redact(REFERENCE.sub("]", QUOTE.sub(shorten_quote, INJECTED.sub("", text))))
    return re.sub(r"\s+", " ", text).strip()


def clip(text, limit):
    return text if len(text) <= limit else text[:limit] + " […]"


def is_human(message):
    return (
        message["role"] == "user"
        and message.get("createdBy") == "user"
        and message.get("creationSource") in HUMAN_SOURCES
        and "idleCompaction" not in message
    )


def read_ledger(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8-sig").splitlines() if line.strip()]


def utc_bound(value):
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def default_since(ledger):
    runs = [entry["through"] for entry in ledger if entry["type"] == "run"]
    if runs:
        return max(runs)
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=FIRST_RUN_DAYS)).isoformat()


def connect(path):
    db = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30)
    db.execute("pragma query_only = 1")
    return db


def popup_answers(item):
    asked = item.get("questionAnswer") or {}
    for key, answer in asked.get("answers", {}).items():
        question = clip(clean(asked.get("questionTextById", {}).get(key, key)), QUOTE_CHARS)
        answer = clean("; ".join(answer) if isinstance(answer, list) else answer)
        if answer:
            yield f'[asked: "{question}"] {answer}'


def collect(db, since, until):
    threads = {
        row[0]: {"title": clean(row[1] or ""), "project": clean(row[2] or "unknown")}
        for row in db.execute(
            f"select t.thread_id, t.title, p.title from {PREFIX}threads t "
            "left join projection_projects p on p.project_id = t.project_id"
        )
    }
    runs = dict(db.execute(f"select run_id, provider from {PREFIX}runs"))
    messages = collections.defaultdict(list)
    last_reply = {}
    for thread_id, run_id, created, payload in db.execute(
        f"select thread_id, run_id, created_at, payload_json from {PREFIX}messages "
        "where created_at < ? order by created_at, message_id",
        (until,),
    ):
        message = json.loads(payload)
        if message["role"] == "assistant":
            last_reply[thread_id] = message["text"]
        elif created >= since and is_human(message):
            text = clean(message["text"])
            if text:
                messages[thread_id].append(
                    {
                        "at": created,
                        "provider": runs.get(run_id, "?"),
                        "text": text,
                        "before": clean(last_reply.get(thread_id, ""))[-REPLY_CHARS:],
                    }
                )
    stats = {name: collections.Counter() for name in ("failures", "claude skill calls", "errors", "runs", "stops")}
    failed_in = collections.defaultdict(set)
    for provider, status, count in db.execute(
        f"select provider, status, count(*) from {PREFIX}runs where requested_at >= ? and requested_at < ? group by 1, 2",
        (since, until),
    ):
        stats["runs"][f"{provider} {status}"] = count
    for thread_id, kind, status, updated, payload in db.execute(
        f"select thread_id, type, status, updated_at, payload_json from {PREFIX}turn_items "
        "where updated_at >= ? and updated_at < ? and (status = 'failed' or type = 'user_input_request' or json_extract(payload_json, '$.exitCode') != 0 or type = 'run_interrupt_request' "
        "or (type = 'dynamic_tool' and json_extract(payload_json, '$.toolName') = 'Skill'))",
        (since, until),
    ):
        item = json.loads(payload)
        if kind == "run_interrupt_request":
            stats["stops"][threads.get(thread_id, {}).get("title", thread_id)] += 1
        elif kind == "user_input_request":
            for text in popup_answers(item):
                provider = runs.get(item.get("runId"), "?")
                messages[thread_id].append({"at": updated, "provider": provider, "text": text, "before": ""})
        elif kind == "error":
            stats["errors"][item.get("title") or "untitled"] += 1
        elif status == "failed" or item.get("exitCode"):
            signature = failure_signature(kind, item)
            stats["failures"][signature] += 1
            failed_in[signature].add(thread_id)
        else:
            stats["claude skill calls"][(item.get("input") or {}).get("skill", "?")] += 1
    for items in messages.values():
        items.sort(key=lambda message: message["at"])
    stats["failures"] = collections.Counter(
        {f"[{len(failed_in[name])} threads] {name}": count for name, count in stats["failures"].items()}
    )
    return threads, messages, stats


def failure_signature(kind, item):
    output = item.get("output") or item.get("diffStr") or ""
    text = clean(output if isinstance(output, str) else json.dumps(output))
    known = re.search(
        r"\w*(?:Error|Exception)\b: [^\\]{0,70}|command not found|is not recognized|timed out|No such file[^\\]{0,40}|"
        r"target content not found|File does not exist|File has not been read yet|database is locked",
        re.sub(r"^Error: (?:Exit code \d+ ?)?", "", text),
    )
    return f"{item.get('toolName') or kind}: {known.group(0) if known else clip(text, 70)}"


def render(threads, messages):
    ordered = sorted(messages.items(), key=lambda pair: (threads[pair[0]]["project"], pair[1][0]["at"]))
    for thread_id, items in ordered:
        info = threads[thread_id]
        lines = [f"\n## {info['project']} / {info['title']}  ({thread_id})"]
        for item in items:
            if item["before"] and len(item["text"]) > 25:
                lines.append(f"  (agent ended: …{item['before']})")
            lines.append(f"- {item['at'][:16]} {item['provider']}: {clip(item['text'], MESSAGE_CHARS)}")
        yield "\n".join(lines) + "\n"


def write_parts(out, blocks):
    parts, current = [], ""
    for block in blocks:
        if current and len(current) + len(block) > FILE_CHARS:
            parts.append(current)
            current = ""
        current += block
    if current:
        parts.append(current)
    for index, part in enumerate(parts, 1):
        (out / f"messages-{index:02}.txt").write_text(part, "utf-8")
    return len(parts)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=pathlib.Path, required=True, help="empty directory for the message files")
    parser.add_argument("--since", help="ISO date; defaults to the end of the last recorded run")
    parser.add_argument("--until", help="ISO date; defaults to now")
    parser.add_argument("--db", type=pathlib.Path, default=DB)
    parser.add_argument("--ledger", type=pathlib.Path, default=LEDGER)
    args = parser.parse_args()

    ledger = read_ledger(args.ledger)
    since = utc_bound(args.since or default_since(ledger))
    until = utc_bound(args.until or dt.datetime.now(dt.timezone.utc).isoformat())
    args.out.mkdir(parents=True, exist_ok=True)
    if any(args.out.iterdir()):
        sys.exit(f"{args.out} is not empty")

    if not args.db.exists():
        sys.exit(f"T3 Code's database was not found: {args.db}")
    db = connect(args.db)
    try:
        threads, messages, stats = collect(db, since, until)
    except (sqlite3.OperationalError, KeyError) as error:
        sys.exit(f"T3 Code's database no longer matches this script: {error!r}")
    finally:
        db.close()

    parts = write_parts(args.out, render(threads, messages))
    print(f"since {since}  through {until}")
    print(f"{sum(map(len, messages.values()))} messages from the user in {len(messages)} threads, {parts} files in {args.out}")
    for name, counter in stats.items():
        print(f"\n{name}:")
        for label, count in counter.most_common(25):
            print(f"  {count:4} {label}")
        if len(counter) > 25:
            print(f"  … and {len(counter) - 25} more")
    if ledger:
        print("\nearlier runs and proposals:")
        for entry in ledger:
            print("  " + json.dumps(entry, ensure_ascii=False))


if __name__ == "__main__":
    main()
