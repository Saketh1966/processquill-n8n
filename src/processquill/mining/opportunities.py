"""Automation opportunity ranking from discovered bottlenecks and conformance gaps."""

from __future__ import annotations

from processquill.models import (
    AutomationOpportunity,
    ConformanceReport,
    MiningReport,
)


def identify_automation_opportunities(
    mining: MiningReport,
    conformance: ConformanceReport | None = None,
) -> list[AutomationOpportunity]:
    """Derive prioritized n8n automation opportunities from mining & conformance reports."""
    opportunities: list[AutomationOpportunity] = []

    # 1. Top queue/sojourn bottlenecks
    for metric in mining.activity_metrics[:3]:
        if metric.mean_incoming_wait_minutes >= 25.0 or metric.bottleneck_score >= 45.0:
            affected = int(round(metric.case_coverage * mining.total_cases))
            # Conservative simulated cycle-time saving estimate (45% wait compression)
            est_saved = round(metric.mean_incoming_wait_minutes * 0.45, 1)
            severity = "HIGH" if metric.bottleneck_score >= 70.0 else "MEDIUM"
            opportunities.append(
                AutomationOpportunity(
                    opportunity_id=f"OPP-BN-{metric.activity.lower().replace(' ', '_')}",
                    title=f"Automate & Parallelize '{metric.activity}'",
                    pattern_type="BOTTLENECK_AUTO_APPROVAL",
                    target_activity=metric.activity,
                    severity=severity,
                    impact_score=metric.bottleneck_score,
                    estimated_minutes_saved_per_case=est_saved,
                    affected_cases=affected,
                    recommended_n8n_pattern="Webhook -> Idempotency Guard -> Automated Risk/Rule Check -> Conditional Auto-Approve vs HITL Escalation",
                    rationale=(
                        f"Mean incoming wait is {metric.mean_incoming_wait_minutes:.1f} min "
                        f"(P95 {metric.p95_incoming_wait_minutes:.1f} min) across {affected} cases."
                    ),
                )
            )

    # 2. Rework loop elimination
    rework_acts = [m for m in mining.activity_metrics if m.rework_count > 0]
    rework_acts.sort(key=lambda m: -m.rework_count)
    if rework_acts:
        top_rw = rework_acts[0]
        opportunities.append(
            AutomationOpportunity(
                opportunity_id=f"OPP-RW-{top_rw.activity.lower().replace(' ', '_')}",
                title=f"Eliminate Ping-Pong Rework on '{top_rw.activity}'",
                pattern_type="REWORK_SMART_ROUTING",
                target_activity=top_rw.activity,
                severity="HIGH" if top_rw.rework_count >= 15 else "MEDIUM",
                impact_score=round(min(100.0, 50.0 + top_rw.rework_count * 1.2), 2),
                estimated_minutes_saved_per_case=round(max(12.0, top_rw.mean_incoming_wait_minutes * 0.5), 1),
                affected_cases=top_rw.rework_count,
                recommended_n8n_pattern="Webhook -> Payload Completeness Validator -> Smart Tier Router (Switch) -> Direct L2 / Owner Assignment",
                rationale=f"Detected {top_rw.rework_count} repeated executions of '{top_rw.activity}' indicating handoff ping-pong.",
            )
        )

    # 3. Conformance pre-flight gate
    if conformance and conformance.non_conformant_cases > 0:
        top_dev = max(conformance.deviation_breakdown.items(), key=lambda x: x[1])[0]
        opportunities.append(
            AutomationOpportunity(
                opportunity_id=f"OPP-CF-{top_dev.lower()}",
                title=f"Enforce Pre-Flight Conformance Gate ({top_dev})",
                pattern_type="CONFORMANCE_PREFLIGHT_GATE",
                target_activity=top_dev,
                severity="CRITICAL" if conformance.conformance_rate < 0.85 else "HIGH",
                impact_score=round(min(100.0, (1.0 - conformance.conformance_rate) * 250.0 + 40.0), 2),
                estimated_minutes_saved_per_case=18.0,
                affected_cases=conformance.non_conformant_cases,
                recommended_n8n_pattern="Webhook -> Conformance Check API -> Switch (COMPLIANT/DEVIANT) -> Quarantine & Audit Alert + Error DLQ",
                rationale=(
                    f"{conformance.non_conformant_cases}/{conformance.total_cases} cases violated the normative "
                    f"Petri net (mean fitness {conformance.mean_fitness:.3f}); top deviation: {top_dev}."
                ),
            )
        )

    opportunities.sort(key=lambda o: -o.impact_score)
    return opportunities
