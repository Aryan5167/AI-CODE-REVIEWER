import hmac
import hashlib
from fastapi import Request, HTTPException, Header
from src.config import settings

async def validate_github_signature(request: Request, x_hub_signature_256: str = Header(None)):
    """
    Verifies that the request actually came from GitHub.
    """
    if not settings.WEBHOOK_SECRET:
        raise HTTPException(status_code=500, detail="Webhook Secret not configured")

    if not x_hub_signature_256:
        raise HTTPException(status_code=401, detail="Missing Signature Header")

    # Read the raw body (we need the exact bytes for the hash)
    payload_body = await request.body()
    
    # Calculate the hash using our local secret
    local_signature = 'sha256=' + hmac.new(
        key=settings.WEBHOOK_SECRET.encode(),
        msg=payload_body,
        digestmod=hashlib.sha256
    ).hexdigest()

    # Compare safely (prevent timing attacks)
    if not hmac.compare_digest(local_signature, x_hub_signature_256):
        raise HTTPException(status_code=403, detail="Invalid Signature")
    
    return True