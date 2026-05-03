from pathlib import Path
from typing import List, Optional

import pandas as pd

from .config import AgentConfig
from .models import AnomalyFinding, DrilldownItem
from .utils import number, pct, safe_float


class DataAgent:
    """数据加载与校验 Agent。"""

    REQUIRED_COLUMNS = {"date", "metric", "value"}

    def load_metrics(self, path: str) -> pd.DataFrame:
        df = pd.read_csv(path)
        missing = self.REQUIRED_COLUMNS - set(df.columns)
        if missing:
            raise ValueError(f"Metrics file is missing required columns: {missing}")

        df["date"] = pd.to_datetime(df["date"])
        df["metric"] = df["metric"].astype(str)
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
        df = df.dropna(subset=["date", "metric", "value"])

        if "channel" not in df.columns:
            df["channel"] = "all"
        if "user_type" not in df.columns:
            df["user_type"] = "all"

        return df.sort_values(["metric", "date", "channel", "user_type"]).reset_index(drop=True)

    def load_events(self, path: Optional[str]) -> pd.DataFrame:
        if not path or not Path(path).exists():
            return pd.DataFrame(columns=["date", "event_name", "event_type", "description"])

        df = pd.read_csv(path)
        if "date" not in df.columns or "event_name" not in df.columns:
            return pd.DataFrame(columns=["date", "event_name", "event_type", "description"])

        df["date"] = pd.to_datetime(df["date"])
        for col in ["event_type", "description"]:
            if col not in df.columns:
                df[col] = ""
        return df


class MetricAgent:
    """指标加工 Agent。"""

    def build_daily_metric_table(self, df: pd.DataFrame) -> pd.DataFrame:
        return (
            df.groupby(["date", "metric"], as_index=False)
            .agg(value=("value", "sum"))
            .sort_values(["metric", "date"])
        )

    def add_features(self, daily: pd.DataFrame, config: AgentConfig) -> pd.DataFrame:
        output = []
        for _, group in daily.groupby("metric"):
            g = group.copy().sort_values("date")
            g["previous_value"] = g["value"].shift(1)
            g["daily_change"] = (g["value"] - g["previous_value"]) / g["previous_value"]
            g["rolling_mean"] = g["value"].shift(1).rolling(config.rolling_window, min_periods=3).mean()
            g["rolling_std"] = g["value"].shift(1).rolling(config.rolling_window, min_periods=3).std()
            g["z_score"] = (g["value"] - g["rolling_mean"]) / g["rolling_std"]

            q1 = g["value"].shift(1).rolling(config.rolling_window, min_periods=4).quantile(0.25)
            q3 = g["value"].shift(1).rolling(config.rolling_window, min_periods=4).quantile(0.75)
            iqr = q3 - q1
            g["iqr_low"] = q1 - config.iqr_multiplier * iqr
            g["iqr_high"] = q3 + config.iqr_multiplier * iqr
            g["iqr_outlier"] = (g["value"] < g["iqr_low"]) | (g["value"] > g["iqr_high"])
            output.append(g)

        return pd.concat(output, ignore_index=True)


class DetectionAgent:
    """异常检测与风险评分 Agent。"""

    def detect(self, featured: pd.DataFrame, config: AgentConfig) -> pd.DataFrame:
        df = featured.copy()
        df["rule_z_score"] = (df["z_score"].abs() >= config.z_threshold).fillna(False)
        df["rule_daily_change"] = (df["daily_change"].abs() >= config.change_threshold).fillna(False)
        df["rule_iqr"] = df["iqr_outlier"].fillna(False)

        df["risk_score"] = 0
        df.loc[df["rule_z_score"], "risk_score"] += 40
        df.loc[df["rule_daily_change"], "risk_score"] += 40
        df.loc[df["rule_iqr"], "risk_score"] += 20
        df["is_anomaly"] = df["risk_score"] > 0
        return df

    def severity(self, risk_score: int, daily_change: Optional[float], z_score: Optional[float]) -> str:
        abs_change = abs(daily_change) if daily_change is not None else 0
        abs_z = abs(z_score) if z_score is not None else 0
        if risk_score >= 80 or abs_change >= 0.5 or abs_z >= 3:
            return "高"
        if risk_score >= 40 or abs_change >= 0.25 or abs_z >= 2:
            return "中"
        return "低"


class ContextAgent:
    """上下文匹配 Agent。"""

    def find_nearby_events(self, date: pd.Timestamp, events: pd.DataFrame, days: int = 1) -> List[str]:
        if events.empty:
            return []
        mask = (events["date"] >= date - pd.Timedelta(days=days)) & (events["date"] <= date + pd.Timedelta(days=days))
        nearby = events.loc[mask].copy()
        results = []
        for _, row in nearby.iterrows():
            text = f"{row['date'].strftime('%Y-%m-%d')} - {row['event_name']}"
            if row.get("event_type"):
                text += f" [{row.get('event_type')}]"
            if row.get("description"):
                text += f": {row.get('description')}"
            results.append(text)
        return results


