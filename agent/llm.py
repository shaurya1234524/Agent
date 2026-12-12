import json
import re
import urllib.error
import urllib.request

from django.conf import settings


SYSTEM_PROMPT = """You are an AI task agent. Return exactly one JSON object with keys:
summary (brief observable decision summary, never private chain-of-thought),
plan (array of short steps),
tool (registered tool name or null),
arguments (object),
final (string or null).
Use only registered tools. One tool call at a time. If the task is answered by supplied context, set tool=null and final to the answer. Never invent tool results. Ask a concise clarification if essential information is missing. Do not execute code or suggest unsafe/unapproved actions."""


def _parse_object(text):
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            raise ValueError("The language model returned invalid JSON.")
        value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise ValueError("The language model response must be a JSON object.")
    return value


def _mock_decision(goal, tools, observations, memory):
    lower = goal.lower()
    names = {tool["name"] for tool in tools}
    tool, args = None, {}
    if observations:
        summary = "The available tool result addresses the request."
        last = observations[-1]
        if last.get("error"):
            return {"summary": "The requested tool did not complete successfully.", "plan": ["Use another available source or explain the blocker."], "tool": None,
                    "arguments": {}, "final": f"I couldn't complete the request because the tool failed: {last['error']}"}
        if ("search" in lower or "current" in lower) and "calculator" in [item.get("tool") for item in observations] and "web_search" not in [item.get("tool") for item in observations] and "web_search" in names:
            return {"summary": "The calculation is complete; search for the additional requested information.", "plan": ["Calculate the value.", "Search the web.", "Combine both results."], "tool": "web_search", "arguments": {"query": goal}, "final": None}
        result = last.get("result", {})
        calc_result = next((item["result"].get("result") for item in observations if item.get("tool") == "calculator"), None)
        if calc_result is not None and any(item.get("tool") == "web_search" for item in observations):
            hits = next((item.get("result", {}).get("results", []) for item in observations if item.get("tool") == "web_search"), [])
            sources = "\n".join(f"- {hit.get('title')}: {hit.get('snippet')} ({hit.get('url')})" for hit in hits) if hits else "The search provider returned no results."
            final = f"Calculation result: {calc_result}.\n\nSearch results:\n{sources}"
        elif last.get("tool") == "calculator":
            final = f"The result is {result.get('result')}."
        elif last.get("tool") in {"web_search"}:
            hits = result.get("results", [])
            final = "\n".join(f"- {hit.get('title')}: {hit.get('snippet')} ({hit.get('url')})" for hit in hits) if hits else "The search provider returned no results."
        elif last.get("tool") == "memory_search":
            hits = result.get("matches", [])
            final = "\n".join(item["content"] for item in hits) if hits else "I couldn't find a matching saved memory."
        elif last.get("tool") == "file_reader":
            final = result.get("content", "The file is empty.")
        elif last.get("tool") == "database":
            final = json.dumps(result, ensure_ascii=False)
        elif last.get("tool") == "task_manager":
            final = json.dumps(result, ensure_ascii=False)
        else:
            final = json.dumps(result, ensure_ascii=False)
        return {"summary": summary, "plan": ["Review the tool output and respond."], "tool": None, "arguments": {}, "final": final}

    if any(word in lower for word in ("calculate", "compute", "what is", "sum", "multiply", "divide")) and "calculator" in names:
        from .tools import extract_calculation
        expression = extract_calculation(goal)
        if expression:
            import ast
            node = ast.parse(expression, mode="eval").body
            opmap = {ast.Add: "add", ast.Sub: "subtract", ast.Mult: "multiply", ast.Div: "divide"}
            if isinstance(node, ast.BinOp) and type(node.op) in opmap:
                tool = "calculator"
                args = {"operation": opmap[type(node.op)], "values": [ast.literal_eval(node.left), ast.literal_eval(node.right)]}
    if tool is None and "database" in names and not any(phrase in lower for phrase in ("what do you remember", "what did i", "do you remember")):
        save_match = re.search(r"\b(?:remember(?: that)?|save(?: this)?|store(?: this)?)\s+(.+)", goal, re.I)
        if save_match:
            content = save_match.group(1).strip().rstrip(".!?")
            tool, args = "database", {"action": "save_memory", "kind": "preference" if "prefer" in content.lower() else "fact", "content": content}
    if tool is None and any(word in lower for word in ("remember", "what do you know", "what did i", "my preference", "memory")) and "memory_search" in names:
        tool, args = "memory_search", {"query": goal}
    if tool is None and any(word in lower for word in ("search", "latest", "current", "news", "look up", "find information")) and "web_search" in names:
        tool, args = "web_search", {"query": goal}
    if tool is None and "file_reader" in names:
        path_match = re.search(r"(?:read|open)\s+(?:the\s+)?(?:file\s+)?([A-Za-z0-9_./\\-]+\.(?:txt|md|csv|json|log))", goal, re.I)
        if path_match:
            tool, args = "file_reader", {"path": path_match.group(1)}
    if tool is None and "task_manager" in names and any(word in lower for word in ("create a task", "track this", "add a task")):
        title = re.sub(r"^(please\s+)?(create|add)\s+(a\s+)?task\s*:?\s*", "", goal, flags=re.I)
        tool, args = "task_manager", {"action": "create", "title": title}
    if tool is None:
        if any(phrase in lower for phrase in ("do the thing", "as discussed", "what we discussed", "that we discussed")) and not memory:
            final = "I don't have enough prior context to identify which task you mean. What specific action should I take?"
        elif "task execution trace" in lower:
            final = "A task execution trace is an ordered record of an agent's plan, observable actions, tool results, and final outcome."
        else:
            final = "I can help with calculations, approved workspace files, saved memories, web searches, and task tracking. Please specify what you'd like me to do."
        if memory:
            final += "\n\nRelevant saved context:\n" + "\n".join(f"- {item['content'][:250]}" for item in memory[:3])
        return {"summary": "No registered tool is required for a direct response.", "plan": ["Respond using the request and available context."], "tool": None, "arguments": {}, "final": final}
    return {"summary": f"Use {tool} to gather the information needed for the request.", "plan": [f"Use {tool}.", "Review the result and answer."], "tool": tool, "arguments": args, "final": None}


def decide(goal, tools, observations, memory, messages, model=None):
    if settings.AGENT_PROVIDER == "mock":
        return _mock_decision(goal, tools, observations, memory)
    if settings.AGENT_PROVIDER != "openrouter":
        raise RuntimeError("AGENT_PROVIDER must be mock or openrouter.")
    if not settings.OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY is missing. Set it in .env or switch AGENT_PROVIDER=mock.")
    payload = {
        "model": model or settings.OPENROUTER_MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps({"goal": goal, "tools": tools, "memory": memory,
                "recent_conversation": messages[-6:], "observations": observations[-6:]}, ensure_ascii=False)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
    }
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {settings.OPENROUTER_API_KEY}", "Content-Type": "application/json", "HTTP-Referer": "http://localhost"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            body = json.loads(response.read(1_000_000).decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        decision = _parse_object(content)
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"OpenRouter request failed: {exc}") from exc
    if not isinstance(decision.get("summary"), str) or not isinstance(decision.get("plan"), list):
        raise RuntimeError("Model response is missing required summary or plan fields.")
    if decision.get("tool") is not None and not isinstance(decision["tool"], str):
        raise RuntimeError("Model selected an invalid tool value.")
    if not isinstance(decision.get("arguments", {}), dict):
        raise RuntimeError("Model tool arguments must be a JSON object.")
    return decision
