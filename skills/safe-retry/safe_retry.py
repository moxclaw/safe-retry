"""safe_retry: do not send the same thing twice after a timeout.

One file, standard library only. Copy it into your project.

    marker = f"ref:{uuid4().hex[:8]}"       # something only THIS write carries
    result = safe_send(
        send=lambda: api.post_comment(f"{body}\n{marker}", timeout=30),
        find=lambda: next((c for c in api.my_comments() if marker in c.body), None),
        lag=LISTING_LAG_SECONDS,            # measure it. None if you do not know
    )

Already sent it and got a timeout? Pass already_sent=True, with the marker or text of that attempt.

result.status is one of:
    "landed"      the write is there. Do not send it again.
    "unresolved"  nobody can say if it landed. Do not send it again without a person or a better check.
"""
from __future__ import annotations

import inspect
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

__all__ = ["safe_send", "Result", "NotSent"]


class NotSent(Exception):
    """Raise this from send() ONLY when the destination says the write had no effect
    (for example, a validation error). A timeout or a dropped connection is not that."""


@dataclass
class Result:
    status: str  # "landed" or "unresolved"
    found: Any = None  # what find() returned, when status is "landed"
    sends: int = 0  # sends made by this call
    reason: str = ""


def safe_send(
    send: Callable[[], Any],
    find: Callable[[], Any],
    *,
    lag: Optional[float],
    already_sent: bool = False,
    idempotent: bool = False,
    max_sends: int = 2,
    sleep: Callable[[float], None] = time.sleep,
) -> Result:
    """Look first, send at most when it is safe, and trust only a read-back.

    send: performs the write. Give it its own timeout: if it hangs, this function hangs.
          Its return value is ignored, because a 200 is not proof.
    find: reads the destination. Returns the written object, or None if it is not there.
          It must match THIS write only (an id, key or marker). An older object with the
          same text would read as "landed". Raise if the read itself fails.
    lag:  longest time the destination takes to show a write. None if you do not know.
    already_sent: True if an earlier attempt was made and you do not know its outcome.
    idempotent: True only if the destination documents that a repeat of this exact send
          (same idempotency key) is safe.

    NotSent from the very first send propagates to you: nothing was written, so fix the request.
    """
    if max_sends < 1:
        raise ValueError("max_sends must be 1 or more")

    def look() -> Any:
        found = find()
        if inspect.isawaitable(found):
            raise TypeError("find must not be async")
        return found

    sends = 0
    if not already_sent:
        try:
            found = look()
        except Exception as exc:
            return Result("unresolved", reason=f"read failed before sending, nothing sent: {type(exc).__name__}")
        if found:
            return Result("landed", found=found)

    skip_send = already_sent
    while True:
        error = ""
        if not skip_send:
            sends += 1
            try:
                send()
            except NotSent:
                if sends == 1 and not already_sent:
                    raise
                # This answer is about this attempt. It says nothing about the earlier one.
                return Result("unresolved", sends=sends, reason="a repeat was refused, the earlier attempt is still unknown")
            except Exception as exc:  # timeout, reset, 5xx: the write may still have landed
                error = f"send raised {type(exc).__name__}"
        skip_send = False

        try:
            found = look()
            if not found and lag is not None:
                sleep(lag)  # a miss before the lag has passed proves nothing
                found = look()
        except Exception as exc:
            return Result("unresolved", sends=sends, reason=f"read-back failed: {type(exc).__name__}")

        if found:
            return Result("landed", found=found, sends=sends)
        if lag is None:
            return Result("unresolved", sends=sends, reason="not visible, and the publication lag is unknown")
        if not idempotent:
            return Result("unresolved", sends=sends, reason=error or "not visible, and a repeat is not documented as safe")
        if sends >= max_sends:
            return Result("unresolved", sends=sends, reason=f"not visible after {sends} sends")
