from base64 import b64decode
from binascii import Error as Base64Error
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import current_user
from app.db import get_db, utcnow
from app.models.feedback import Feedback, FeedbackCategory, FeedbackComment, FeedbackImage, FeedbackStatus
from app.models.user import Role, User

router = APIRouter(prefix="/api/feedback", tags=["feedback"])
MAX_IMAGES = 3
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_ENCODED_IMAGE = 4 * ((MAX_IMAGE_BYTES + 2) // 3)
MAX_TEXT = 6000
MAX_REQUEST_BYTES = MAX_IMAGES * MAX_ENCODED_IMAGE + 64 * 1024


class TextBlock(BaseModel):
    type: Literal["text"]
    text: str = Field(max_length=MAX_TEXT)


class ImageBlock(BaseModel):
    type: Literal["image"]
    media_type: Literal["image/png", "image/jpeg"]
    content: str = Field(min_length=1, max_length=MAX_ENCODED_IMAGE)


class FeedbackInput(BaseModel):
    category: FeedbackCategory
    area: str = Field(default="", max_length=100)
    reference: str = Field(default="", max_length=100)
    blocks: list[Annotated[TextBlock | ImageBlock, Field(discriminator="type")]] = Field(min_length=1, max_length=16)


class StatusInput(BaseModel):
    status: FeedbackStatus


class CommentInput(BaseModel):
    text: str = Field(min_length=1, max_length=3000)


def _require_admin(user: User) -> None:
    if user.role != Role.ADMIN.value:
        raise HTTPException(403, {"code": "admin_only"})


def _load(db: Session, feedback_id: int, user: User) -> Feedback:
    entry = db.get(Feedback, feedback_id)
    if entry is None or (entry.author != user.username and user.role != Role.ADMIN.value):
        raise HTTPException(404, {"code": "not_found"})
    return entry


def _summary(entry: Feedback) -> dict:
    text = " ".join(block["text"].strip() for block in entry.blocks if block["type"] == "text")
    return {
        "id": entry.id, "number": f"FB-{entry.id:04d}", "category": entry.category, "status": entry.status,
        "author": entry.author, "area": entry.area, "reference": entry.reference,
        "summary": " ".join(text.split())[:180], "created_at": entry.created_at, "updated_at": entry.updated_at,
    }


def _detail(db: Session, entry: Feedback) -> dict:
    comments = db.scalars(
        select(FeedbackComment).where(FeedbackComment.feedback_id == entry.id).order_by(FeedbackComment.id)
    )
    return {**_summary(entry), "blocks": entry.blocks, "comments": [
        {"id": c.id, "author": c.author, "text": c.text, "created_at": c.created_at} for c in comments
    ]}


async def _read_feedback(request: Request) -> FeedbackInput:
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_REQUEST_BYTES:
            raise HTTPException(413, {"code": "feedback_too_large"})
        content.extend(chunk)
    try:
        return FeedbackInput.model_validate_json(content)
    except ValidationError:
        raise HTTPException(422, {"code": "invalid_feedback"}) from None


def _image_bytes(block: ImageBlock) -> bytes:
    try:
        content = b64decode(block.content, validate=True)
    except (Base64Error, ValueError):
        raise HTTPException(422, {"code": "image_invalid"}) from None
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(413, {"code": "image_too_large"})
    if block.media_type == "image/png":
        valid = content.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and content.endswith(b"IEND\xaeB\x60\x82")
    else:
        valid = content.startswith(b"\xff\xd8\xff") and content.endswith(b"\xff\xd9")
    if not valid:
        raise HTTPException(422, {"code": "image_invalid"})
    return content


@router.post("", status_code=201)
async def create_feedback(request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    body = await _read_feedback(request)
    texts = [block.text for block in body.blocks if isinstance(block, TextBlock)]
    if not any(text.strip() for text in texts) or sum(map(len, texts)) > MAX_TEXT:
        raise HTTPException(422, {"code": "description_invalid"})
    if sum(isinstance(block, ImageBlock) for block in body.blocks) > MAX_IMAGES:
        raise HTTPException(422, {"code": "too_many_images"})

    blocks = []
    images = []
    for block in body.blocks:
        if isinstance(block, TextBlock):
            if block.text:
                blocks.append({"type": "text", "text": block.text})
        else:
            position = len(images) + 1
            images.append(FeedbackImage(position=position, media_type=block.media_type, content=_image_bytes(block)))
            blocks.append({"type": "image", "position": position})
    entry = Feedback(
        author=user.username, category=body.category.value, area=body.area.strip(),
        reference=body.reference.strip(), blocks=blocks,
    )
    db.add(entry)
    db.flush()
    for item in images:
        item.feedback_id = entry.id
        db.add(item)
    db.commit()
    return _summary(entry)


@router.get("")
def list_feedback(
    scope: Literal["mine", "all"] = "mine",
    category: FeedbackCategory | None = None,
    status: FeedbackStatus | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    stmt = select(Feedback).order_by(Feedback.updated_at.desc(), Feedback.id.desc())
    if scope == "all":
        _require_admin(user)
    else:
        stmt = stmt.where(Feedback.author == user.username)
    if category:
        stmt = stmt.where(Feedback.category == category.value)
    if status:
        stmt = stmt.where(Feedback.status == status.value)
    return [_summary(entry) for entry in db.scalars(stmt)]


@router.get("/{feedback_id}")
def get_feedback(feedback_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return _detail(db, _load(db, feedback_id, user))


@router.get("/{feedback_id}/images/{position}")
def get_image(feedback_id: int, position: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _load(db, feedback_id, user)
    image = db.get(FeedbackImage, (feedback_id, position))
    if image is None:
        raise HTTPException(404, {"code": "not_found"})
    return Response(
        image.content, media_type=image.media_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@router.patch("/{feedback_id}/status")
def update_status(
    feedback_id: int, body: StatusInput, db: Session = Depends(get_db), user: User = Depends(current_user),
):
    _require_admin(user)
    entry = _load(db, feedback_id, user)
    entry.status = body.status.value
    entry.updated_at = utcnow()
    db.commit()
    return _detail(db, entry)


@router.post("/{feedback_id}/comments", status_code=201)
def add_comment(
    feedback_id: int, body: CommentInput, db: Session = Depends(get_db), user: User = Depends(current_user),
):
    _require_admin(user)
    entry = _load(db, feedback_id, user)
    if not body.text.strip():
        raise HTTPException(422, {"code": "comment_empty"})
    db.add(FeedbackComment(feedback_id=entry.id, author=user.username, text=body.text.strip()))
    entry.updated_at = utcnow()
    db.commit()
    return _detail(db, entry)
