"""Try the chat in a terminal, without WhatsApp. It uses the real flow and database."""

import signal
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.conversations import demo, flow
from app.modules.conversations.messages import Message
from app.modules.conversations.models import Conversation
from app.modules.media.storage import ObjectStorage
from app.modules.users.models import Role, User

HELP = "Type a message, a choice number, 'loc 6.45,3.47' to share a location, or 'quit'."


def render(message: Message) -> tuple[str, list[str]]:
    """The text to show and the ids of any choices, in order."""
    if message["type"] == "text":
        return message["text"]["body"], []
    if message["type"] == "image":
        return f"[photo]\n{message['image']['caption']}", []
    interactive = message["interactive"]
    body = interactive["body"]["text"]
    action = interactive["action"]
    if interactive["type"] == "button":
        choices = [b["reply"] for b in action["buttons"]]
    elif interactive["type"] == "list":
        choices = action["sections"][0]["rows"]
    else:
        return body, []
    titles = [
        c["title"] + (f" - {c['description']}" if c.get("description") else "") for c in choices
    ]
    return body, [c["id"] for c in choices] + titles


def read_input(line: str, choices: list[str]) -> flow.Incoming:
    ids = choices[: len(choices) // 2]
    if line.isdigit() and 1 <= int(line) <= len(ids):
        return flow.Incoming("reply", reply_id=ids[int(line) - 1])
    if line.lower().startswith("loc "):
        try:
            latitude, longitude = (float(part) for part in line[4:].split(","))
        except ValueError:
            return flow.Incoming("other")
        if -90 <= latitude <= 90 and -180 <= longitude <= 180:
            return flow.Incoming("location", latitude=latitude, longitude=longitude)
        return flow.Incoming("other")
    return flow.Incoming("text", text=line[:1000])


def ask() -> str | None:
    """The next line, or None on Ctrl+C or end of input."""
    # asyncio's Ctrl+C handler cannot interrupt input(), so use Python's while waiting.
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        return input("\n> ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    finally:
        signal.signal(signal.SIGINT, previous)


async def chat(
    sessions: async_sessionmaker[AsyncSession],
    storage: ObjectStorage | None,
    *,
    samples: bool = False,
) -> None:
    """A throwaway visitor: nothing about the conversation or account is kept."""
    async with sessions() as session:
        user = User(
            whatsapp_user_id=f"ZZ.console{uuid.uuid4().hex}",
            display_name="Console visitor",
            role=Role.SEEKER,
        )
        session.add(user)
        await session.flush()
        conversation = Conversation(user_id=user.id, state="menu", context={})
        session.add(conversation)
        await session.flush()
        if samples:
            await demo.add_samples(session)
            print("Sample listings added for this session only. They are not real.")

        print(HELP)
        replies = [flow.welcome("Welcome! ")]
        while True:
            choices: list[str] = []
            for reply in replies:
                body, options = render(reply)
                print(f"\n{body}")
                if options:
                    choices = options
                    for number, title in enumerate(options[len(options) // 2 :], 1):
                        print(f"  {number}. {title}")
            line = ask()  # blocking is fine: nothing else runs in this process
            if line is None or line.lower() in ("quit", "exit"):
                break
            incoming = read_input(line, choices)
            replies = await flow.respond(session, storage, conversation, user, incoming)
        await session.rollback()
