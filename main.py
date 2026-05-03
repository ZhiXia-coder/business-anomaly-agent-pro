import argparse
from pathlib import Path

from src.business_anomaly_agent.agents import BusinessAnomalyOrchestrator
from src.business_anomaly_agent.config import AgentConfig


def parse_args():
    parser = argparse.ArgumentParser(description="Business Anomaly Agent Pro")
    parser.add_argument("--metrics", default="data/sample_metrics.csv")
    parser.add_argument("--events", default="data/events_calendar.csv")
    parser.add_argument("--output", default="reports/anomaly_report.md")
    parser.add_argument("--rolling-window", type=int, default=7)
    parser.add_argument("--z-threshold", type=float, default=2.0)
    parser.add_argument("--change-threshold", type=float, default=0.25)
    parser.add_argument("--iqr-multiplier", type=float, default=1.5)
    parser.add_argument("--top-n-drilldown", type=int, default=5)
    return parser.parse_args()


def main():
    args = parse_args()
    config = AgentConfig(
        rolling_window=args.rolling_window,
        z_threshold=args.z_threshold,
        change_threshold=args.change_threshold,
        iqr_multiplier=args.iqr_multiplier,
        top_n_drilldown=args.top_n_drilldown,
    )
    orchestrator = BusinessAnomalyOrchestrator(config=config)
    report = orchestrator.run(args.metrics, args.events, args.output)
    print(report)
    print(f"\nReport saved to: {Path(args.output).resolve()}")


if __name__ == "__main__":
    main()
