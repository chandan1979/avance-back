from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.utils.pagination import BasicPaginationParams


ProjectCode = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=50, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
]
ProjectName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
ProjectLocality = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class PropertyProjectIdRequest(BaseModel):
    property_project_id: int = Field(gt=0)


class CreatePropertyProjectRequest(BaseModel):
    project_code: ProjectCode
    project_name: ProjectName
    locality: ProjectLocality


class UpdatePropertyProjectRequest(PropertyProjectIdRequest):
    model_config = ConfigDict(extra="forbid")

    project_name: ProjectName | None = None
    locality: ProjectLocality | None = None
    is_active: bool | None = None


class ListPropertyProjectsRequest(BasicPaginationParams):
    search: str | None = Field(default=None, max_length=150)
    include_inactive: bool = False


class PropertyProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    property_project_id: int
    project_code: str
    project_name: str
    locality: str
    is_active: bool
