"""
Description:
Defines the Goal database model used to store a user's savings goals
(Req 30 - Financial Goals Creation).

Responsibilities:
- Store each goal's name, target amount, amount saved and target date
- Associate goals with the user who created them

Dependencies:
- SQLAlchemy
- services.encryption (EncryptedString, EncryptedDecimal)

The name and amounts are encrypted like transaction data (Req 11). The
target date is stored as a plain date so it can be compared and sorted.

Author: Maxwell Phachanla, with Claude Opus 5.5
"""

from extensions import db
from services.encryption import EncryptedDecimal, EncryptedString


class Goal(db.Model):
    __tablename__ = "goals"

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=False,
        index=True
    )

    name = db.Column(
        EncryptedString(),
        nullable=False
    )

    target_amount = db.Column(
        EncryptedDecimal(),
        nullable=False
    )

    saved_amount = db.Column(
        EncryptedDecimal(),
        nullable=False
    )

    target_date = db.Column(
        db.Date,
        nullable=False
    )
