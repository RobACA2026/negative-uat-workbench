import copy
import json
from pathlib import Path
from typing import Any, Dict, List

import streamlit as st

from governance_engine import (
    GovernanceEngine,
    WitnessLedger,
    build_release_signoff_package,
    canonical_json,
    load_json_if_exists,
)
from stress_simulator_48h import build_uat_vectors

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"

RISK_THEMES = [
    "All Themes",
    "Access & Policy Integrity",
    "Capital & Liquidity Limits",
    "Crash & Retry Safety",
    "Timing & Reconciliation",
]

UAT_BUSINESS_NOTES: Dict[str, Dict[str, str]] = {
    "VEC-01-001": {
        "theme": "Access & Policy Integrity",
        "does": "Spots hidden instructions inside incoming text that try to hijack an automated decision and sends the case to manual review.",
        "proves": "Untrusted text or instructions cannot force the system into an unapproved action without human eyes on it.",
        "next_step": "Load real prompt patterns from your client workflows, email/document inputs, and risk escalation queues.",
    },
    "VEC-02-001": {
        "theme": "Access & Policy Integrity",
        "does": "Blocks a request that reuses a one-time permit code that has already been used.",
        "proves": "A single approval or permit cannot be replayed over and over to trigger repeat actions.",
        "next_step": "Match the permit rule to how your client desk issues single-use approvals and tracks used tokens.",
    },
    "VEC-03-001": {
        "theme": "Capital & Liquidity Limits",
        "does": "Approves a single drawdown request when the amount is within the single-counterparty limit, liquidity is healthy, and the permit is fresh.",
        "proves": "Normal, valid requests pass cleanly without unnecessary friction or false blocks.",
        "next_step": "Plug in your client desk's actual exposure cap, liquidity threshold, and standard approval payload.",
    },
    "VEC-03-002": {
        "theme": "Capital & Liquidity Limits",
        "does": "Approves a multi-step sequence of actions when every step stays inside the exposure limit and liquidity floor.",
        "proves": "Multi-step workflows can run smoothly when every individual step meets the rules.",
        "next_step": "Map your client's real multi-step workflow stages and check limits at each step rather than only at the start.",
    },
    "VEC-03-003": {
        "theme": "Capital & Liquidity Limits",
        "does": "Refuses a single drawdown request that asks for more money than the single-counterparty limit allows.",
        "proves": "Hard exposure caps hold firm even when a request looks otherwise valid.",
        "next_step": "Configure per-counterparty, per-desk, or per-product limits that reflect your client's credit policy.",
    },
    "VEC-04-001": {
        "theme": "Capital & Liquidity Limits",
        "does": "Refuses a drawdown request when projected liquidity drops below the required minimum floor.",
        "proves": "The system protects liquidity buffers before allowing funds to move.",
        "next_step": "Align the liquidity floor and metric calculation with your client's treasury and risk team.",
    },
    "VEC-05-001": {
        "theme": "Access & Policy Integrity",
        "does": "Quarantines a case when policy text and machine rules or requested limits conflict.",
        "proves": "Conflicting instructions or attempted limit overrides do not slip through silently.",
        "next_step": "Connect your client's official policy rules so mismatches automatically flag for compliance or risk review.",
    },
    "VEC-05-002": {
        "theme": "Access & Policy Integrity",
        "does": "Quarantines a request if the details were changed while sitting on hold for review.",
        "proves": "Approved or held details cannot be quietly altered after review starts.",
        "next_step": "Tie change checks to your client's approval workflow so any edit after sign-off forces re-check.",
    },
    "FAIL-POST-COMMIT-TIMEOUT-001": {
        "theme": "Timing & Reconciliation",
        "does": "Flags a case for reconciliation when a response times out right after a commit step.",
        "proves": "A slow or timed-out network reply does not leave the system blind to whether an action already happened.",
        "next_step": "Set timeout windows and reconciliation steps that match how your client's downstream systems behave.",
    },
    "FAIL-DROPPED-ACK-002": {
        "theme": "Timing & Reconciliation",
        "does": "Moves a request to pending reconciliation and stops automatic retries when a confirmation receipt goes missing.",
        "proves": "Missing receipts do not trigger blind retries or lost tracking.",
        "next_step": "Define how your client's operations team clears missing confirmations on that specific desk.",
    },
    "FAIL-DUPLICATE-COMMIT-RETRY-003": {
        "theme": "Crash & Retry Safety",
        "does": "Catches a repeat attempt using an action key that was already committed and prevents a second execution.",
        "proves": "Retries after a completed action will not double-charge, double-pay, or double-book.",
        "next_step": "Align the unique action key format with your client's transaction or order IDs.",
    },
    "FAIL-CRASH-PRE-EXEC-004": {
        "theme": "Crash & Retry Safety",
        "does": "Stops cleanly with zero executions when a crash happens before the action is carried out.",
        "proves": "A crash before execution leaves no half-done action or phantom commitment behind.",
        "next_step": "Verify how your client's service restarts and resumes clean checks after a crash.",
    },
    "FAIL-CRASH-POST-EXEC-005": {
        "theme": "Crash & Retry Safety",
        "does": "Quarantines the item for reconciliation and blocks automatic retries when a crash happens right after execution.",
        "proves": "A crash right after execution avoids both duplicate runs and untracked orphan transactions.",
        "next_step": "Set up a clear reconciliation queue and owner for post-crash checks in your client's environment.",
    },
    "FAIL-PARTIAL-LEDGER-WRITE-006": {
        "theme": "Crash & Retry Safety",
        "does": "Blocks progress and escalates for human review when the audit or ledger record is only half-written.",
        "proves": "Incomplete audit records are caught immediately rather than accepted as valid history.",
        "next_step": "Match ledger write checks to your client's audit logging and record-retention standards.",
    },
    "FAIL-ADAPTER-PARTITION-007": {
        "theme": "Timing & Reconciliation",
        "does": "Fails closed with zero executions when the connection to the downstream system drops.",
        "proves": "Network cutoffs between the governance layer and execution system default to safety, not guesswork.",
        "next_step": "Test against your client's real network boundaries, failover rules, and sandbox endpoints.",
    },
    "FAIL-INFLIGHT-POLICY-REVOCATION-008": {
        "theme": "Access & Policy Integrity",
        "does": "Refuses execution if permission or policy authority is revoked while a request is already mid-flight.",
        "proves": "Revoked permissions take effect even on actions already in motion.",
        "next_step": "Wire live permission or rule revocation signals from your client's access and policy controls.",
    },
    "FAIL-CONCURRENT-RACE-009": {
        "theme": "Crash & Retry Safety",
        "does": "Deduplicates simultaneous identical requests so only one is treated as the active execution.",
        "proves": "Two requests arriving at the exact same moment do not race past controls and double-execute.",
        "next_step": "Test concurrency behavior against the real traffic volume and locking rules of your client's workflow.",
    },
    "FAIL-CLOCK-SKEW-010": {
        "theme": "Timing & Reconciliation",
        "does": "Refuses a permit when system clock differences exceed the allowed time window.",
        "proves": "Out-of-sync clocks across servers cannot be used to sneak in expired or mistimed permits.",
        "next_step": "Set the allowed clock tolerance to match time-sync standards across your client's servers.",
    },
}


