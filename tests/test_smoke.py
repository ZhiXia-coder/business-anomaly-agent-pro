from pathlib import Path

from src.business_anomaly_agent.agents import BusinessAnomalyOrchestrator
from src.business_anomaly_agent.config import AgentConfig


def test_orchestrator_runs(tmp_path):
    project_root = Path(__file__).resolve().parents[1]
    output = tmp_path / "report.md"

    orchestrator = BusinessAnomalyOrchestrator(config=AgentConfig())
    report = orchestrator.run(
        metrics_path=str(project_root / "data" / "sample_metrics.csv"),
        events_path=str(project_root / "data" / "events_calendar.csv"),
        output_path=str(output),
    )

    assert "业务数据异常监控报告" in report
    assert output.exists()
