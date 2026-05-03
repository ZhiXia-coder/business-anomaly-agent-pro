from dataclasses import dataclass


@dataclass
class AgentConfig:
    rolling_window: int = 7
    z_threshold: float = 2.0
    change_threshold: float = 0.25
    iqr_multiplier: float = 1.5
    top_n_drilldown: int = 5
