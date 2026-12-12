import ast
import operator
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction

from .memory import search_memories
from .models import AgentTask, Tool, UserMemory


class ToolError(Exception):
    pass


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError("Calculator operands must be numbers.")
    if abs(value) > 1e100:
        raise ToolError("Calculator operand exceeds the supported range.")
    return value


def calculator(arguments, user, task):
    operation = arguments.get("operation")
    values = arguments.get("values")
    if not isinstance(values, list) or not 2 <= len(values) <= 20:
        raise ToolError("Provide 2 to 20 numeric values.")
    nums = [_number(v) for v in values]
    if operation == "add":
        result = sum(nums)
    elif operation == "subtract":
        result = nums[0] - sum(nums[1:])
    elif operation == "multiply":
        result = 1
        for number in nums:
            result *= number
    elif operation == "divide":
        result = nums[0]
        for number in nums[1:]:
            if number == 0:
                raise ToolError("Division by zero is not allowed.")
            result /= number
    else:
        raise ToolError("operation must be add, subtract, multiply, or divide.")
    if not isinstance(result, (int, float)) or abs(result) > 1e200:
        raise ToolError("The calculated result is outside the supported range.")
    return {"result": result, "operation": operation}


def _safe_arithmetic(expression):
    if len(expression) > 160:
        raise ToolError("Expression is too long.")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError("Invalid arithmetic expression.") from exc
    binary = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod}
    unary = {ast.UAdd: operator.pos, ast.USub: operator.neg}

    def evaluate(node):
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return _number(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in binary:
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 8:
                raise ToolError("Exponent is too large.")
            if isinstance(node.op, (ast.Div, ast.Mod)) and right == 0:
                raise ToolError("Division by zero is not allowed.")
            return _number(binary[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in unary:
            return unary[type(node.op)](evaluate(node.operand))
        raise ToolError("Only basic arithmetic expressions are allowed.")

    try:
        return evaluate(tree)
    except (OverflowError, ZeroDivisionError) as exc:
        raise ToolError("Arithmetic operation is outside the supported range.") from exc


def memory_search(arguments, user, task):
    query = arguments.get("query", task.goal)
    if not isinstance(query, str) or len(query) > 500:
        raise ToolError("query must be text no longer than 500 characters.")
    return {"matches": search_memories(user, query, exclude_conversation_id=task.conversation_id)}


def file_reader(arguments, user, task):
    raw_path = arguments.get("path")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ToolError("Provide a relative path under the approved workspace.")
    base = settings.AGENT_WORKSPACE_DIR
    target = (base / raw_path).resolve()
    if not target.is_relative_to(base):
        raise ToolError("Access denied: file is outside the approved workspace.")
    if target.suffix.lower() not in {".txt", ".md", ".csv", ".json", ".log"}:
        raise ToolError("Only approved text file types can be read.")
    if not target.is_file() or target.stat().st_size > 1_000_000:
        raise ToolError("File was not found or exceeds the 1 MB limit.")
    return {"path": str(target.relative_to(base)), "content": target.read_text(encoding="utf-8")[:30000]}


def web_search(arguments, user, task):
    query = arguments.get("query")
    if not isinstance(query, str) or not query.strip() or len(query) > 300:
        raise ToolError("Provide a search query of at most 300 characters.")
    import json
    import urllib.parse
    import urllib.request
    try:
        if settings.WEB_SEARCH_PROVIDER == "duckduckgo":
            url = "https://api.duckduckgo.com/?" + urllib.parse.urlencode({"q": query, "format": "json", "no_html": 1, "skip_disambig": 1})
            request = urllib.request.Request(url, headers={"User-Agent": "AgentPlatform/1.0"})
            with urllib.request.urlopen(request, timeout=8) as response:
                data = json.loads(response.read(1_500_000).decode("utf-8"))
        elif settings.WEB_SEARCH_PROVIDER == "tavily":
            if not settings.WEB_SEARCH_API_KEY:
                raise ToolError("Tavily search requires WEB_SEARCH_API_KEY.")
            request = urllib.request.Request(
                "https://api.tavily.com/search",
                data=json.dumps({"api_key": settings.WEB_SEARCH_API_KEY, "query": query, "max_results": 5}).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": "AgentPlatform/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                data = json.loads(response.read(1_500_000).decode("utf-8"))
            items = [{"title": item.get("title", "")[:200], "url": item.get("url", ""), "snippet": item.get("content", "")[:1200]}
                     for item in data.get("results", []) if item.get("url")]
            return {"query": query, "results": items[:5]}
        else:
            raise ToolError("Unsupported WEB_SEARCH_PROVIDER. Choose duckduckgo or tavily.")
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"Web search provider failed: {exc}") from exc
    items = []
    abstract = data.get("AbstractText")
    if abstract:
        items.append({"title": data.get("Heading", "Search result"), "url": data.get("AbstractURL", ""), "snippet": abstract})
    for result in data.get("RelatedTopics", []):
        if isinstance(result, dict) and result.get("Text") and result.get("FirstURL"):
            items.append({"title": result["Text"][:100], "url": result["FirstURL"], "snippet": result["Text"]})
        if len(items) >= 5:
            break
    return {"query": query, "results": items[:5]}


def database(arguments, user, task):
    action = arguments.get("action", "search")
    if action == "search":
        query = arguments.get("query", "")
        return {"memories": search_memories(user, query, exclude_conversation_id=task.conversation_id)}
    if action == "save_memory":
        content = arguments.get("content")
        kind = arguments.get("kind", "fact")
        if not isinstance(content, str) or not 1 <= len(content) <= 1000:
            raise ToolError("Memory content must be between 1 and 1000 characters.")
        if kind not in {"fact", "preference"}:
            raise ToolError("Only fact or preference memories can be saved.")
        memory = UserMemory.objects.create(user=user, kind=kind, content=content, source_task=task)
        return {"saved": True, "memory_id": memory.id, "kind": memory.kind}
    raise ToolError("Database action must be search or save_memory.")


def task_manager(arguments, user, task):
    action = arguments.get("action", "list")
    if action == "list":
        rows = AgentTask.objects.filter(user=user).order_by("-created_at")[:10]
        return {"tasks": [{"id": row.id, "goal": row.goal[:140], "status": row.status} for row in rows]}
    if action == "create":
        title = arguments.get("title")
        if not isinstance(title, str) or not 1 <= len(title) <= 300:
            raise ToolError("Task title must be between 1 and 300 characters.")
        with transaction.atomic():
            created = AgentTask.objects.create(user=user, conversation=task.conversation, goal=title, status="queued")
        return {"created": True, "task_id": created.id, "title": title}
    if action == "update":
        task_id, status = arguments.get("task_id"), arguments.get("status")
        if status not in {"queued", "running", "completed", "failed", "cancelled"}:
            raise ToolError("Unsupported task status.")
        try:
            target = AgentTask.objects.get(id=task_id, user=user)
        except (AgentTask.DoesNotExist, ValueError, TypeError) as exc:
            raise ToolError("Task not found.") from exc
        target.status = status
        target.save(update_fields=["status"])
        return {"updated": True, "task_id": target.id, "status": status}
    raise ToolError("Task manager action must be list, create, or update.")


TOOL_FUNCTIONS = {
    "calculator": calculator,
    "web_search": web_search,
    "memory_search": memory_search,
    "file_reader": file_reader,
    "database": database,
    "task_manager": task_manager,
}


def available_tools(user, enabled_names=None):
    tools = Tool.objects.filter(enabled=True)
    if enabled_names is not None:
        tools = tools.filter(name__in=enabled_names)
    return [{"name": t.name, "description": t.description, "permission": t.permission}
            for t in tools if t.name in TOOL_FUNCTIONS]


def execute_tool(name, arguments, user, task, enabled_names=None):
    try:
        tool = Tool.objects.get(name=name, enabled=True)
    except Tool.DoesNotExist as exc:
        raise ToolError("Tool is unavailable or disabled.") from exc
    if enabled_names is not None and name not in enabled_names:
        raise ToolError("Tool is disabled in this user's agent configuration.")
    if name not in TOOL_FUNCTIONS:
        raise ToolError("Tool has no registered implementation.")
    if not isinstance(arguments, dict):
        raise ToolError("Tool arguments must be a JSON object.")
    return TOOL_FUNCTIONS[name](arguments, user, task)


def extract_calculation(goal):
    candidates = re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?:\s*[+\-*/]\s*\d+(?:\.\d+)?)+(?![\w\d])", goal)
    return candidates[0] if candidates else None
