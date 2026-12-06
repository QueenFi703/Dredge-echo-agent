"""Public, read-only Product Hunt discovery, outside the model pipeline."""
import json
import re
from urllib.request import Request, urlopen

ENDPOINT = "https://mcp.producthunt.com/mcp"
TOPICS = {
    "Citation verification": "AI research assistant source citation verification",
    "Startup diligence": "startup due diligence research and market intelligence",
    "Market research": "competitive intelligence and market research software",
}


def discover(topic, *, transport=urlopen):
    if topic not in TOPICS:
        raise ValueError("Unknown discovery topic")
    payload = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "search_products",
                   "arguments": {"query": TOPICS[topic], "limit": 3}},
    }
    request = Request(ENDPOINT, data=json.dumps(payload).encode(), headers={
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-03-26",
    })
    with transport(request, timeout=12) as response:
        raw = response.read(262145)
    if len(raw) > 262144:
        raise ValueError("Discovery response too large")
    envelope = json.loads(raw)
    if envelope.get("id") != 1 or envelope.get("error"):
        raise ValueError("Discovery request failed")
    result = envelope["result"]
    if result.get("isError"):
        raise ValueError("Discovery tool failed")
    for item in result["content"]:
        if item.get("type") != "text" or not item.get("text", "").lstrip().startswith("{"):
            continue
        obj = json.loads(item["text"])
        if obj.get("status") != "ok":
            continue
        leads = []
        for row in obj["data"]["results"][:3]:
            slug = row.get("slug", "")
            name = row.get("name")
            if isinstance(slug, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,124}", slug) and isinstance(name, str):
                leads.append({"product": name[:120],
                              "listing": f"https://www.producthunt.com/products/{slug}",
                              "status": "Discovery lead; verify claims independently"})
        return leads
    raise ValueError("Discovery response did not include structured results")
