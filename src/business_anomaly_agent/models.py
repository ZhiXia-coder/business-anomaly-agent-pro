from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class DrilldownItem:
    dimension: str
    dimension_value: str
    current_value: float
    previous_value: Optional[float]
    contribution_change: Optional[float]


@dataclass
class AnomalyFinding:
    date: str
    metric: str
    value: float
    previous_value: Optional[float]
    daily_change: Optional[float]
    rolling_mean: Optional[float]
    rolling_std: Optional[float]
    z_score: Optional[float]
    iqr_outlier: bool
    anomaly_type: str
    severity: str
    risk_score: int
    nearby_events: List[str] = field(default_factory=list)
    drilldowns: List[DrilldownItem] = field(default_factory=list)
    reason: str = ""
    suggestion: str = ""
