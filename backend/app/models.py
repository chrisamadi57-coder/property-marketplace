"""Imports every model so that `Base.metadata` is complete (Alembic and tests use it)."""

from app.core.models import Base
from app.modules.agents.documents_models import AgentDocument
from app.modules.agents.models import Agent
from app.modules.audit_logs.models import AuditLog
from app.modules.authentication.models import UserSession
from app.modules.conversations.models import Conversation, ConversationMessage
from app.modules.listings.models import Listing
from app.modules.locations.models import Location
from app.modules.matching.models import ListingMatch, OutboxEvent
from app.modules.media.models import PropertyImage
from app.modules.moderation.models import Report
from app.modules.notifications.models import NotificationConsent
from app.modules.properties.models import Property
from app.modules.saved_searches.models import SavedSearch
from app.modules.users.models import User
from app.modules.whatsapp.models import WebhookEvent

__all__ = [
    "Agent",
    "AgentDocument",
    "AuditLog",
    "Base",
    "Conversation",
    "ConversationMessage",
    "Listing",
    "ListingMatch",
    "NotificationConsent",
    "OutboxEvent",
    "SavedSearch",
    "Location",
    "Property",
    "PropertyImage",
    "Report",
    "User",
    "UserSession",
    "WebhookEvent",
]
