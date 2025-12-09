from pydantic import BaseModel, Field
from typing import List, Optional

class ReviewComment(BaseModel):
    line: int
    text: str
    severity: str = Field(..., description="info, warning, or critical")

class ReviewRequest(BaseModel):
    filename: str
    content: str
    diff: Optional[str] = None
    pr_id: int 

class ReviewResponse(BaseModel):
    status: str
    comments: List[ReviewComment]