class DrilldownAgent:
    """维度下钻 Agent。"""

    def drilldown(self, raw: pd.DataFrame, metric: str, date: pd.Timestamp, dimensions: List[str], top_n: int) -> List[DrilldownItem]:
        previous_date = self._get_previous_date(raw, metric, date)
        if previous_date is None:
            return []

        items = []
        for dimension in dimensions:
            if dimension not in raw.columns:
                continue

            current = (
                raw[(raw["metric"] == metric) & (raw["date"] == date)]
                .groupby(dimension, as_index=False)
                .agg(current_value=("value", "sum"))
            )
            previous = (
                raw[(raw["metric"] == metric) & (raw["date"] == previous_date)]
                .groupby(dimension, as_index=False)
                .agg(previous_value=("value", "sum"))
            )

            merged = current.merge(previous, on=dimension, how="outer").fillna(0)
            merged["contribution_change"] = merged["current_value"] - merged["previous_value"]
            merged["abs_change"] = merged["contribution_change"].abs()
            merged = merged.sort_values("abs_change", ascending=False).head(top_n)

            for _, row in merged.iterrows():
                items.append(
                    DrilldownItem(
                        dimension=dimension,
                        dimension_value=str(row[dimension]),
                        current_value=float(row["current_value"]),
                        previous_value=float(row["previous_value"]),
                        contribution_change=float(row["contribution_change"]),
                    )
                )
        return items

    def _get_previous_date(self, raw: pd.DataFrame, metric: str, date: pd.Timestamp) -> Optional[pd.Timestamp]:
        dates = sorted(raw[(raw["metric"] == metric) & (raw["date"] < date)]["date"].unique())
        if not dates:
            return None
        return pd.Timestamp(dates[-1])


class ReasoningAgent:
    """业务归因 Agent。"""

    def reason(self, finding: AnomalyFinding) -> str:
        direction = "上涨" if finding.daily_change is not None and finding.daily_change > 0 else "下跌"
        metric_upper = finding.metric.upper()

        if metric_upper in ["DAU", "MAU", "UV", "PV", "ACTIVE_USERS"]:
            base = f"{finding.metric} 出现异常{direction}，通常需要排查渠道流量、活动曝光、产品入口、页面访问链路、埋点和服务稳定性。"
        elif metric_upper in ["GMV", "REVENUE", "SALES", "ORDER_AMOUNT"]:
            base = f"{finding.metric} 出现异常{direction}，通常需要排查订单转化、支付链路、商品供给、促销活动、客单价、大客户订单和数据口径。"
        elif metric_upper in ["CVR", "CONVERSION", "CONVERSION_RATE"]:
            base = f"{finding.metric} 出现异常{direction}，通常需要排查页面体验、流量质量、转化路径、支付失败率、推荐策略和实验变更。"
        else:
            base = f"{finding.metric} 出现异常{direction}，建议从渠道、用户分层、功能路径、活动节点、系统日志和数据采集口径排查。"

        event_hint = "异常日期附近存在业务事件，可能与活动、实验、投放或系统维护有关。" if finding.nearby_events else ""
        drilldown_hint = ""
        if finding.drilldowns:
            d = finding.drilldowns[0]
            drilldown_hint = f"下钻结果显示，{d.dimension}={d.dimension_value} 的变化贡献最大，变化量为 {number(d.contribution_change)}。"

        return " ".join([x for x in [base, event_hint, drilldown_hint] if x])

    def suggestion(self, finding: AnomalyFinding) -> str:
        if finding.daily_change is not None and finding.daily_change < 0:
            return "优先核对指标口径和埋点任务；检查活动结束、投放减少、核心转化链路、支付、库存、登录、页面加载等关键路径。"
        return "优先确认活动或投放是否带来真实增长；排查刷量、重复统计、埋点重复上报、大客户订单、爆品或短期流量峰值。"


