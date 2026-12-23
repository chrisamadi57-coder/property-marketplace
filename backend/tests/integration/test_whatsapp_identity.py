import asyncio

import pytest
from sqlalchemy import func, select

from app.models import User
from app.modules.users.service import PhoneInUse, get_or_create_whatsapp_user
from tests.integration.conftest import Api

pytestmark = pytest.mark.integration

PHONE = "+2348030000000"


async def resolve(api: Api, bsuid: str | None, phone: str | None) -> User:
    async with api.db() as db:
        return await get_or_create_whatsapp_user(
            db, whatsapp_user_id=bsuid, phone_e164=phone, display_name="Chidi"
        )


async def count(api: Api) -> int:
    async with api.db() as db:
        return await db.scalar(select(func.count()).select_from(User)) or 0


async def test_first_contact_creates_a_seeker_once(api: Api) -> None:
    first = await resolve(api, "NG.1", PHONE)
    again = await resolve(api, "NG.1", PHONE)
    assert first.id == again.id and first.role == "seeker" and first.password_hash is None
    assert await count(api) == 1


async def test_user_is_recognised_when_the_phone_is_hidden(api: Api) -> None:
    first = await resolve(api, "NG.1", PHONE)
    hidden = await resolve(api, "NG.1", None)
    assert hidden.id == first.id and hidden.phone_e164 == PHONE


async def test_phone_only_account_gains_its_whatsapp_id(api: Api) -> None:
    first = await resolve(api, None, PHONE)
    second = await resolve(api, "NG.1", PHONE)
    assert second.id == first.id and second.whatsapp_user_id == "NG.1"


async def test_recycled_number_does_not_hand_over_the_old_account(api: Api) -> None:
    old = await resolve(api, "NG.old", PHONE)
    new = await resolve(api, "NG.new", PHONE)
    assert new.id != old.id and new.phone_e164 == PHONE
    assert (await resolve(api, "NG.old", None)).phone_e164 is None


async def test_number_is_not_taken_from_an_account_with_no_other_identifier(api: Api) -> None:
    await resolve(api, None, PHONE)
    await resolve(api, "NG.2", "+2348031111111")
    with pytest.raises(PhoneInUse):
        await resolve(api, "NG.2", PHONE)


async def test_simultaneous_first_messages_create_one_account(api: Api) -> None:
    users = await asyncio.gather(*(resolve(api, "NG.1", PHONE) for _ in range(6)))
    assert len({u.id for u in users}) == 1
    assert await count(api) == 1


async def test_an_identifier_is_required(api: Api) -> None:
    with pytest.raises(ValueError):
        await resolve(api, None, None)
