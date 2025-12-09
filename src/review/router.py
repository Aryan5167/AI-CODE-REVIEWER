from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from src.database import get_db
from src.review import schemas, service

router = APIRouter()

@router.post("/code", response_model=schemas.ReviewResponse)
async def review_code_endpoint(
    request: schemas.ReviewRequest, 
    db: AsyncSession = Depends(get_db)
):
    try:
        return await service.process_code_review(request, db)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))