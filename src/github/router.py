# src/github/router.py
from fastapi import APIRouter, Request, Depends, BackgroundTasks
from src.github.utils import validate_github_signature
from src.github.service import process_pr_event  # <--- Import this!

router = APIRouter()

@router.post("/webhook")
async def github_webhook(
    request: Request, 
    background_tasks: BackgroundTasks,
    is_valid: bool = Depends(validate_github_signature)
):
    payload = await request.json()
    event_type = request.headers.get("X-GitHub-Event")
    
    # Debug print to see what is happening
    print(f"🔔 Received Event: {event_type}")

    if event_type == "pull_request":
        action = payload.get("action")
        print(f"   Action: {action}")  # <--- Add this debug line
        
        # FIX: Add "reopened" to the list
        if action in ["opened", "synchronize", "reopened"]:
            print(f"🚀 Queueing processing for PR #{payload.get('pull_request', {}).get('number')}")
            background_tasks.add_task(process_pr_event, payload)
            
    return {"status": "received"}