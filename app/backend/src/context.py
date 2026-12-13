from db import Fault, require
from selectable import normalize, selectable

__all__ = ["compress", "first", "fit", "normalize", "pair", "rebuild", "selection"]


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
    _, boundaries = selectable(v["body"])
    require(not any(s < boundary < e for boundary in boundaries), "INVALID_ANCHOR", 422)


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
