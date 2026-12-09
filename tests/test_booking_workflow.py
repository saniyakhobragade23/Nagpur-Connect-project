from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.models import BookingStatus, Role
from app.services import transition_booking


class FlushRecorder:
    def __init__(self) -> None:
        self.added = []

    def add(self, item) -> None:
        self.added.append(item)

    async def flush(self) -> None:
        return None


@pytest.mark.asyncio
async def test_booking_transition_records_status_history() -> None:
    db = FlushRecorder()
    booking = SimpleNamespace(id=uuid4(), status=BookingStatus.PENDING)
    owner = SimpleNamespace(id=uuid4(), role=Role.OWNER)

    await transition_booking(db, booking, owner, BookingStatus.ACCEPTED, "Confirmed")

    assert booking.status is BookingStatus.ACCEPTED
    history = db.added[0]
    assert history.old_status is BookingStatus.PENDING
    assert history.new_status is BookingStatus.ACCEPTED
    assert history.note == "Confirmed"


@pytest.mark.asyncio
async def test_terminal_booking_cannot_be_reopened() -> None:
    db = FlushRecorder()
    booking = SimpleNamespace(id=uuid4(), status=BookingStatus.COMPLETED)
    owner = SimpleNamespace(id=uuid4(), role=Role.OWNER)

    with pytest.raises(HTTPException) as error:
        await transition_booking(db, booking, owner, BookingStatus.ACCEPTED)

    assert error.value.status_code == 409
    assert db.added == []
