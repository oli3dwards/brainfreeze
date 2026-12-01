"""Read Claude Code transcript JSONL defensively (the format is undocumented)."""
import json
from pathlib import Path
from typing import Iterable, Iterator, List, Optional

WORK_TOOLS = {"Edit", "Write", "Bash", "NotebookEdit", "MultiEdit", "Task", "Agent"}
SDK_ENTRYPOINTS = {"sdk-cli", "sdk-ts", "sdk-py"}
READ_ONLY_SUBCOMMANDS = {"thaw", "find", "report", "statusline", "--help", "-h"}
WORK_TURNS = 8


def read_records(path: Optional[Path], max_bytes: int = 50_000_000) -> Iterator[dict]:
    if not path:
        return
    try:
        p = Path(path).expanduser()
        size = p.stat().st_size
        with open(p, encoding="utf-8", errors="replace") as f:
            if size > max_bytes:  # read only the tail; drop the partial first line
                f.seek(size - max_bytes)
                f.readline()
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict):
                    yield rec
    except OSError:
        return


def _assistant(records: Iterable[dict]) -> List[dict]:
    return [r for r in records
            if r.get("type") == "assistant" and not r.get("isSidechain")
            and isinstance(r.get("message"), dict)]


def usage_series(records: Iterable[dict]) -> List[int]:
    out = []
    for r in _assistant(records):
        u = r["message"].get("usage")
        if isinstance(u, dict):
            try:
                out.append(int(u.get("input_tokens", 0)) + int(u.get("cache_read_input_tokens", 0))
                           + int(u.get("cache_creation_input_tokens", 0)))
            except (TypeError, ValueError):
                continue
    return out


def is_sdk(records: Iterable[dict]) -> bool:
    return any(r.get("entrypoint") in SDK_ENTRYPOINTS for r in records)


def model_id(records: Iterable[dict]) -> str:
    model = ""
    for r in _assistant(records):
        model = r["message"].get("model") or model
    return str(model)


def _tool_uses(rec: dict):
    content = rec["message"].get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield block


def is_freeze_call(block: dict) -> bool:
    cmd = (block.get("input") or {}).get("command", "") if isinstance(block.get("input"), dict) else ""
    return block.get("name") == "Bash" and "brainfreeze" in cmd and " freeze" in cmd


FREEZE_OK = "Now type /clear"


def _result_text(block: dict) -> str:
    content = block.get("content")
    if isinstance(content, list):
        return " ".join(c.get("text", "") for c in content if isinstance(c, dict))
    return str(content or "")


def _successful_freezes(recs: List[dict]) -> List[int]:
    """Indexes of records holding a successful freeze result (the CLI prints FREEZE_OK on success)."""
    ids, hits = set(), []
    for i, r in enumerate(recs):
        msg = r.get("message") if isinstance(r.get("message"), dict) else {}
        if r.get("type") == "assistant":
            ids.update(b.get("id") for b in _tool_uses(r) if is_freeze_call(b))
        content = msg.get("content")
        if r.get("type") == "user" and isinstance(content, list):
            for b in content:
                if (isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in ids
                        and not b.get("is_error") and FREEZE_OK in _result_text(b)):
                    hits.append(i)
    return hits


def froze_successfully(records: Iterable[dict]) -> bool:
    return bool(_successful_freezes([r for r in records if not r.get("isSidechain")]))


def _own_read_only(block: dict) -> bool:
    """brainfreeze's own thaw/find/report calls are not work."""
    cmd = (block.get("input") or {}).get("command", "") if isinstance(block.get("input"), dict) else ""
    parts = cmd.strip().replace('"', " ").replace("'", " ").split()
    return (block.get("name") == "Bash" and len(parts) >= 2 and parts[0].endswith("brainfreeze")
            and parts[1] in READ_ONLY_SUBCOMMANDS and not any(c in cmd for c in ";&|\n"))


def work_since_last_freeze(records: Iterable[dict]) -> bool:
    main_chain = [r for r in records if not r.get("isSidechain")]
    ok = _successful_freezes(main_chain)
    after = _assistant(main_chain[ok[-1] + 1:] if ok else main_chain)
    for r in after:
        if any(b.get("name") in WORK_TOOLS and not is_freeze_call(b) and not _own_read_only(b)
               for b in _tool_uses(r)):
            return True
    turns = {r["message"].get("id") or f"idx{i}" for i, r in enumerate(after)}
    return len(turns) >= WORK_TURNS


def last_assistant_text(records: Iterable[dict]) -> str:
    text = ""
    for r in _assistant(records):
        content = r["message"].get("content")
        if isinstance(content, str) and content.strip():
            text = content
        elif isinstance(content, list):
            parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
            joined = "\n".join(p for p in parts if p).strip()
            if joined:
                text = joined
    return text


def is_sdk_file(path: Optional[Path], head_bytes: int = 65536) -> bool:
    """Cheap SDK check for session start: only the first records are read."""
    if not path:
        return False
    try:
        with open(Path(path).expanduser(), encoding="utf-8", errors="replace") as f:
            chunk = f.read(head_bytes)
    except OSError:
        return False
    for line in chunk.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("entrypoint") in SDK_ENTRYPOINTS:
            return True
    return False


def edge_records(path: Optional[Path], nbytes: int = 262144):
    """(records from the first nbytes, records from the last nbytes) without reading the middle."""
    def parse(chunk: str, drop_first: bool):
        lines = chunk.splitlines()
        if drop_first and lines:
            lines = lines[1:]  # likely a partial line
        out = []
        for line in lines:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
        return out
    if not path:
        return [], []
    try:
        p = Path(path).expanduser()
        size = p.stat().st_size
        with open(p, "rb") as f:
            head = f.read(nbytes).decode("utf-8", "replace")
            if size <= nbytes:
                recs = parse(head, False)
                return recs, recs
            f.seek(max(0, size - nbytes))
            tail = f.read().decode("utf-8", "replace")
        return parse(head, False), parse(tail, True)
    except OSError:
        return [], []


def first_usage(path: Optional[Path], max_bytes: int = 20_000_000) -> Optional[int]:
    """Context size at the session's first assistant turn, streaming from the start.

    Sessions often open with large records (hook context, attachments), so a fixed-size head read
    can miss the first assistant turn entirely.
    """
    if not path:
        return None
    try:
        with open(Path(path).expanduser(), encoding="utf-8", errors="replace") as f:
            read = 0
            for line in f:
                read += len(line)
                if read > max_bytes:
                    return None
                if '"assistant"' not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                series = usage_series([rec]) if isinstance(rec, dict) else []
                if series:
                    return series[0]
    except OSError:
        return None
    return None
