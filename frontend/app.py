"""Interactive Streamlit + Plotly dashboard for ProcessQuill."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from processquill.config import get_settings
from processquill.data_gen import generate_synthetic_event_log
from processquill.mining.conformance import run_conformance_check
from processquill.mining.discovery import run_process_discovery
from processquill.mining.opportunities import identify_automation_opportunities
from processquill.models import ProcessDomain
from processquill.n8n.simulator import LocalN8nSimulator
from processquill.n8n.synthesizer import synthesize_n8n_workflow
from processquill.n8n.validator import validate_n8n_workflow
from processquill.storage.audit_db import ProcessQuillStore

st.set_page_config(
    page_title="ProcessQuill — Process Mining & n8n Synthesis",
    page_icon="⚙️",
    layout="wide",
)

cfg = get_settings()
store = ProcessQuillStore(cfg.db_path)

if "simulator" not in st.session_state:
    st.session_state.simulator = LocalN8nSimulator()

st.title("ProcessQuill — Process Mining & Validated n8n Workflow Studio")
st.caption(
    "PM4Py Process Discovery · Token-Based Replay Conformance · Bottleneck Scoring · "
    "Importable n8n Workflow Synthesis & Simulation (Synthetic Demonstration Data)"
)

with st.sidebar:
    st.header("1. Synthetic Event Log")
    domain_choice = st.selectbox(
        "Business Process Domain",
        [ProcessDomain.O2C, ProcessDomain.ITSM, ProcessDomain.CLAIMS],
        format_func=lambda d: {"o2c": "Order-to-Cash (O2C)", "itsm": "IT Incident Triage (ITSM)", "claims": "Insurance Claims"}[d.value],
    )
    num_cases = st.slider("Cases", 30, 500, 150, step=10)
    seed = st.number_input("Seed", min_value=1, max_value=9999, value=42)
    deviation_rate = st.slider("Deviation Rate", 0.0, 0.5, 0.18, step=0.02)
    bottleneck_rate = st.slider("Bottleneck Rate", 0.0, 0.7, 0.35, step=0.05)

    if st.button("Generate & Mine Event Log", type="primary", use_container_width=True):
        ds = generate_synthetic_event_log(
            domain=domain_choice,
            num_cases=num_cases,
            seed=int(seed),
            deviation_rate=deviation_rate,
            bottleneck_rate=bottleneck_rate,
        )
        store.save_dataset(ds.dataset_id, ds.domain, ds.events)
        store.append_audit("streamlit-ui", "GENERATE_AND_MINE", ds.dataset_id, "SUCCESS", {"cases": num_cases})
        st.session_state.active_dataset_id = ds.dataset_id
        st.success(f"Loaded {ds.dataset_id} ({len(ds.events)} events)")

datasets = store.list_datasets()
if "active_dataset_id" not in st.session_state:
    if datasets:
        st.session_state.active_dataset_id = datasets[0]["dataset_id"]
    else:
        ds = generate_synthetic_event_log(ProcessDomain.O2C, 150, 42)
        store.save_dataset(ds.dataset_id, ds.domain, ds.events)
        st.session_state.active_dataset_id = ds.dataset_id

active_id = st.session_state.active_dataset_id
loaded = store.get_dataset(active_id)
if not loaded:
    st.error("No dataset available.")
    st.stop()

domain, events = loaded
mining = run_process_discovery(active_id, domain, events)
conformance = run_conformance_check(active_id, domain, events)
opportunities = identify_automation_opportunities(mining, conformance)

tabs = st.tabs([
    "Process Discovery & Bottlenecks",
    "Conformance Checking",
    "n8n Workflow Synthesizer",
    "Fault & Idempotency Simulator",
    "Audit & Benchmarks",
])

with tabs[0]:
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Cases", mining.total_cases)
    c2.metric("Events", mining.total_events)
    c3.metric("Variants", mining.unique_variants)
    c4.metric("P50 Cycle (min)", f"{mining.p50_cycle_minutes:.1f}")
    c5.metric("P95 Cycle (min)", f"{mining.p95_cycle_minutes:.1f}")

    st.subheader("Activity Bottleneck Ranking (PM4Py Transition Wait + Rework)")
    act_df = pd.DataFrame([m.model_dump() for m in mining.activity_metrics])
    fig_bn = px.bar(
        act_df,
        x="bottleneck_score",
        y="activity",
        orientation="h",
        color="mean_incoming_wait_minutes",
        hover_data=["p95_incoming_wait_minutes", "rework_count", "case_coverage"],
        title="Bottleneck Priority Score [0-100] & Mean Incoming Wait (min)",
        color_continuous_scale="YlOrRd",
    )
    fig_bn.update_layout(yaxis={"categoryorder": "total ascending"}, height=380)
    st.plotly_chart(fig_bn, use_container_width=True)

    col_l, col_r = st.columns(2)
    with col_l:
        st.subheader("Directly-Follows Graph (DFG) Transitions")
        dfg_df = pd.DataFrame([e.model_dump() for e in mining.dfg_edges])
        st.dataframe(dfg_df, use_container_width=True, height=300)
    with col_r:
        st.subheader("Top Process Variants")
        var_df = pd.DataFrame([
            {
                "variant": v.variant_id,
                "cases": v.case_count,
                "share_%": v.share_pct,
                "mean_cycle_min": v.mean_cycle_minutes,
                "path": " -> ".join(v.trace),
            }
            for v in mining.top_variants
        ])
        st.dataframe(var_df, use_container_width=True, height=300)

with tabs[1]:
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Conformance Rate", f"{conformance.conformance_rate:.1%}")
    k2.metric("Mean Token Fitness", f"{conformance.mean_fitness:.4f}")
    k3.metric("Conformant Cases", conformance.conformant_cases)
    k4.metric("Non-Conformant Cases", conformance.non_conformant_cases)

    if conformance.deviation_breakdown:
        dev_df = pd.DataFrame(
            [{"deviation": k, "cases": v} for k, v in conformance.deviation_breakdown.items()]
        )
        fig_dev = px.bar(dev_df, x="deviation", y="cases", color="cases", title="Detected Conformance Deviations")
        st.plotly_chart(fig_dev, use_container_width=True)

    if conformance.non_conformant_samples:
        st.subheader("Sample Non-Conformant Cases (Token-Based Replay)")
        st.dataframe(
            pd.DataFrame([
                {
                    "case_id": s.case_id,
                    "fitness": s.trace_fitness,
                    "missing_tokens": s.missing_tokens,
                    "remaining_tokens": s.remaining_tokens,
                    "deviations": ", ".join(s.deviation_codes),
                    "trace": " -> ".join(s.trace),
                }
                for s in conformance.non_conformant_samples
            ]),
            use_container_width=True,
        )

with tabs[2]:
    st.subheader("Discovered Automation Opportunities")
    opp_titles = {o.title: o for o in opportunities}
    chosen_title = st.selectbox("Select Opportunity to Synthesize", list(opp_titles.keys()))
    chosen_opp = opp_titles[chosen_title]
    st.info(f"**Pattern:** `{chosen_opp.pattern_type}` | **Rationale:** {chosen_opp.rationale}")

    col_a, col_b = st.columns(2)
    inc_idemp = col_a.checkbox("Include Idempotency Guard (Postgres + IF)", value=True)
    inc_err = col_b.checkbox("Include ErrorTrigger DLQ Branch", value=True)

    if st.button("Synthesize & Validate n8n Workflow JSON", type="primary"):
        wf = synthesize_n8n_workflow(
            domain=domain,
            opportunity=chosen_opp,
            include_idempotency_guard=inc_idemp,
            include_error_branch=inc_err,
        )
        val = validate_n8n_workflow(wf)
        wf_id = f"wf-{active_id[:8]}-{chosen_opp.pattern_type[:6].lower()}"
        store.save_workflow(wf_id, domain, wf, val)
        store.append_audit("streamlit-ui", "SYNTHESIZE_WORKFLOW", wf_id, "SUCCESS", {"score": val.score})
        st.session_state.active_wf_id = wf_id
        st.session_state.active_wf = wf
        st.session_state.active_val = val

    if "active_wf" in st.session_state:
        wf = st.session_state.active_wf
        val = st.session_state.active_val
        v1, v2, v3 = st.columns(3)
        v1.metric("Schema & DAG Valid", "PASS" if val.is_valid else "FAIL")
        v2.metric("Validation Score", f"{val.score}/100")
        v3.metric("Nodes", len(wf.nodes))

        # Render workflow node DAG visually with Plotly
        xs = [n.position[0] for n in wf.nodes]
        ys = [-n.position[1] for n in wf.nodes]
        fig_dag = go.Figure()
        node_pos = {n.name: (n.position[0], -n.position[1]) for n in wf.nodes}
        for src, pmap in wf.connections.items():
            for branch in pmap.get("main", []):
                for edge in branch:
                    tgt = edge["node"]
                    if src in node_pos and tgt in node_pos:
                        fig_dag.add_trace(
                            go.Scatter(
                                x=[node_pos[src][0], node_pos[tgt][0]],
                                y=[node_pos[src][1], node_pos[tgt][1]],
                                mode="lines",
                                line={"width": 2, "color": "#64748b"},
                                hoverinfo="none",
                                showlegend=False,
                            )
                        )
        fig_dag.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="markers+text",
                text=[n.name for n in wf.nodes],
                textposition="top center",
                marker={"size": 16, "color": "#ff6d5a"},
                hovertext=[f"{n.name} ({n.type})" for n in wf.nodes],
                showlegend=False,
            )
        )
        fig_dag.update_layout(title=f"n8n Workflow DAG: {wf.name}", height=360, xaxis_visible=False, yaxis_visible=False)
        st.plotly_chart(fig_dag, use_container_width=True)

        st.download_button(
            "Download Importable n8n Workflow (.json)",
            data=wf.model_dump_json(indent=2),
            file_name=f"{st.session_state.active_wf_id}.json",
            mime="application/json",
        )
        with st.expander("Inspect Generated n8n Workflow JSON"):
            st.code(wf.model_dump_json(indent=2), language="json")

with tabs[3]:
    st.subheader("Local n8n Execution Simulator (Retries, Idempotency & DLQ)")
    if "active_wf" not in st.session_state:
        wf_default = synthesize_n8n_workflow(domain, opportunities[0])
        st.session_state.active_wf = wf_default
        st.session_state.active_wf_id = "wf-default"
        st.session_state.active_val = validate_n8n_workflow(wf_default)

    sim_wf = st.session_state.active_wf
    sc1, sc2, sc3 = st.columns(3)
    evt_id = sc1.text_input("Event ID (Idempotency Key)", value="evt-demo-1001")
    transient = sc2.slider("Inject Transient HTTP 503 Failures", 0, 3, 1)
    fatal = sc3.checkbox("Inject Fatal Downstream Error (Test DLQ)", value=False)

    if st.button("Execute Simulated n8n Run"):
        res = st.session_state.simulator.execute(
            sim_wf,
            workflow_id=st.session_state.active_wf_id,
            payload={"case_id": "SIM-001", "case_value_usd": 2400, "is_conformant": True},
            event_id=evt_id,
            inject_transient_failures=transient,
            inject_fatal_error=fatal,
        )
        st.success(f"Run `{res.run_id}` finished with status **{res.status}** | Retries: {res.retries_executed} | Deduplicated: {res.deduplicated} | DLQ: {res.dlq_triggered}")
        st.dataframe(pd.DataFrame([t.model_dump() for t in res.traces]), use_container_width=True)

with tabs[4]:
    st.subheader("Tamper-Evident SHA-256 Audit Chain")
    verify_res = store.verify_audit_chain()
    st.write("Audit Integrity Check:", verify_res)
    audits = store.list_audit_events(limit=25)
    if audits:
        st.dataframe(pd.DataFrame([a.model_dump() for a in audits]), use_container_width=True)
