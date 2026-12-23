"""WhatsApp identity resolution.

Callers must pass identifiers taken from a signature-verified WhatsApp webhook (Section 6).
Nothing that accepts web input may set a phone number or BSUID.
"""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users import repository
from app.modules.users.models import Role, User


async def get_or_create_whatsapp_user(
    session: AsyncSession,
    *,
    whatsapp_user_id: str | None,
    phone_e164: str | None,
    display_name: str,
) -> User:
    """Return the account for this sender, creating a seeker account on first contact."""
    if not whatsapp_user_id and not phone_e164:
        raise ValueError("A WhatsApp user ID or phone number is required")
    for attempt in range(2):
        try:
            user = await _resolve(session, whatsapp_user_id, phone_e164, display_name)
            await session.commit()
            return user
        except IntegrityError:
            # A concurrent message from the same sender won the insert; read its row.
            await session.rollback()
            if attempt:
                raise
    raise AssertionError("unreachable")


async def get_or_create_whatsapp_sender(
    session: AsyncSession,
    *,
    whatsapp_user_id: str | None,
    phone_e164: str | None,
    display_name: str,
) -> User:
    """As above, but a number stuck on another account never stops the person being answered."""
    try:
        return await get_or_create_whatsapp_user(
            session,
            whatsapp_user_id=whatsapp_user_id,
            phone_e164=phone_e164,
            display_name=display_name,
        )
    except PhoneInUse:
        await session.rollback()
        if not whatsapp_user_id:
            raise
        return await get_or_create_whatsapp_user(
            session,
            whatsapp_user_id=whatsapp_user_id,
            phone_e164=None,
            display_name=display_name,
        )


async def _resolve(
    session: AsyncSession, bsuid: str | None, phone: str | None, display_name: str
) -> User:
    by_id = await repository.get_by_whatsapp_id(session, bsuid) if bsuid else None
    by_phone = await repository.get_by_phone(session, phone) if phone else None

    if by_id:
        if phone and by_id.phone_e164 != phone:
            await _release_phone(session, by_phone)
            by_id.phone_e164 = phone
        return by_id

    if by_phone:
        if not bsuid:
            return by_phone
        if by_phone.whatsapp_user_id is None:
            by_phone.whatsapp_user_id = bsuid
            return by_phone
        # Same number, different WhatsApp identity: numbers get recycled. Never merge.
        await _release_phone(session, by_phone)

    user = User(
        whatsapp_user_id=bsuid,
        phone_e164=phone,
        display_name=display_name.strip()[:100] or "WhatsApp user",
        role=Role.SEEKER,
    )
    session.add(user)
    await session.flush()
    return user


async def _release_phone(session: AsyncSession, holder: User | None) -> None:
    """Take a number away from its previous holder before giving it to someone else."""
    if holder is None:
        return
    if holder.whatsapp_user_id is None and holder.email is None:
        # A phone-only account keeps its number: removing it would leave no identifier.
        raise PhoneInUse
    holder.phone_e164 = None
    await session.flush()


class PhoneInUse(Exception):
    """The number belongs to an account that has no other identifier; needs manual review."""
