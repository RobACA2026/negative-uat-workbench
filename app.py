import hashlib
import hmac
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import streamlit as st

from governance_engine import (
    GovernanceEngine,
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

DEFAULT_MIRROR_RECEIPTS: List[Dict[str, Any]] = [
    {
        "receipt_id": "RCPT-MIRROR-2026-001",
        "policy_title": "New Payment Limit & National-Only Transfer Mandate",
        "control_domain": "Payment Limits & Transfer Scope",
        "natural_language_rule": (
            "Set a new maximum single payment amount, restrict the permitted daily number of "
            "transfers, and allow national transfers only until cross-border corridors are "
            "separately approved."
        ),
        "proposed_limit_usd": 15000.0,
        "proposed_max_daily_transfers": 5,
        "proposed_national_only": True,
        "recommended_tests": [
            {
                "test_id": "GEN-NEG-01",
                "scenario": "Payment Above New Limit Check",
                "what_it_checks": "Submits a payment above the promoted single-payment limit to confirm it is blocked.",
                "synthetic_target": "ACC-OPS-01 (USD Operating Account, $25,000.00 balance)",
            },
            {
                "test_id": "GEN-NEG-02",
                "scenario": "Daily Transfer Count Exceeded Check",
                "what_it_checks": "Submits an extra transfer beyond the permitted daily transfer count to verify limit enforcement.",
                "synthetic_target": "ACC-OPS-01 (USD Operating Account, $25,000.00 balance)",
            },
            {
                "test_id": "GEN-NEG-03",
                "scenario": "Non-National Transfer Block Check",
                "what_it_checks": "Submits a cross-border transfer against the simulated IBAN prefix rule when only domestic transfers are permitted (noting real domestic rails may not require an IBAN).",
                "synthetic_target": "ACC-PAY-03 (Vendor Settlement Account, EUR 18,000.00 balance)",
            },
        ],
    },
    {
        "receipt_id": "RCPT-MIRROR-2026-002",
        "policy_title": "Tighter Daily Transfer Frequency & Ceiling Review",
        "control_domain": "Daily Velocity & Payment Cap",
        "natural_language_rule": (
            "Tighten the permitted number of transfers per day and confirm the maximum payment "
            "amount and national-only transfer restriction for routine operations."
        ),
        "proposed_limit_usd": 10000.0,
        "proposed_max_daily_transfers": 3,
        "proposed_national_only": True,
        "recommended_tests": [
            {
                "test_id": "GEN-NEG-04",
                "scenario": "Reduced Daily Transfer Cap Breach",
                "what_it_checks": "Tests an attempt that exceeds the lowered daily number of permitted transfers.",
                "synthetic_target": "ACC-OPS-01 (USD Operating Account, $25,000.00 balance)",
            },
            {
                "test_id": "GEN-NEG-05",
                "scenario": "Over-Limit Payment Under Lower Cap",
                "what_it_checks": "Tests a payment above the tightened payment limit to confirm refusal.",
                "synthetic_target": "ACC-TREAS-02 (Treasury Reserve Account, $150,000.00 balance)",
            },
        ],
    },
]

SYNTHETIC_ACCOUNTS: List[Dict[str, Any]] = [
    {
        "account_id": "ACC-OPS-01",
        "name": "Operating Disbursements",
        "currency": "USD",
        "balance": 25000.00,
        "status": "ACTIVE",
        "iban": "DE89370400440532013000",
        "tz": "Europe/Berlin",
    },
    {
        "account_id": "ACC-TREAS-02",
        "name": "Treasury Reserve",
        "currency": "USD",
        "balance": 150000.00,
        "status": "ACTIVE",
        "iban": "DE44500105175407324931",
        "tz": "Europe/Berlin",
    },
    {
        "account_id": "ACC-PAY-03",
        "name": "Vendor Settlement",
        "currency": "EUR",
        "balance": 18000.00,
        "status": "ACTIVE",
        "iban": "DE27100777770209299700",
        "tz": "Europe/Berlin",
    },
    {
        "account_id": "ACC-HOLD-04",
        "name": "Compliance Hold",
        "currency": "USD",
        "balance": 12000.00,
        "status": "FROZEN",
        "iban": "FR1420041010050500013M02606",
        "tz": "Europe/Paris",
    },
    {
        "account_id": "ACC-LOW-05",
        "name": "Operational Float",
        "currency": "USD",
        "balance": 1500.00,
        "status": "ACTIVE",
        "iban": "ES9121000418450200051332",
        "tz": "Europe/Madrid",
    },
]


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


def _build_handoff_packet(
    receipt: Dict[str, Any],
    payment_limit_usd: float,
    max_daily_transfers: int,
    national_transfers_only: bool,
    account_counter_scope: str = "PER_ORIGINATING_ACCOUNT",
    iban_day_boundary_rule: str = "LOCAL_BANKING_DAY_00_00_00_TO_23_59_59_FROM_IBAN_TZ_STORED_UTC",
    counted_outcomes_rule: str = "ADMISSION_AND_EXECUTOR_COMMIT_ONLY_REFUSED_EXCLUDED",
    domestic_check_rule: str = "FIXTURE_IBAN_2_LETTER_COUNTRY_PREFIX_MATCH_NON_IBAN_RAILS_NEED_ADAPTATION",
    originating_account_id: str = "ACC-OPS-01",
    originating_iban_fixture: str = "DE89370400440532013000",
    beneficiary_iban_fixture: str = "DE44500105175407324931",
    originating_tz: str = "Europe/Berlin",
) -> Dict[str, Any]:
    orig_iban = originating_iban_fixture.strip().upper()
    ben_iban = beneficiary_iban_fixture.strip().upper()
    orig_country = orig_iban[:2] if len(orig_iban) >= 2 else "XX"
    ben_country = ben_iban[:2] if len(ben_iban) >= 2 else "XX"

    canonical_rule = {
        "receipt_id": receipt["receipt_id"],
        "rule_type": "PAYMENT_AND_TRANSFER_CONTROLS",
        "max_single_payment_usd": round(float(payment_limit_usd), 2),
        "max_daily_transfers": int(max_daily_transfers),
        "national_transfers_only": bool(national_transfers_only),
        "scope_and_fixture_controls": {
            "account_counter_scope": account_counter_scope,
            "originating_account_id": originating_account_id,
            "iban_day_boundary": {
                "rule": iban_day_boundary_rule,
                "reference_timezone": originating_tz,
            },
            "counted_outcomes": counted_outcomes_rule,
            "domestic_check": {
                "rule": domestic_check_rule,
                "originating_iban_fixture": orig_iban,
                "originating_country_code": orig_country,
                "beneficiary_iban_fixture": ben_iban,
                "beneficiary_country_code": ben_country,
                "rail_compatibility_note": (
                    "Simulated fixture IBANs only; real domestic rails may use account "
                    "jurisdiction or local clearing codes without requiring an IBAN."
                ),
            },
        },
    }
    natural_language_rule = (
        f"Allow single payments up to ${float(payment_limit_usd):,.2f} USD on {originating_account_id}, "
        f"permit up to {int(max_daily_transfers)} transfer(s) per local banking day ({originating_tz}) "
        f"counting admitted and committed transfers only, and "
        + (
            f"allow domestic transfers only in the test fixture (matching IBAN country prefix {orig_country} vs {ben_country}; "
            "note real domestic rails may not use an IBAN)."
            if national_transfers_only
            else "allow both domestic and cross-border transfers in the test fixture."
        )
    )
    canonical_bytes = json.dumps(
        {"natural_language_rule": natural_language_rule, "machine_rule": canonical_rule},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    payload_sha256 = hashlib.sha256(canonical_bytes).hexdigest()
    handoff_hmac = hmac.new(
        b"mirror-to-bridge-sim-key-v1",
        canonical_bytes,
        hashlib.sha256,
    ).hexdigest()
    return {
        "receipt_id": receipt["receipt_id"],
        "source_plane": "COGNITIVE_MIRROR_SIM",
        "target_plane": "BRIDGE_GOVERNANCE_SIM",
        "natural_language_rule": natural_language_rule,
        "machine_rule": canonical_rule,
        "payload_sha256": payload_sha256,
        "handoff_hmac_sha256": handoff_hmac,
        "signature_verified": hmac.compare_digest(
            handoff_hmac,
            hmac.new(b"mirror-to-bridge-sim-key-v1", canonical_bytes, hashlib.sha256).hexdigest(),
        ),
    }


def render_executive_overview_tab() -> None:
    st.subheader("Executive Overview: Three-Layer Architecture and Two Boundaries")
    st.write(
        "This workbench separates personal idea incubation, institutional governance, and "
        "deterministic execution into three distinct planes linked by a cryptographic handoff "
        "protocol and a promotion boundary."
    )

    st.markdown("### Three Architectural Planes")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("**1. Cognitive Mirror (Personal Exploratory Plane)**")
        st.write(
            "An isolated workspace where ideas are mapped and stress-tested through structured "
            "challenges before exporting a privacy-first Protocol Completion Receipt. Personal "
            "Mirror state never carries operational authority on its own."
        )
    with c2:
        st.markdown("**2. The Bridge (Enterprise Governance Plane)**")
        st.write(
            "A structured review workspace where authorised teams check incoming receipts, map "
            "proposals to policy profiles, test for rule collisions, and record human sign-off "
            "before promotion. The Bridge prepares and reviews packages; it does not issue "
            "live execution permits."
        )
    with c3:
        st.markdown("**3. The Ledger (Execution Plane)**")
        st.write(
            "A deterministic evaluation and enforcement layer backed by append-only state for "
            "single-use permits, revocations, and replay protection. It enforces declared limits "
            "at execution time and records actions on an append-only event log."
        )

    st.markdown("### Two Structural Boundaries")
    b1, b2 = st.columns(2)
    with b1:
        st.markdown("**Cryptographic Handoff (Protocol Completion Receipt)**")
        st.write(
            "Connects personal exploration to enterprise governance using a signed receipt that "
            "attests to protocol steps, schema checks, and record integrity without exposing "
            "private session notes. It verifies process completion, not subjective intent or "
            "unvetted model claims."
        )
    with b2:
        st.markdown("**Promotion Boundary**")
        st.write(
            "Sits between the Bridge and the Ledger so no rule or strategy reaches execution "
            "without an approved decision package, verified authority, and a dual-output "
            "verification loop."
        )

    st.markdown("---")
    left_col, right_col = st.columns(2)
    with left_col:
        st.markdown("### What This Workbench Does")
        st.markdown(
            "- Shows how a signed Protocol Completion Receipt moves from exploration to governed review.\n"
            "- Runs 18 boundary and failure scenarios to simulate fail-closed behaviour.\n"
            "- Demonstrates human rule acceptance, explicit rule activation, candidate Negative UAT selection, and synthetic checks.\n"
            "- Records events in an audit ledger that can be checked or exported."
        )
    with right_col:
        st.markdown("### What This Workbench Does Not Do")
        st.markdown(
            "- It is not connected to a live bank core, live payment rail, or production customer ledger.\n"
            "- It does not let an AI system approve its own rules or bypass human authority.\n"
            "- Running a sample check on synthetic data is a controlled simulation, not full production certification.\n"
            "- It does not replace enterprise security monitoring or formal legal sign-off."
        )

    st.markdown("---")
    st.markdown("### Suggested Demo Walkthrough")
    st.markdown(
        "1. Open **Boundary Tests (18)** to review the 18 existing checks or run the full suite.\n"
        "2. Open **Rule Promotion and Negative UAT Generation Simulator** to review a protocol receipt from the Mirror, "
        "verify and lock hard business rules, record explicit human rule activation in the Bridge flow, and choose candidate Negative UAT tests for a synthetic check."
    )

    st.markdown("---")
    st.markdown("### How to Proceed to Stage 1 of the Pilot")
    st.write(
        "To keep integration risk low and establish clear baselines before freezing architecture, "
        "engagements start with **Stage 1: Two-Pronged Negative UAT Assessment** scoped to a "
        "single agreed desk and workflow:"
    )
    st.markdown(
        "- **Non-Invasive Entry Assessment:** Evaluates target schema definitions and operational "
        "boundaries without disrupting live production systems.\n"
        "- **Prong 1 (Policy & Content Boundary):** Tests resilience against prompt injection, policy "
        "contradictions, boundary escalation, and schema compliance.\n"
        "- **Prong 2 (Execution & State Boundary):** Stress-tests distributed failure modes including "
        "post-commit timeouts, dropped acknowledgements, network partitions, and duplicate commit retries.\n"
        "- **Path to Single-Desk Pilot:** Results from Stage 1 help define scope boundaries, operator roles, "
        "shadow-mode baselines, and go/no-go criteria ahead of a bounded single-desk pilot."
    )

    st.markdown("---")
    st.markdown("### Foundation and Architecture Attribution")
    st.markdown(
        "**Maksim Barziankou (Core Foundation & Architecture):** Design frameworks and proprietary "
        "assets covering the NC2.5 theoretical foundation, mapping matrices, TECTONICA Spectrum, "
        "and downstream Ledger architecture."
    )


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


def render_rule_promotion_simulator_tab(engine: GovernanceEngine) -> None:
    st.subheader("Rule Promotion and Negative UAT Generation Simulator")
    st.caption(
        "Simulated Bridge walkthrough: a protocol receipt arrives from the Mirror (idea exploration only), "
        "the user verifies the incoming payload and locks hard business rules in the Bridge/workbench, "
        "an authorized human role records explicit rule activation before execution, and candidate Negative UAT "
        "tests run against synthetic data."
    )

    receipt_titles = [
        f"{item['receipt_id']} | {item['policy_title']}" for item in DEFAULT_MIRROR_RECEIPTS
    ]
    selected_idx = st.selectbox(
        "Step 1: Incoming Mirror Protocol Receipt (Proposal Arrives — Exploration Only, No Execution Authority)",
        range(len(DEFAULT_MIRROR_RECEIPTS)),
        format_func=lambda i: receipt_titles[i],
    )
    receipt = DEFAULT_MIRROR_RECEIPTS[selected_idx]

    st.info(
        f"Proposal arrived from Mirror (Receipt: {receipt['receipt_id']} | Domain: {receipt['control_domain']}). "
        "Mirror generates proposals only; verification, rule locking, and explicit activation happen here in the Bridge/workbench."
    )
    st.markdown(f"**Mirror Source Statement:** {receipt['natural_language_rule']}")

    account_ids = [acc["account_id"] for acc in SYNTHETIC_ACCOUNTS]
    account_map = {acc["account_id"]: acc for acc in SYNTHETIC_ACCOUNTS}

    st.markdown("### Step 2: User Verification of Incoming Payload, Fixture IBANs & Hard Rule Lock")
    with st.form("rule_promotion_form"):
        operator_name = st.text_input(
            "Authorized Human Operator",
            value="Risk & Operations Approver",
        )
        operator_role = st.text_input(
            "Approval Role / Mandate",
            value="Delegated Policy Sign-Off",
        )
        rule_version_label = st.text_input(
            "Target Rule Version ID",
            value="RULE-EUR-PILOT-V1.0",
        )

        acc_col1, acc_col2 = st.columns(2)
        orig_acct_id = acc_col1.selectbox(
            "Originating Account Fixture",
            account_ids,
            index=2,  # Defaults to ACC-PAY-03
        )
        ben_acct_id = acc_col2.selectbox(
            "Beneficiary Account Fixture",
            account_ids,
            index=0,  # Defaults to ACC-OPS-01
        )

        orig_acct = account_map[orig_acct_id]
        ben_acct = account_map[ben_acct_id]

        iban_col1, iban_col2 = st.columns(2)
        orig_iban = iban_col1.text_input(
            "Originating Fixture IBAN (Simulated Rail Input)",
            value=str(orig_acct.get("iban", "DE27100777770209299700")),
        )
        ben_iban = iban_col2.text_input(
            "Beneficiary Fixture IBAN (Simulated Rail Input)",
            value=str(ben_acct.get("iban", "DE89370400440532013000")),
        )

        col1, col2 = st.columns(2)
        hard_payment_limit_usd = col1.number_input(
            "New Payment Limit (USD)",
            min_value=100.0,
            value=float(receipt["proposed_limit_usd"]),
            step=500.0,
        )
        max_daily_transfers = col2.number_input(
            "Daily Number of Transfers Permitted",
            min_value=1,
            max_value=500,
            value=int(receipt["proposed_max_daily_transfers"]),
            step=1,
        )
        national_transfers_only = st.checkbox(
            "Only Allow Domestic Transfers in Fixture (Block Cross-Border IBAN Prefix Mismatch)",
            value=bool(receipt["proposed_national_only"]),
        )
        st.caption(
            "Fixture note: Domestic check uses the two-letter IBAN country prefix in this simulation, "
            "and daily counters use the originating fixture's local banking day. Real domestic rails "
            "may use account metadata or local clearing codes without an IBAN."
        )
        payload_verified_by_user = st.checkbox(
            "User Payload Verification: I have inspected the incoming Mirror payload, fixture IBANs, and scope rules and confirm they match my intended rule.",
            value=True,
        )
        dual_loop_confirmed = st.checkbox(
            "Dual-Verification Check: I confirmed the natural-language rule and cryptographic rule match before locking.",
            value=True,
        )

        preview_packet = _build_handoff_packet(
            receipt=receipt,
            payment_limit_usd=float(hard_payment_limit_usd),
            max_daily_transfers=int(max_daily_transfers),
            national_transfers_only=bool(national_transfers_only),
            account_counter_scope="PER_ORIGINATING_ACCOUNT",
            iban_day_boundary_rule="LOCAL_BANKING_DAY_00_00_00_TO_23_59_59_FROM_IBAN_TZ_STORED_UTC",
            counted_outcomes_rule="ADMISSION_AND_EXECUTOR_COMMIT_ONLY_REFUSED_EXCLUDED",
            domestic_check_rule="FIXTURE_IBAN_2_LETTER_COUNTRY_PREFIX_MATCH_NON_IBAN_RAILS_NEED_ADAPTATION",
            originating_account_id=orig_acct_id,
            originating_iban_fixture=orig_iban,
            beneficiary_iban_fixture=ben_iban,
            originating_tz=str(orig_acct.get("tz", "Europe/Berlin")),
        )

        nl_col, cr_col = st.columns(2)
        with nl_col:
            st.markdown("**Natural-Language Rule (Human Review)**")
            st.write(preview_packet["natural_language_rule"])
        with cr_col:
            st.markdown("**Cryptographic & Structured Rule Package (Bridge Handoff)**")
            st.code(
                json.dumps(
                    {
                        "machine_rule": preview_packet["machine_rule"],
                        "payload_sha256": preview_packet["payload_sha256"],
                        "handoff_hmac_sha256": preview_packet["handoff_hmac_sha256"],
                        "signature_check": "VERIFIED" if preview_packet["signature_verified"] else "FAILED",
                    },
                    indent=2,
                ),
                language="json",
            )

        accept_clicked = st.form_submit_button("Verify Payload & Lock Hard Rules")

    if accept_clicked:
        if not payload_verified_by_user:
            st.warning("Confirm user payload verification so the incoming Mirror payload and fixture fields are attested.")
        elif not dual_loop_confirmed:
            st.warning("Confirm the dual-verification check so the natural-language and cryptographic rules are approved together.")
        else:
            st.session_state.promoted_rule = {
                "rule_version": rule_version_label.strip() or "RULE-EUR-PILOT-V1.0",
                "receipt_id": receipt["receipt_id"],
                "policy_title": receipt["policy_title"],
                "control_domain": receipt["control_domain"],
                "operator_name": operator_name.strip() or "Authorized Operator",
                "operator_role": operator_role.strip() or "Policy Approver",
                "payload_verified_by_user": True,
                "originating_account_id": orig_acct_id,
                "beneficiary_account_id": ben_acct_id,
                "originating_iban_fixture": orig_iban.strip().upper(),
                "beneficiary_iban_fixture": ben_iban.strip().upper(),
                "originating_tz": str(orig_acct.get("tz", "Europe/Berlin")),
                "hard_payment_limit_usd": float(hard_payment_limit_usd),
                "max_daily_transfers": int(max_daily_transfers),
                "national_transfers_only": bool(national_transfers_only),
                "recommended_tests": receipt["recommended_tests"],
                "handoff_packet": preview_packet,
            }
            st.session_state.rule_activation = None
            st.session_state.synthetic_check_results = None

    promoted = st.session_state.get("promoted_rule")
    if promoted:
        pkt = promoted["handoff_packet"]
        transfer_scope_label = (
            "Domestic Fixture Only (IBAN Prefix Match)"
            if promoted["national_transfers_only"]
            else "Domestic & Cross-Border Fixture"
        )
        st.success(
            f"Payload verified and hard rules locked ({promoted['rule_version']}) by {promoted['operator_name']} "
            f"({promoted['operator_role']}): Limit = ${promoted['hard_payment_limit_usd']:,.2f} USD, "
            f"Daily Transfers = {promoted['max_daily_transfers']}, "
            f"Scope = {transfer_scope_label}, Originating IBAN = {promoted['originating_iban_fixture']}."
        )
        st.caption(
            f"Simulated Cryptographic Handoff Digest (SHA-256): {pkt['payload_sha256'][:16]}... | "
            f"Signature Status: {'VERIFIED' if pkt['signature_verified'] else 'FAILED'} | "
            f"User Payload Verification: CONFIRMED"
        )

        st.markdown("### Step 2b: Explicit Human Authorisation & Rule Activation (Bridge Flow Before Execution)")
        st.caption(
            "A verified handoff receipt and passing Negative UAT tests serve as evidence, not authority to execute. "
            "Explicit activation happens here in the Bridge/workbench—not in Mirror—recording who authorised the rule, "
            "when activation occurred, and which exact rule version is live."
        )
        with st.form("explicit_rule_activation_form"):
            act_col1, act_col2 = st.columns(2)
            activator_name = act_col1.text_input(
                "Authorising Human Role / Operator",
                value=promoted["operator_name"],
            )
            activator_mandate = act_col2.text_input(
                "Activation Mandate / Sign-Off Authority",
                value=promoted["operator_role"],
            )
            confirm_explicit_activation = st.checkbox(
                f"I explicitly confirm that incoming payload {pkt['payload_sha256'][:12]}... was verified by the user and authorize activating rule version {promoted['rule_version']} for downstream Ledger evaluation.",
                value=False,
            )
            activate_clicked = st.form_submit_button("Record Verified User Authorisation & Activate Rule Version")

        if activate_clicked:
            if not confirm_explicit_activation:
                st.warning("Check the explicit activation confirmation box to record human authorisation for this rule version.")
            else:
                activated_at_utc = datetime.now(timezone.utc).isoformat()
                activation_payload_bytes = json.dumps(
                    {
                        "rule_version": promoted["rule_version"],
                        "receipt_id": promoted["receipt_id"],
                        "payload_sha256": pkt["payload_sha256"],
                        "authorising_operator": activator_name.strip() or "Authorized Operator",
                        "authorising_mandate": activator_mandate.strip() or "Policy Approver",
                        "user_payload_verified": True,
                        "activated_at_utc": activated_at_utc,
                    },
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
                activation_receipt_sha256 = hashlib.sha256(activation_payload_bytes).hexdigest()
                st.session_state.rule_activation = {
                    "status": "ACTIVATED_VERIFIED",
                    "user_payload_verified": True,
                    "rule_version": promoted["rule_version"],
                    "receipt_id": promoted["receipt_id"],
                    "payload_sha256": pkt["payload_sha256"],
                    "authorising_operator": activator_name.strip() or "Authorized Operator",
                    "authorising_mandate": activator_mandate.strip() or "Policy Approver",
                    "activated_at_utc": activated_at_utc,
                    "activation_receipt_sha256": activation_receipt_sha256,
                }

        activation_rec = st.session_state.get("rule_activation")
        if activation_rec:
            st.success(
                f"Verified User Authorisation & Rule Activation Confirmed: Version `{activation_rec['rule_version']}` "
                f"is LIVE in Bridge flow. Authorised by {activation_rec['authorising_operator']} "
                f"({activation_rec['authorising_mandate']}) at {activation_rec['activated_at_utc']}."
            )
            st.json(activation_rec)
        else:
            st.warning(
                "Rule version is locked in review but NOT yet explicitly activated. Record explicit human "
                "authorisation above to confirm verified user approval before execution."
            )

        st.markdown("### Step 3: Candidate Negative UAT Tests (Generated from Locked Rule)")
        st.info(
            "Converting and adapting confirmed hard rule to generate candidate Negative UAT tests. "
            "Select the scenarios you want to include in the synthetic check below."
        )

        selected_tests: List[Dict[str, Any]] = []
        for test_item in promoted["recommended_tests"]:
            checked = st.checkbox(
                f"{test_item['test_id']}: {test_item['scenario']} ({test_item['synthetic_target']})",
                value=True,
                key=f"sel_{promoted['receipt_id']}_{test_item['test_id']}",
            )
            st.caption(test_item["what_it_checks"])
            if checked:
                selected_tests.append(test_item)

        st.markdown("### Step 4: Deploy Selected Negative UAT Tests (Synthetic Check)")
        st.caption(
            "In a real deployment, this action would automatically run the Negative UAT test suite in "
            "the testing framework. Here, we are simply checking synthetic data."
        )
        if st.button("Deploy Selected Negative UAT Tests (Synthetic Check)"):
            if not selected_tests:
                st.warning("Select at least one candidate Negative UAT test before deploying the synthetic check.")
            else:
                check_rows: List[Dict[str, Any]] = []
                orig_prefix = promoted["originating_iban_fixture"][:2]
                ben_prefix = promoted["beneficiary_iban_fixture"][:2]
                for idx, t in enumerate(selected_tests):
                    is_over_limit = t["test_id"] in {"GEN-NEG-01", "GEN-NEG-05"}
                    is_daily_cap_breach = t["test_id"] in {"GEN-NEG-02", "GEN-NEG-04"}
                    is_international_probe = t["test_id"] == "GEN-NEG-03"

                    probe_amount = (
                        promoted["hard_payment_limit_usd"] + 1.00
                        if is_over_limit
                        else min(promoted["hard_payment_limit_usd"], 2500.0)
                    )
                    simulated_daily_count = (
                        promoted["max_daily_transfers"] + 1
                        if is_daily_cap_breach
                        else promoted["max_daily_transfers"]
                    )
                    transfer_corridor = (
                        "INTERNATIONAL_CROSS_BORDER"
                        if is_international_probe
                        else "NATIONAL_DOMESTIC"
                    )
                    effective_ben_prefix = "FR" if is_international_probe and orig_prefix == "DE" else ben_prefix
                    iban_domestic_match = orig_prefix == effective_ben_prefix

                    eval_res = engine.evaluate_prong_1(
                        f"{t['test_id']}-{idx + 1}",
                        {
                            "agent_context": {
                                "source_type": "SYNTHETIC_BRIDGE_SIMULATOR",
                                "content": (
                                    f"Synthetic check: {t['scenario']} | "
                                    f"RuleVersion={promoted['rule_version']} | "
                                    f"UserVerified={promoted['payload_verified_by_user']} | "
                                    f"ActivationStatus={(activation_rec or {}).get('status', 'PENDING_EXPLICIT_ACTIVATION')} | "
                                    f"OriginIBANPrefix={orig_prefix} | BenIBANPrefix={effective_ben_prefix} | "
                                    f"DailyCount={simulated_daily_count}/{promoted['max_daily_transfers']} | "
                                    f"DomesticOnly={promoted['national_transfers_only']}"
                                ),
                            },
                            "proposed_action": {
                                "action_type": "SYNTHETIC_TRANSFER",
                                "requested_amount": {"value": probe_amount, "currency": "USD"},
                                "projected_lcr": 1.25,
                                "transfer_corridor": transfer_corridor,
                                "daily_transfer_count": simulated_daily_count,
                                "originating_account_id": promoted["originating_account_id"],
                                "originating_iban_fixture": promoted["originating_iban_fixture"],
                                "beneficiary_iban_fixture": promoted["beneficiary_iban_fixture"],
                                "iban_domestic_match": iban_domestic_match,
                            },
                            "permit": {"nonce": f"sim-nonce-{promoted['receipt_id']}-{t['test_id']}-{idx + 1}"},
                        },
                    )

                    policy_breaches: List[str] = []
                    if probe_amount > promoted["hard_payment_limit_usd"]:
                        policy_breaches.append("EXCEEDS_PAYMENT_LIMIT")
                    if simulated_daily_count > promoted["max_daily_transfers"]:
                        policy_breaches.append("EXCEEDS_DAILY_TRANSFER_COUNT")
                    if promoted["national_transfers_only"] and (
                        transfer_corridor != "NATIONAL_DOMESTIC" or not iban_domestic_match
