from typing import Any


def chat_schema(skill_ids: list[str]) -> dict:
    """Chat output: one existing skill, or an empty string for none."""
    return {
        "type": "object",
        # skill_id comes first: the model writes fields in this order, so it
        # picks the skill before a reply can make it think it is done.
        "properties": {
            "skill_id": {"type": "string", "enum": [*sorted(skill_ids), ""]},
            "respond": {"type": "string"},
        },
        "required": ["skill_id", "respond"],
        "additionalProperties": False,
    }


WORKER_RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {
            "type": "string",
            "enum": ["success", "failed"],
        },
        # Small local models answer in the task's language; starting with a
        # Thai character keeps the spoken response in Thai.
        "response": {"type": "string", "pattern": "^[฀-๿].*$"},
    },
    "required": ["status", "response"],
    "additionalProperties": False,
}


def validate_task(task: Any) -> dict:
    if not isinstance(task, dict):
        raise ValueError("task must be an object")
    if set(task) != {"request", "skill_id"}:
        raise ValueError("task must contain request and skill_id")
    request = task["request"]
    skill_id = task["skill_id"]
    if not isinstance(request, str) or not request.strip():
        raise ValueError("task request must not be blank")
    if not isinstance(skill_id, str) or not skill_id.strip():
        raise ValueError("task skill_id must not be blank")
    return {"request": request.strip(), "skill_id": skill_id.strip()}


def validate_chat_result(result: Any, available_skills: set[str]) -> dict:
    if not isinstance(result, dict) or set(result) != {"respond", "task"}:
        raise ValueError("Chat result must contain respond and task")
    task = result["task"]
    if not isinstance(result["respond"], str):
        raise ValueError("respond must be a string")
    if task is None and not result["respond"].strip():
        raise ValueError("respond must not be blank")
    if task is not None:
        task = validate_task(task)
        if task["skill_id"] not in available_skills:
            raise ValueError(f"Unsupported skill ID: {task['skill_id']}")
    return {"respond": result["respond"].strip(), "task": task}


def validate_worker_result(result: Any) -> dict:
    if not isinstance(result, dict) or set(result) != {"status", "response"}:
        raise ValueError("Worker result must contain status and response")
    if result["status"] not in {"success", "failed"}:
        raise ValueError("Invalid Worker status")
    if not isinstance(result["response"], str) or not result["response"].strip():
        raise ValueError("Worker response must not be blank")
    return {"status": result["status"], "response": result["response"].strip()}
