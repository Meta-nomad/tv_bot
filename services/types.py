from enum import Enum
from dataclasses import dataclass

from utils.formatters import TickerAnalysisResult


class AnalysisStatus(str, Enum):
    SUCCESS = "success"
    NOT_FOUND = "not_found"
    INSUFFICIENT = "insufficient"


@dataclass
class AnalysisOutcome:
    status: AnalysisStatus
    result: TickerAnalysisResult | None = None