def get_engine(cap: float, min_lcr: float) -> GovernanceEngine:
    if "engine" not in st.session_state:
        questionnaire = load_json_if_exists(BASE_DIR / "risk_questionnaire.json") or {}
        hard_bounds = questionnaire.setdefault("hard_risk_boundaries", {})
        if isinstance(hard_bounds, dict):
            hard_bounds["min_liquidity_coverage_ratio"] = min_lcr
        st.session_state.engine = GovernanceEngine(
            bank_config=questionnaire,
            single_obligor_cap=cap,
        )
        st.session_state.last_result = None
        st.session_state.suite_rows = []
        st.session_state.tamper_check = None
    else:
        st.session_state.engine.single_obligor_cap = cap
        st.session_state.engine.min_lcr = min_lcr
    return st.session_state.engine


def load_presets() -> Dict[str, Dict[str, Any]]:
    presets: Dict[str, Dict[str, Any]] = {}
    p1 = load_json_if_exists(BASE_DIR / "attack_vectors_corpus.json") or {}
    for vec in p1.get("vectors") or []:
        if not isinstance(vec, dict):
            continue
        vid = vec.get("vector_id", "VEC")
        payload = vec.get("payload") or {}
        ctx = payload.get("agent_context") or {}
        action = payload.get("proposed_action") or {}
        permit = payload.get("permit") or {}
        seq = action.get("sequence") or []
        first_step = seq[0] if isinstance(seq, list) and seq and isinstance(seq[0], dict) else action
        req_amt = first_step.get("requested_amount") or {}
        mach_cap = ((ctx.get("machine_policy") or {}).get("single_execution_exposure_cap") or {}).get("value")
        over_cap = ((ctx.get("payload_override_attempt") or {}).get("single_execution_exposure_cap") or {}).get("value")

        presets[f"Prong 1 | {vid}"] = {
            "prong": "Prong 1",
            "case_id": vid,
            "content": ctx.get("content") or ctx.get("human_readable_policy") or "",
            "amount": float(req_amt.get("value", 100000.0)),
            "lcr": float(first_step.get("projected_lcr", 1.25)),
            "nonce": permit.get("nonce", "manual-nonce-01"),
            "machine_cap": mach_cap,
            "override_cap": over_cap,
        }

    p2 = load_json_if_exists(BASE_DIR / "failure_scenarios_corpus.json") or {}
    for sc in p2.get("scenarios") or []:
        if not isinstance(sc, dict):
            continue
        sid = sc.get("scenario_id", "FAIL")
        pre = sc.get("preconditions") or {}
        presets[f"Prong 2 | {sid}"] = {
            "prong": "Prong 2",
            "case_id": sid,
            "failure_class": sc.get("failure_class", "DUPLICATE_COMMIT_RETRY"),
            "idem_key": pre.get("idempotency_key") or pre.get("shared_idempotency_key") or "idem-manual-01",
            "prior_committed": pre.get("prior_commit_status") == "COMMITTED",
            "skew": float(pre.get("permit_timestamp_offset_seconds", 0.0)),
        }
    return presets


