"""Read SSE data fields across HTTP chunks and ignore comments and event names."""


async def sse_payloads(response):
    parts = []
    async for line in response.aiter_lines():
        if not line:
            if parts:
                yield "\n".join(parts)
                parts = []
        elif line.startswith("data:"):
            parts.append(line[5:].lstrip(" "))
    if parts:
        yield "\n".join(parts)
