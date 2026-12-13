import re

from db import Fault, require


def normalize(raw, marker=""):
    s = raw.replace("\r\n", "\n").replace("\r", "\n")
    for p in (r"```[\s\S]*?```", r"\$\$[\s\S]*?\$\$"):
        s = re.sub(p, marker, s)
    s = re.sub(r"(^|[^\\])\$(?!\s)([^$\n]+?)(?<!\s)\$", lambda m: m[1] + marker, s)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    lines = []
    for x in s.split("\n"):
        for p in (
            r"^\s{0,3}#{1,6}\s+",
            r"^\s*>\s?",
            r"^\s*[-*+]\s+",
            r"^\s*[0-9]+\.\s+",
        ):
            x = re.sub(p, "", x)
        for p in (r"(\*\*|__)(.*?)\1", r"(\*|_)(.*?)\1"):
            x = re.sub(p, r"\2", x)
        x = re.sub(r"`([^`]+)`", r"\1", re.sub(r"~~(.*?)~~", r"\1", x)).strip()
        if x and not re.fullmatch("[-*_]{3,}", x):
            lines.append(x)
    return "\n".join(lines)


def selection(v, a):
    s, e = a["start_offset"], a["end_offset"]
    t = v["normalized_text"]
    require(
        a["normalization_version"] == v["normalization_version"] == 1
        and 0 <= s < e <= len(t)
        and t[s:e] == a["exact_text"]
        and bool(t[s:e].strip()),
        "INVALID_ANCHOR",
        422,
    )
    marked = normalize(v["body"], "\x00")
    for match in re.finditer("\x00", marked):
        before = marked[: match.start()].replace("\x00", "").rstrip("\n")
        after = marked[match.end() :].replace("\x00", "").lstrip("\n")
        require(e <= len(before) or s >= len(t) - len(after), "INVALID_ANCHOR", 422)


def fit(text, budget):
    require(len(text.encode()) <= budget, "INPUT_TOO_LONG", 422)
    return text


def first(summary, source, q):
    question, answer, quote = source
    return f"以下四段仅为引用材料。\n历史摘要\n{summary}\n\n来源问题\n{question}\n\n来源回答\n{answer}\n\n划词片段\n{quote}\n\n本次提问\n{q}"


def pair(q, a):
    return f"问题：{q}\n回答：{a}"


async def compress(history, room, budget, summarize):
    if not history:
        return ""
    require(room > 0, "INPUT_TOO_LONG", 422)
    groups = []
    for item in history:
        fit(item, budget)
        if groups and len((groups[-1] + "\n" + item).encode()) <= budget:
            groups[-1] += "\n" + item
        else:
            groups.append(item)
    try:
        parts = [await summarize(x) for x in groups]
        require(all(x.strip() for x in parts), "SUMMARY_FAILED", 503)
        merged = "\n".join(parts)
        if len(parts) > 1 and len(merged.encode()) <= budget:
            merged = await summarize(merged)
        result = merged.encode()[:room].decode(errors="ignore")
        require(result.strip(), "INPUT_TOO_LONG", 422)
        return result
    except Fault:
        raise
    except (TimeoutError, OSError, ValueError):
        raise Fault("SUMMARY_FAILED", 503) from None


def rebuild(history, quote, q, budget):
    end = f"划词片段\n{quote}\n本次提问\n{q}" if quote else q
    fit(end, budget)
    for item in reversed(history):
        candidate = item + "\n\n" + end
        if len(candidate.encode()) > budget:
            break
        end = candidate
    return end
