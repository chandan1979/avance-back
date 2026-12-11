from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.dbmodels.property_projects import PropertyProject
from app.schemas.property_project import (
    CreatePropertyProjectRequest,
    ListPropertyProjectsRequest,
    UpdatePropertyProjectRequest,
)
from app.utils.audit_logger import create_audit_log
from app.utils.messages import PropertyProjectMessages
from app.utils.pagination import PaginatedResult


async def resolve_active_property_project_id(db: AsyncSession, project_id: int) -> int:
    """Validate a project for assignment and protect it until the batch commits."""
    resolved = await db.scalar(
        select(PropertyProject.property_project_id)
        .where(
            PropertyProject.property_project_id == project_id,
            PropertyProject.is_active.is_(True),
        )
        .with_for_update(read=True)
    )
    if resolved is None:
        raise ValueError(PropertyProjectMessages.PROJECT_NOT_ACTIVE)
    return resolved


class PropertyProjectService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_property_project(self, project_id: int, *, for_update: bool = False) -> PropertyProject:
        query = select(PropertyProject).where(PropertyProject.property_project_id == project_id)
        if for_update:
            query = query.with_for_update()
        project = await self.db.scalar(query)
        if project is None:
            raise ValueError(PropertyProjectMessages.PROJECT_NOT_FOUND)
        return project

    async def _audit(self, action: str, project_id: int, actor_user_id: int) -> None:
        await create_audit_log(
            self.db,
            action=action,
            target_type="property_project",
            target_id=project_id,
            actor_user_id=actor_user_id,
        )

    async def create_property_project(
        self, payload: CreatePropertyProjectRequest, actor_user_id: int
    ) -> PropertyProject:
        project = await self.db.scalar(
            insert(PropertyProject)
            .values(
                project_code=payload.project_code.upper(),
                project_name=payload.project_name,
                locality=payload.locality,
                created_by=actor_user_id,
            )
            .on_conflict_do_nothing(constraint="uq_property_projects_project_code")
            .returning(PropertyProject)
        )
        if project is None:
            raise ValueError(PropertyProjectMessages.PROJECT_CODE_EXISTS)
        await self._audit("create", project.property_project_id, actor_user_id)
        return project

    async def update_property_project(
        self, payload: UpdatePropertyProjectRequest, actor_user_id: int
    ) -> PropertyProject:
        project = await self.get_property_project(payload.property_project_id, for_update=True)
        for name, value in payload.model_dump(exclude={"property_project_id"}, exclude_none=True).items():
            setattr(project, name, value)
        project.updated_by = actor_user_id
        await self._audit("update", project.property_project_id, actor_user_id)
        return project

    async def delete_property_project(self, project_id: int, actor_user_id: int) -> PropertyProject:
        project = await self.get_property_project(project_id, for_update=True)
        if project.is_active:
            project.is_active = False
            project.updated_by = actor_user_id
            await self._audit("delete", project_id, actor_user_id)
        return project

    async def list_property_projects(
        self, payload: ListPropertyProjectsRequest
    ) -> tuple[list[PropertyProject], int]:
        query = select(PropertyProject)
        if not payload.include_inactive:
            query = query.where(PropertyProject.is_active.is_(True))
        if payload.search and (search := payload.search.strip()):
            query = query.where(or_(
                PropertyProject.project_name.icontains(search, autoescape=True),
                PropertyProject.project_code.icontains(search, autoescape=True),
                PropertyProject.locality.icontains(search, autoescape=True),
            ))
        total_count = await PaginatedResult.get_total_count(self.db, query)
        results = await self.db.scalars(PaginatedResult.apply_pagination(
            query.order_by(PropertyProject.project_name, PropertyProject.property_project_id),
            payload.page,
            payload.limit,
        ))
        return list(results.all()), total_count
