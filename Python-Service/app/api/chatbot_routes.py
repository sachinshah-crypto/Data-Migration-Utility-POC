from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException

from app.api.dependencies.auth import get_current_user
from app.services.chatbot_service import ChatRequest, answer
from app.services.run_access import RunAccess
from app.services.store import RunForbidden, RunNotFound

router = APIRouter()


def _selected_run_context(user_id: str, run_id: str) -> Dict[str, Any]:
    try:
        store = RunAccess.open(user_id, run_id)
    except (RunForbidden, RunNotFound, ValueError):
        raise HTTPException(status_code=404, detail={"code": "RUN_NOT_FOUND", "message": "This run is no longer available."})

    try:
        summary = store.summary()
        queue = store.load_queue()
        jobs = []
        for job in queue[:8]:
            if not isinstance(job, dict):
                continue
            mappings = []
            for mapping in (job.get("mappings") or [])[:12]:
                if not isinstance(mapping, dict):
                    continue
                source_field = mapping.get("sourceField") or mapping.get("csvField")
                target_field = mapping.get("targetField") or mapping.get("sfField")
                references = mapping.get("referenceTo") or []
                if not isinstance(references, (list, tuple)):
                    references = []
                if source_field and target_field:
                    mappings.append({
                        "sourceField": str(source_field)[:128],
                        "targetField": str(target_field)[:128],
                        "type": str(mapping.get("type") or "string")[:64],
                        "referenceTo": [str(item)[:128] for item in references[:10]],
                    })
            jobs.append({
                "sourceObject": str(job.get("sourceObject") or "")[:128],
                "targetObject": str(job.get("targetObject") or "")[:128],
                "mappings": mappings,
            })
        errors = [
            {
                "jobIdx": item.get("jobIdx"),
                "message": str(item.get("message") or "")[:240],
                "count": item.get("count"),
            }
            for item in store.failure_groups(None)[:6]
        ]
        counts = summary.get("counts") or {}
        stop_reason = summary.get("stopReason") or {}
        return {
            "status": str(summary.get("status") or "unknown")[:32],
            "stopReasonCode": str(stop_reason.get("code") or "")[:64],
            "counts": {str(key)[:32]: int(value) for key, value in counts.items() if isinstance(value, int)},
            "fileFailures": int(store.file_failure_total()),
            "sourceCrm": str(summary.get("sourceCrm") or "")[:32],
            "targetCrm": str(summary.get("targetCrm") or "")[:32],
            "jobs": jobs,
            "errors": errors,
        }
    finally:
        store.close()


@router.post("/api/chat")
async def chat(payload: ChatRequest, current_user=Depends(get_current_user)) -> Dict[str, Any]:
    run_context: Optional[Dict[str, Any]] = None
    if payload.runId:
        run_context = _selected_run_context(str(current_user.id), payload.runId)
    return await answer(payload, run_context)
