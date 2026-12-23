"""Operator commands.

    python -m app.cli create-admin EMAIL "Display Name"
    python -m app.cli set-status EMAIL active|suspended "reason"
    python -m app.cli init-storage      create the media buckets if missing
    python -m app.cli purge-media       retry removal of deleted or abandoned files
    python -m app.cli chat              try the WhatsApp chat here (not in production)
    python -m app.cli chat --demo       the same, with made-up listings that are not kept

The password is read from a prompt (or ADMIN_PASSWORD), never from the command line.
"""

import argparse
import asyncio
import getpass
import os
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.database import create_engine
from app.core.errors import ServiceUnavailable
from app.modules.administration import service as administration
from app.modules.agents import documents
from app.modules.audit_logs import service as audit
from app.modules.authentication import passwords
from app.modules.authentication.schemas import PASSWORD_MAX, PASSWORD_MIN
from app.modules.conversations import console
from app.modules.media import service as media
from app.modules.media.storage import ObjectStorage
from app.modules.users import repository as users
from app.modules.users.models import Role, User, UserStatus


class CommandError(Exception):
    pass


async def create_admin(session: AsyncSession, email: str, name: str, password: str) -> User:
    try:
        email = TypeAdapter(EmailStr).validate_python(email).lower()
    except ValidationError as exc:
        raise CommandError("Invalid email address") from exc
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        raise CommandError(f"Password must be {PASSWORD_MIN} to {PASSWORD_MAX} characters")
    if await users.get_by_email(session, email):
        raise CommandError("An account with this email already exists")
    user = User(
        email=email,
        display_name=name,
        role=Role.ADMIN,
        password_hash=await passwords.hash_password(password),
    )
    session.add(user)
    await session.flush()
    audit.record(
        session, actor_id=None, action="user.create_admin", entity_type="user", entity_id=user.id
    )
    await session.commit()
    return user


async def set_status(session: AsyncSession, email: str, status: str, reason: str) -> None:
    user = await users.get_by_email(session, email)
    if user is None:
        raise CommandError("No account with this email")
    await administration.set_user_status(
        session, actor=None, user_id=user.id, status=UserStatus(status), reason=reason
    )


async def run_storage(command: str, session: AsyncSession, settings: Settings) -> None:
    storage = ObjectStorage.from_settings(settings)
    private = ObjectStorage.from_settings(settings, documents=True)
    if storage is None or private is None:
        raise CommandError("Set STORAGE_ENDPOINT, STORAGE_BUCKET and the storage keys")
    try:
        if command == "init-storage":
            await storage.ensure_bucket()
            await private.ensure_bucket()
        else:
            images = await media.purge_pending(session, storage)
            files = await documents.purge_pending(session, private)
            done, failed = images[0] + files[0], images[1] + files[1]
            print(f"purged {done}, failed {failed}")
            if failed:
                raise CommandError("Some objects could not be removed; run again later")
    except ServiceUnavailable as exc:
        raise CommandError(exc.detail) from exc


async def run(args: argparse.Namespace, settings: Settings) -> None:
    engine = create_engine(settings)
    try:
        if args.command == "chat":
            if settings.app_env == "production":
                raise CommandError("chat is for development and testing only")
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            storage = ObjectStorage.from_settings(settings)
            await console.chat(sessions, storage, samples=args.demo)
            return
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            if args.command in ("init-storage", "purge-media"):
                await run_storage(args.command, session, settings)
            elif args.command == "create-admin":
                password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password: ")
                await create_admin(session, args.email, args.name, password)
            else:
                await set_status(session, args.email, args.status, args.reason)
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin")
    admin.add_argument("email")
    admin.add_argument("name")
    status = commands.add_parser("set-status")
    status.add_argument("email")
    status.add_argument("status", choices=[s.value for s in UserStatus])
    status.add_argument("reason")
    commands.add_parser("init-storage")
    commands.add_parser("purge-media")
    chat = commands.add_parser("chat")
    chat.add_argument("--demo", action="store_true", help="add made-up listings for this session")
    args = parser.parse_args(argv)
    try:
        asyncio.run(run(args, get_settings()))
    except CommandError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
