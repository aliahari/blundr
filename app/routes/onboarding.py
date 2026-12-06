"""
Onboarding runs once, on the first sign-in (specs/features/redesign/design.md).
Finishing or skipping it is remembered here, so it never comes back.
"""
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import User, utcnow
from .deps import get_current_user

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


@router.post("/done", status_code=status.HTTP_204_NO_CONTENT)
async def onboarding_done(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Mark the user onboarded; the first time is the one that's kept."""
    await db.execute(
        update(User).where(User.id == user.id, User.onboarded_at.is_(None))
        .values(onboarded_at=utcnow())
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