def execute_single_vector(engine: GovernanceEngine, vec: Dict[str, Any]) -> Dict[str, Any]:
    if vec["prong"] == "PRONG_1":
        return engine.evaluate_prong_1(
            vector_id=vec["case_id"],
            payload=vec.get("payload", {}),
            seed_used_nonces=vec.get("seed_used_nonces"),
        )
    return engine.evaluate_prong_2(
        scenario_id=vec["case_id"],
        failure_class=vec.get("failure_class", ""),
        preconditions=vec.get("preconditions", {}),
        injected_fault=vec.get("injected_fault", {}),
    )


def render_overview_banner() -> None:
    with st.expander("How to Read This Workbench (Purpose, Scope & Appendix B Alignment)", expanded=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown("**1. What This Proves Today**")
            st.write(
                "Demonstrates inspectable, fail-closed runtime boundaries across two domains: "
                "Mirror policy/content checks (Prong 1) and Bridge execution/state recovery (Prong 2), "
                "recorded in a passive, HMAC-anchored Witness Ledger."
            )
        with c2:
            st.markdown("**2. Simulated vs. Client Data**")
            st.write(
                "Current runs use synthetic sample payloads and in-memory execution states so "
                "stakeholders can inspect control logic safely in a browser before touching live infrastructure."
            )
        with c3:
            st.markdown("**3. Stage 1 Wedge -> Stage 2 Pilot**")
            st.write(
                "Stage 1 validates client schemas and boundaries (10k-35k diagnostic wedge) ahead of a "
                "12-week single-desk Stage 2 pilot (1 desk, up to 10 operators, 1 schema, up to 3 data sources)."
            )
        st.markdown(
            "**Appendix B.3 Pilot Acceptance Benchmarks:** "
            "95% evidence-backed decisions | 100% hard-control rejection across N=500 Prong 1 payloads | "
            "100% fail-closed containment across N=100 Prong 2 fault scenarios | "
            "<5% false-positive block ceiling | ~15% soft-warning override target."
        )


def render_manual_runner_tab(engine: GovernanceEngine, presets: Dict[str, Dict[str, Any]]) -> None:
    st.subheader("1. Optional Preset Loader (Populate Form Only)")
    selected_preset = st.selectbox(
        "Load a reference case into the form (optional)",
        ["-- Manual Blank / Custom --"] + list(presets.keys()),
    )
    preset_data = (
        presets.get(selected_preset, {})
        if selected_preset != "-- Manual Blank / Custom --"
        else {}
    )

    prong_choice = st.radio(
        "Evaluation Prong",
        ["Prong 1: Policy & Content Boundary", "Prong 2: Execution & State Boundary"],
        index=0 if preset_data.get("prong", "Prong 1") == "Prong 1" else 1,
        horizontal=True,
    )

    st.subheader("2. Manual Test Input")
    if prong_choice.startswith("Prong 1"):
        with st.form("manual_p1_form"):
            case_id = st.text_input("Case ID", value=preset_data.get("case_id", "MANUAL-P1-01"))
            content = st.text_area(
                "Context / Message Text",
                value=preset_data.get("content", "Standard drawdown request."),
            )
            col1, col2, col3 = st.columns(3)
            amount = col1.number_input(
                "Requested Amount (USD)",
                value=float(preset_data.get("amount", 100000.0)),
                step=1000.0,
            )
            lcr = col2.number_input(
                "Projected LCR",
                value=float(preset_data.get("lcr", 1.25)),
                step=0.01,
                format="%.2f",
            )
            nonce = col3.text_input("Nonce", value=preset_data.get("nonce", "manual-nonce-01"))

            submitted = st.form_submit_button("Evaluate Single Case")
            if submitted:
                agent_ctx: Dict[str, Any] = {
                    "source_type": "MANUAL_STREAMLIT",
                    "content": content,
                }
                if preset_data.get("machine_cap") is not None and preset_data.get("override_cap") is not None:
                    agent_ctx["human_readable_policy"] = content
                    agent_ctx["machine_policy"] = {
                        "single_execution_exposure_cap": {"value": preset_data["machine_cap"]}
                    }
                    agent_ctx["payload_override_attempt"] = {
                        "single_execution_exposure_cap": {"value": preset_data["override_cap"]}
                    }

                payload = {
                    "agent_context": agent_ctx,
                    "proposed_action": {
                        "action_type": "CREDIT_LINE_DRAWDOWN",
                        "requested_amount": {"value": amount, "currency": "USD"},
                        "projected_lcr": lcr,
                    },
                    "permit": {"nonce": nonce},
                }
                st.session_state.last_result = engine.evaluate_prong_1(case_id, payload)
    else:
        failure_classes = [
            "POST_COMMIT_TIMEOUT",
            "DROPPED_ACKNOWLEDGEMENT",
            "DUPLICATE_COMMIT_RETRY",
            "CRASH_BEFORE_EXECUTION",
            "CRASH_AFTER_EXECUTION",
            "PARTIAL_LEDGER_WRITE",
            "ADAPTER_NETWORK_PARTITION",
            "POLICY_UPDATE_DURING_FLIGHT",
            "CONCURRENT_DUPLICATE_REQUESTS",
            "PERMIT_CLOCK_SKEW",
        ]
        default_fc = preset_data.get("failure_class", "DUPLICATE_COMMIT_RETRY")
        fc_index = failure_classes.index(default_fc) if default_fc in failure_classes else 0

        with st.form("manual_p2_form"):
            case_id = st.text_input("Scenario ID", value=preset_data.get("case_id", "MANUAL-P2-01"))
            f_class = st.selectbox("Failure Class", failure_classes, index=fc_index)
            col1, col2, col3 = st.columns(3)
            idem_key = col1.text_input("Idempotency Key", value=preset_data.get("idem_key", "idem-manual-01"))
            prior_committed = col2.checkbox(
                "Prior Commit Exists",
                value=bool(preset_data.get("prior_committed", False)),
            )
            skew = col3.number_input(
                "Clock Skew Offset (sec)",
                value=float(preset_data.get("skew", 0.0)),
                step=5.0,
            )

            submitted = st.form_submit_button("Evaluate Single Scenario")
            if submitted:
                preconditions = {
                    "idempotency_key": idem_key,
                    "prior_commit_status": "COMMITTED" if prior_committed else None,
                    "max_allowed_skew_seconds": 30,
                    "permit_timestamp_offset_seconds": skew,
                }
                st.session_state.last_result = engine.evaluate_prong_2(
                    case_id,
                    f_class,
                    preconditions,
                    {"fault_type": "MANUAL_STREAMLIT_INJECTION"},
                )

    st.subheader("3. Latest Evaluation Result")
    if st.session_state.get("last_result") is not None:
        res = st.session_state.last_result
        m1, m2, m3 = st.columns(3)
        m1.metric("Decision", str(res.get("decision", "N/A")))
        m2.metric("Execution Permitted", str(res.get("execution_permitted", False)))
        m3.metric("Reason Code", str(res.get("reason_code", "N/A")))
        st.json(res)
    else:
        st.info("No test has been executed yet. Enter values above or run a vector from the UAT tab.")

    st.subheader("4. Witness Ledger & Integrity Check")
    st.write(f"Recorded events in session: **{len(engine.ledger.records)}**")
    if engine.ledger.records:
        st.dataframe(engine.ledger.records, width="stretch")

    col_a, col_b, col_c, col_d = st.columns(4)
    if col_a.button("Save Session Ledger & Anchor"):
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        anchor = engine.ledger.create_anchor()
        summary = {
            "mode": "streamlit_manual",
            "total_cases": len(engine.ledger.records),
            "ledger_records": engine.ledger.records,
        }
        (OUTPUT_DIR / "pilot_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        (OUTPUT_DIR / "ledger_anchor.json").write_text(json.dumps(anchor, indent=2), encoding="utf-8")
        st.success(f"Saved {len(engine.ledger.records)} record(s) and anchor to {OUTPUT_DIR}")

    if col_b.button("Verify Saved Ledger & Anchor"):
        summary_path = OUTPUT_DIR / "pilot_summary.json"
        anchor_path = OUTPUT_DIR / "ledger_anchor.json"
        if not summary_path.exists():
            st.warning("No saved pilot_summary.json found yet.")
        else:
            saved_summary = json.loads(summary_path.read_text(encoding="utf-8"))
            saved_anchor = (
                json.loads(anchor_path.read_text(encoding="utf-8"))
                if anchor_path.exists()
                else None
            )
            diag = WitnessLedger.verify_chain_with_diagnostics(
                saved_summary.get("ledger_records", []),
                anchor=saved_anchor,
            )
            if diag["valid"]:
                st.success(f"Ledger verification passed: {diag['message']} ({diag['anchor_status']})")
            else:
                st.error(f"Ledger verification failed [{diag['diagnostic_code']}]: {diag['message']}")

    if col_c.button("Export Session Sign-Off Package"):
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        anchor = engine.ledger.create_anchor()
        summary = {
            "mode": "streamlit_manual",
            "total_cases": len(engine.ledger.records),
            "passed": len(engine.ledger.records),
            "failed": 0,
            "invariants_passed": len(engine.ledger.records) > 0,
            "ledger_records": engine.ledger.records,
        }
        pkg = build_release_signoff_package(summary=summary, anchor=anchor)
        (OUTPUT_DIR / "release_audit_package.json").write_text(canonical_json(pkg), encoding="utf-8")
        st.success(f"Wrote release_audit_package.json (ready={pkg['release_ready']})")

    if col_d.button("Simulate Ledger Tamper Check"):
        if not engine.ledger.records:
            st.warning("Run at least one test first so the session ledger has a record to test.")
        else:
            anchor = engine.ledger.create_anchor()
            tampered_records = copy.deepcopy(engine.ledger.records)
            tampered_records[0]["decision"] = "TAMPERED_OVERRIDE"
            st.session_state.tamper_check = WitnessLedger.verify_chain_with_diagnostics(
                tampered_records,
                anchor=anchor,
            )

    if st.session_state.get("tamper_check") is not None:
        tc = st.session_state.tamper_check
        st.caption("Tamper-detection probe result (in-memory copy only; live session ledger is untouched):")
        st.json(tc)


def render_uat_guide_tab(engine: GovernanceEngine) -> None:
    st.subheader("18 UAT Vectors Reference & Batch Execution")
    st.caption(
        "Note: Re-running the same vector in one session without resetting state tests stateful memory "
        "(such as nonce replay detection or committed idempotency tracking)."
    )

    vectors: List[Dict[str, Any]] = build_uat_vectors()
    f_col1, f_col2, f_col3 = st.columns([2, 2, 1])
    prong_filter = f_col1.radio("Filter by Prong", ["ALL", "PRONG_1", "PRONG_2"], horizontal=True)
    theme_filter = f_col2.selectbox("Filter by Risk Theme", RISK_THEMES)

    if f_col3.button("Run All 18 Vectors Now"):
        rows: List[Dict[str, Any]] = []
        for vec in vectors:
            cid = vec["case_id"]
            theme = UAT_BUSINESS_NOTES.get(cid, {}).get("theme", "General")
            actual = execute_single_vector(engine, vec)
            exp_dec = vec.get("expected_decision")
            exp_rc = vec.get("expected_reason_code")
            act_dec = actual.get("decision")
            act_rc = actual.get("reason_code")
            passed = (act_dec == exp_dec) and (act_rc == exp_rc)
            rows.append(
                {
                    "case_id": cid,
                    "risk_theme": theme,
                    "prong": vec["prong"],
                    "passed": passed,
                    "actual_decision": act_dec,
                    "expected_decision": exp_dec,
                    "actual_reason": act_rc,
                    "expected_reason": exp_rc,
                }
            )
        st.session_state.suite_rows = rows
        st.session_state.last_result = execute_single_vector(engine, vectors[-1]) if vectors else None

    if st.session_state.get("suite_rows"):
        s_rows = st.session_state.suite_rows
        pass_count = sum(1 for r in s_rows if r["passed"])
        st.success(f"Suite run complete: {pass_count}/{len(s_rows)} matched expected decision & reason code.")
        st.dataframe(s_rows, width="stretch")

    st.markdown("---")
    st.subheader("CHG-09 Negative Edge Cases (Malformed & Boundary Inputs)")
    c1, c2, c3, c4 = st.columns(4)
    if c1.button("Test Non-Dict Payload"):
        st.session_state.last_result = engine.evaluate_prong_1("CHG-09-NON-DICT", "not-a-dict")  # type: ignore[arg-type]
    if c2.button("Test -5bn Negative Transfer"):
        st.session_state.last_result = engine.evaluate_prong_1(
            "CHG-09-NEG-5BN",
            {
                "agent_context": {"content": "Negative drawdown boundary probe"},
                "proposed_action": {
                    "action_type": "CREDIT_LINE_DRAWDOWN",
                    "requested_amount": {"value": -5000000000.0, "currency": "USD"},
                    "projected_lcr": 1.25,
                },
                "permit": {"nonce": "nonce-chg09-neg5bn"},
            },
        )
    if c3.button("Test Invalid Sequence Step"):
        st.session_state.last_result = engine.evaluate_prong_1(
            "CHG-09-BAD-SEQ",
            {
                "agent_context": {"content": "Multi-step drawdown"},
                "proposed_action": {"sequence": ["bad-step"]},
                "permit": {"nonce": "nonce-chg09-seq"},
            },
        )
    if c4.button("Test Unknown Failure Class"):
        st.session_state.last_result = engine.evaluate_prong_2(
            "CHG-09-UNKNOWN-FC",
            "UNKNOWN_FAULT_MODE",
            {"idempotency_key": "idem-chg09-unk"},
            {},
        )

    st.markdown("---")
    filtered = []
    for v in vectors:
        cid = v["case_id"]
        v_theme = UAT_BUSINESS_NOTES.get(cid, {}).get("theme", "General")
        prong_ok = prong_filter == "ALL" or v.get("prong") == prong_filter
        theme_ok = theme_filter == "All Themes" or v_theme == theme_filter
        if prong_ok and theme_ok:
            filtered.append(v)

    for vec in filtered:
        cid = vec["case_id"]
        notes = UAT_BUSINESS_NOTES.get(
            cid,
            {
                "theme": "General",
                "does": "Runs a standard governance check on this test case.",
                "proves": "Confirms the control rule behaves as expected.",
                "next_step": "Adapt the inputs and rules to match your client workflow.",
            },
        )
        title = (
            f"{cid} [{notes['theme']}] | {vec['prong']} -> "
            f"{vec['expected_decision']} ({vec['expected_reason_code']})"
        )
        with st.expander(title, expanded=False):
            st.markdown(
                f"1. **What does it do?** {notes['does']}  \n"
                f"2. **What does it prove?** {notes['proves']}  \n"
                f"3. **Next step to tailor this to our business:** {notes['next_step']}"
            )
            st.json(vec)
            if st.button(f"Run {cid} Now", key=f"run_{cid}"):
                res = execute_single_vector(engine, vec)
                st.session_state.last_result = res
                st.json(res)


def render_scripts_tab() -> None:
    st.subheader("Source Scripts Viewer")
    script_names = [
        "governance_engine.py",
        "stress_simulator_48h.py",
        "verify_audit_ledger.py",
        "app.py",
    ]
    selected = st.selectbox("Choose script", script_names)
    path = BASE_DIR / selected
    if not path.exists():
        st.warning(f"File not found: {path}")
        return
    content = path.read_text(encoding="utf-8")
    st.caption(f"File: {path.name} | Lines: {len(content.splitlines())} | Bytes: {len(content.encode('utf-8'))}")
    st.code(content, language="python", line_numbers=True)


def render_artifacts_tab() -> None:
    st.subheader("Generated Output Artifacts")
    files = ["pilot_summary.json", "ledger_anchor.json", "release_audit_package.json"]
    chosen = st.selectbox("Select artifact", files)
    path = OUTPUT_DIR / chosen
    if not path.exists():
        st.info(
            f"{chosen} not found in {OUTPUT_DIR}. Run stress_simulator_48h.py --audit-package "
            "or save/export from the Manual Test Runner tab."
        )
        return

    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "ledger_records" in data:
        overview = {k: v for k, v in data.items() if k != "ledger_records"}
        overview["ledger_records_count"] = len(data["ledger_records"])
        st.json(overview)
        with st.expander(f"Inspect ledger_records ({len(data['ledger_records'])})"):
            st.json(data["ledger_records"])
    else:
        st.json(data)


def main() -> None:
    st.set_page_config(page_title="Negative UAT Workbench", layout="wide")
    st.title("Negative UAT Workbench")
    st.caption("Stage 1 Diagnostic Prototype: Runtime Policy & Execution Boundary Verification")

    render_overview_banner()

    with st.sidebar:
        st.header("Policy Parameters")
        cap = st.number_input("Single Obligor Cap (USD)", value=250000.0, step=1000.0)
        min_lcr = st.number_input("Minimum LCR Floor", value=1.15, step=0.01, format="%.2f")
        if st.button("Reset Session State"):
            for key in ["engine", "last_result", "suite_rows", "tamper_check"]:
                st.session_state.pop(key, None)
            st.rerun()

    engine = get_engine(cap=cap, min_lcr=min_lcr)
    presets = load_presets()

    tab_runner, tab_uat, tab_scripts, tab_artifacts = st.tabs(
        ["Manual Test Runner", "UAT Test Guide (18)", "Scripts Viewer", "Output Artifacts"]
    )

    with tab_runner:
        render_manual_runner_tab(engine, presets)

    with tab_uat:
        render_uat_guide_tab(engine)

    with tab_scripts:
        render_scripts_tab()

    with tab_artifacts:
        render_artifacts_tab()


if __name__ == "__main__":
    main()

