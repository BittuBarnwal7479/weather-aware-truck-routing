from enum import IntEnum


class RiskLevel(IntEnum):
    """Risk levels, ordered from least to most dangerous.

    The order comes from the assessment. The integer values are the risk
    scores used for the average risk (docs/ASSUMPTIONS.md item 9).
    """

    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def score(self) -> int:
        return int(self)

    @property
    def label(self) -> str:
        return self.name.replace('_', ' ').title()