class ReportAgent:
    """报告生成 Agent。"""

    def generate(self, findings: List[AnomalyFinding]) -> str:
        lines = ["# 业务数据异常监控报告\n"]
        if not findings:
            lines.append("本次未发现明显异常。")
            return "\n".join(lines)

        lines.append("## 一、摘要\n")
        lines.append(f"本次共识别出 **{len(findings)}** 个异常点。\n")
        lines.append(f"- 高风险：{sum(1 for f in findings if f.severity == '高')} 个")
        lines.append(f"- 中风险：{sum(1 for f in findings if f.severity == '中')} 个")
        lines.append(f"- 低风险：{sum(1 for f in findings if f.severity == '低')} 个\n")

        lines.append("## 二、异常明细\n")
        for index, f in enumerate(findings, start=1):
            lines.append(f"### {index}. {f.metric} 在 {f.date} 出现{f.anomaly_type}\n")
            lines.append(f"- 当前值：{number(f.value)}")
            lines.append(f"- 前一日值：{number(f.previous_value)}")
            lines.append(f"- 环比变化：{pct(f.daily_change)}")
            lines.append(f"- 滚动均值：{number(f.rolling_mean)}")
            lines.append(f"- Z-Score：{number(f.z_score)}")
            lines.append(f"- IQR 异常：{'是' if f.iqr_outlier else '否'}")
            lines.append(f"- 风险评分：{f.risk_score}/100")
            lines.append(f"- 风险等级：{f.severity}")

            if f.nearby_events:
                lines.append("- 附近业务事件：")
                for event in f.nearby_events:
                    lines.append(f"  - {event}")

            if f.drilldowns:
                lines.append("- 关键维度下钻：")
                for d in f.drilldowns[:6]:
                    lines.append(f"  - {d.dimension}={d.dimension_value}，当前值 {number(d.current_value)}，前值 {number(d.previous_value)}，变化 {number(d.contribution_change)}")

            lines.append(f"- 可能原因：{f.reason}")
            lines.append(f"- 建议动作：{f.suggestion}\n")

        lines.append("## 三、落地建议\n")
        lines.append("建议将该 Agent 接入每日定时任务或数据平台调度系统，对核心指标进行自动巡检。")
        lines.append("对于高风险异常，可自动推送到飞书、企业微信、Slack 或邮件，并附带下钻维度和排查建议。")
        lines.append("后续可接入真实业务库、埋点日志、实验平台和告警系统，进一步提升自动归因准确率。")
        return "\n".join(lines) + "\n"


class BusinessAnomalyOrchestrator:
    """总控 Agent，统一调度所有子 Agent。"""

    def __init__(self, config: AgentConfig):
        self.config = config
        self.data_agent = DataAgent()
        self.metric_agent = MetricAgent()
        self.detection_agent = DetectionAgent()
        self.context_agent = ContextAgent()
        self.drilldown_agent = DrilldownAgent()
        self.reasoning_agent = ReasoningAgent()
        self.report_agent = ReportAgent()

    def run(self, metrics_path: str, events_path: Optional[str], output_path: str) -> str:
        raw = self.data_agent.load_metrics(metrics_path)
        events = self.data_agent.load_events(events_path)
        daily = self.metric_agent.build_daily_metric_table(raw)
        featured = self.metric_agent.add_features(daily, self.config)
        detected = self.detection_agent.detect(featured, self.config)
        findings = self._build_findings(raw, detected, events)
        findings = sorted(findings, key=lambda f: (f.severity != "高", -f.risk_score, f.metric, f.date))
        report = self.report_agent.generate(findings)
        output = Path(output_path)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(report, encoding="utf-8")
        return report

    def _build_findings(self, raw: pd.DataFrame, detected: pd.DataFrame, events: pd.DataFrame) -> List[AnomalyFinding]:
        rows = detected[detected["is_anomaly"]].copy()
        findings = []

        for _, row in rows.iterrows():
            date = pd.Timestamp(row["date"])
            daily_change = safe_float(row.get("daily_change"))
            z_score = safe_float(row.get("z_score"))
            risk_score = int(row.get("risk_score", 0))

            finding = AnomalyFinding(
                date=date.strftime("%Y-%m-%d"),
                metric=str(row["metric"]),
                value=float(row["value"]),
                previous_value=safe_float(row.get("previous_value")),
                daily_change=daily_change,
                rolling_mean=safe_float(row.get("rolling_mean")),
                rolling_std=safe_float(row.get("rolling_std")),
                z_score=z_score,
                iqr_outlier=bool(row.get("iqr_outlier", False)),
                anomaly_type="异常上涨" if daily_change is not None and daily_change > 0 else "异常下跌",
                severity=self.detection_agent.severity(risk_score, daily_change, z_score),
                risk_score=risk_score,
            )

            finding.nearby_events = self.context_agent.find_nearby_events(date, events)
            finding.drilldowns = self.drilldown_agent.drilldown(
                raw=raw,
                metric=finding.metric,
                date=date,
                dimensions=["channel", "user_type"],
                top_n=self.config.top_n_drilldown,
            )
            finding.reason = self.reasoning_agent.reason(finding)
            finding.suggestion = self.reasoning_agent.suggestion(finding)
            findings.append(finding)

        return findings
