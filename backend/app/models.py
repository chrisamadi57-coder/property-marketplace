"""Imports every model so that `Base.metadata` is complete (Alembic and tests use it)."""

from app.core.models import Base
from app.modules.agents.models import Agent
from app.modules.audit_logs.models import AuditLog
from app.modules.authentication.models import UserSession
from app.modules.listings.models import Listing
from app.modules.locations.models import Location
from app.modules.media.models import PropertyImage
from app.modules.properties.models import Property
from app.modules.users.models import User

__all__ = [
    "Agent",
    "AuditLog",
    "Base",
    "Listing",
    "Location",
    "Property",
    "PropertyImage",
    "User",
    "UserSession",
]
