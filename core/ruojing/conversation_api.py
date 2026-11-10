"""Persistent project chat navigation; execution still uses the existing run gateway."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .conversations import CHAT_ID

router = APIRouter(prefix="/api/projects/{pid}/conversations", tags=["conversations"])


class CreateChat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str | None = Field(None, pattern=CHAT_ID)


def operate(request, pid, action):
    store = request.app.state.services.storage
    try:
        store.get_project(pid)
        return action(store.conversations)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    except OSError as error:
        raise HTTPException(503, "聊天数据暂时无法读写，请检查存储位置后重试") from error


@router.get("")
async def list_chats(request: Request, pid: str):
    return operate(request, pid, lambda chats: chats.list(pid))


@router.post("")
async def create_chat(request: Request, pid: str, body: CreateChat):
    return operate(request, pid, lambda chats: chats.create(pid, source_id=body.source_id))


@router.post("/{cid}/activate")
async def activate_chat(request: Request, pid: str, cid: str):
    return operate(request, pid, lambda chats: chats.activate(pid, cid))
