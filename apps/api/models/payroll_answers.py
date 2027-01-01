"""What payroll's routes answer, for the ones that say so (POST-A-996)."""
from typing import Literal

from models.answers import Part


class StateLevy(Part):
    """What payroll does about one levy of a State, and the sentence that says so. `not_built`: it is, or may be, owed and nothing is deducted."""
    status: Literal["worked_out", "recorded", "by_town", "none", "not_built"]
    note: str


class LeftOut(Part):
    value: str
    label: str


class WelfareFundLevy(StateLevy):
    """`leaves_out`: who the State's Act does not count, in its own words."""
    leaves_out: list[LeftOut]


class WorkState(Part):
    code: str
    name: str
    professional_tax: StateLevy
    labour_welfare_fund: WelfareFundLevy


class WorkStates(Part):
    states: list[WorkState]
