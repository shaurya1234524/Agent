def diagnose(task):
    errors = list(task.steps.filter(error__gt="").values_list("error", flat=True))
    failed_tools = list(task.tool_executions.filter(success=False).values_list("tool__name", flat=True))
    goal = task.goal.lower()
    if errors and any("disabled" in error.lower() or "unavailable" in error.lower() or "permission" in error.lower() for error in errors):
        lever = "tools"
        issue = "A required tool was unavailable, disabled, or lacked permission."
        suggestion = "Enable the required registered tool and verify its permission and input description."
    elif errors or failed_tools:
        lever = "tools"
        issue = "One or more tool calls failed during execution."
        suggestion = "Review the failed tool arguments and provider/data availability; add a bounded recovery path."
    elif any(term in goal for term in ("remember", "before", "as i said", "my preference")):
        lever = "memory"
        issue = "The task depended on context that may not have been retrieved."
        suggestion = "Store durable facts/preferences explicitly and tune memory matching for this task."
    else:
        lever = "instructions"
        issue = "The agent did not produce a satisfactory completion for the request."
        suggestion = "Clarify the expected output and constraints, and split the request into smaller steps."
    return {"lever": lever, "issue": issue, "recommendation": suggestion, "errors": errors[:5]}
