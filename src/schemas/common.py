from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator

# Validated here so a malformed id is a 422 rather than a database error.
Id = Annotated[str, AfterValidator(lambda value: str(UUID(value)))]
