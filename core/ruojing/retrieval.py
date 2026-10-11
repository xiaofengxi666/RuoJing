"""Local passage retrieval using identifiers and overlapping Chinese bigrams."""
import math
import re
from collections import Counter


def tokens(text):
    result = re.findall(r"[a-z0-9_]{2,}", text.lower())
    for span in re.findall(r"[\u4e00-\u9fff]+", text):
        result.extend(span[i:i + 2] for i in range(max(1, len(span) - 1)))
    return result


def rank(query, texts):
    terms = set(tokens(query))
    counts = [Counter(tokens(text)) for text in texts]
    average = sum(sum(c.values()) for c in counts) / max(1, len(counts)) or 1
    frequency = Counter(term for count in counts for term in terms if term in count)
    return [sum(math.log(1 + (len(counts) - frequency[t] + .5) / (frequency[t] + .5)) *
                count[t] * 2.2 / (count[t] + 1.2 * (.25 + .75 * sum(count.values()) / average))
                for t in terms if count[t]) for count in counts]


def passages(content, query, limit=6000):
    if len(content) <= limit:
        return content, [{"start": 0, "end": len(content)}]
    chunks = [(start, content[start:start + 1200]) for start in range(0, len(content), 1050)]
    scores = rank(query, [text for _, text in chunks])
    if not any(scores):
        return content[:limit], [{"start": 0, "end": limit}]
    selected, size = [], 0
    for index in sorted(range(len(chunks)), key=lambda i: (-scores[i], chunks[i][0])):
        start, text = chunks[index]
        if size + len(text) + 2 <= limit:
            selected.append((start, text))
            size += len(text) + 2
    selected.sort()
    return "\n\n".join(text for _, text in selected), [{"start": start, "end": start + len(text)} for start, text in selected]
