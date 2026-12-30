"""What a note's editor is told before it is typed (POST-A-585)."""
from __future__ import annotations

from typing import Literal, Optional

from models.answers import Part


class RateOfTheDay(Part):
    rate: str
    source: str


class NoteRateChoice(Part):
    rate_basis: Literal["document_rate", "own_day_rate"]
    label: str
    effect: str


class ParagraphOfTheStandard(Part):
    paragraph: str
    words: str


class LastNoteAnswer(Part):
    rate_basis: Literal["document_rate", "own_day_rate"]
    note_no: str
    note_date: str


class NoteCurrencyQuestion(Part):
    currency: str
    minor_unit: int
    exchange_rate: str
    document_no: str
    document_open_minor: int
    document_left_to_take_back_minor: Optional[int]
    note_date: str
    rate_of_the_day: Optional[RateOfTheDay]
    question: str
    choices: list[NoteRateChoice]
    standard: list[ParagraphOfTheStandard]
    last_answer: Optional[LastNoteAnswer]
    no_rate_on_record: Optional[str]
