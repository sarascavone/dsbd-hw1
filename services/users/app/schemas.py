from pydantic import BaseModel, Field


class UserIn(BaseModel):
    email: str = Field(min_length=3)
    full_name: str = Field(min_length=1)


class UserOut(UserIn):
    id: int