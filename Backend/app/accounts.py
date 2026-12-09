from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import HRUser, now_utc
from app.schemas import HRAccessDecision, UserRead, WorkspaceRoleUpdate
from app.security import is_admin, require_admin, workspace_user_read

router = APIRouter(prefix="/api/admin/hr-accounts")


@router.get("", response_model=list[UserRead])
async def list_hr_accounts(
    _admin: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[UserRead]:
    users = await db.scalars(select(HRUser).where(HRUser.clerk_user_id.is_not(None)).order_by(HRUser.created_at.desc()))
    return [workspace_user_read(user) for user in users if not is_admin(user)]


@router.post("/{user_id}/decision", response_model=UserRead)
async def decide_hr_access(
    user_id: str,
    payload: HRAccessDecision,
    admin: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> UserRead:
    user = await db.get(HRUser, user_id)
    if user is None or user.clerk_user_id is None or is_admin(user):
        raise HTTPException(status_code=404, detail="Workspace account not found.")
    decision = await db.execute(
        update(HRUser)
        .where(HRUser.id == user_id, HRUser.access_status == "pending")
        .values(
            access_status=payload.decision,
            access_decided_at=now_utc(),
            access_decided_by_id=admin.id,
        )
    )
    if decision.rowcount != 1:
        raise HTTPException(status_code=409, detail="An access decision has already been recorded.")
    await db.commit()
    await db.refresh(user)
    return workspace_user_read(user)


@router.put("/{user_id}/role", response_model=UserRead)
async def update_workspace_role(
    user_id: str,
    payload: WorkspaceRoleUpdate,
    _admin: HRUser = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> UserRead:
    user = await db.get(HRUser, user_id)
    if user is None or user.clerk_user_id is None or is_admin(user):
        raise HTTPException(status_code=404, detail="Workspace account not found.")
    user.role = payload.role
    await db.commit()
    return workspace_user_read(user)
