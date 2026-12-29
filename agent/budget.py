"""全实例共用按月人民币分预留。调用失败也不退回，避免超时后重复扣费。"""
from datetime import datetime, timedelta, timezone
from sqlalchemy import update, case, or_
from sqlalchemy.exc import IntegrityError
from db.models import ModelBudget as B
from db.session import session_scope


def reserve(fen: int, *, now=None):
    if type(fen) is not int or not 1 <= fen <= 3000:
        return False
    zone = timezone(timedelta(hours=8))
    instant = (now or datetime.now(zone)).astimezone(zone)
    month = instant.strftime("%Y-%m")
    minute = int(instant.timestamp()) // 60
    for attempt in range(2):
        try:
            with session_scope() as db:
                if not db.get(B, month):
                    db.add(B(month=month, reserved=fen, minute=minute, calls=1))
                    db.flush()
                    return True
                result = db.execute(update(B).where(
                    B.month == month, B.reserved <= 3000 - fen,
                    or_(B.minute < minute, (B.minute == minute) & (B.calls < 6)),
                ).values(reserved=B.reserved+fen, minute=minute,
                         calls=case((B.minute == minute, B.calls+1), else_=1))
                  .execution_options(synchronize_session=False))
                return result.rowcount == 1
        except IntegrityError:
            if attempt:
                return False
    return False
