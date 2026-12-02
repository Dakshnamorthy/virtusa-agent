import logging
from typing import Any

from langgraph.graph import END, StateGraph

from cidan.agents import circular_understanding, policy_mapping, reporting, rule_authoring
from cidan.agents import testing_validation
from cidan.ingestion.retrieval import retrieve
from cidan.ingestion.vector_store import ingest
from cidan.models import Obligation, PolicyFinding
from cidan.workflow.state import WorkflowState

logger = logging.getLogger(__name__)

BLOCKED_AFTER = {
    "ingestion": ["circular_understanding", "policy_mapping", "rule_authoring", "testing_validation", "impact_reporting"],
    "circular_understanding": ["policy_mapping", "rule_authoring", "testing_validation", "impact_reporting"],
    "policy_mapping": ["rule_authoring", "testing_validation", "impact_reporting"],
    "rule_authoring": ["testing_validation", "impact_reporting"],
    "testing_validation": ["impact_reporting"],
    "impact_reporting": [],
}


def build_graph() -> Any:
    def failure(stage: str, exc: Exception) -> dict:
        err_msg = f"[ERROR] ❌ Workflow stage '{stage}' failed: {exc}"
        print(err_msg, flush=True)
        logger.exception("Workflow stage failed: %s", stage)
        return {
            "stage": "failed",
            "failed_stage": stage,
            "blocked_stages": BLOCKED_AFTER[stage],
            "error": f"{stage}: {exc}",
        }

    def ingest_node(_state: WorkflowState) -> dict:
        try:
            workflow_id = _state.get("workflow_id", "unknown")
            if not _state.get("workflow_id"):
                raise ValueError("A workflow identifier is required.")

            print("\n" + "=" * 80, flush=True)
            print(f"[CIDAN PIPELINE] 🚀 Starting Compliance Workflow: {workflow_id}", flush=True)
            print("[INGESTION] 🔄 Ingestion & Vector Retrieval running...", flush=True)
            ingest()
            docs = retrieve(
                "loan approval requirements, obligations, scope, thresholds, actions",
                ["circular", "amendment", "standalone_document"], k=12,
            )
            print(f"[INGESTION] ✅ Ingestion completed: Retrieved {len(docs)} circular passages from vector store.", flush=True)
            return {
                "documents": docs,
                "stage": "ingested",
                "error": None,
            }
        except Exception as exc:
            return failure("ingestion", exc)

    def understand_node(state: WorkflowState) -> dict:
        try:
            print("\n" + "=" * 80, flush=True)
            print("[AGENT 1] 🤖 AGENT 1 RUNNING: Circular Understanding & Obligation Extraction...", flush=True)
            doc_count = len(state.get("documents", []))
            print(f"[AGENT 1] 📄 Parsing regulatory circular passages ({doc_count} chunks)...", flush=True)

            results = circular_understanding.run(state["documents"])

            # Align extracted obligations dynamically against baseline policy documents
            try:
                from cidan.agents.amendment_alignment import (
                    align_obligation,
                    detect_document_relationships,
                    diff_values,
                )
                baseline_docs = retrieve(
                    "policy clauses rules thresholds requirements",
                    ["policy_handbook", "baseline_policy"],
                    k=12,
                )
                relationships = (
                    detect_document_relationships([*state["documents"], *baseline_docs])
                    if baseline_docs
                    else {"has_baseline": False, "mode": "standalone"}
                )
                for obl in results:
                    cls_val, prev_req, base_cit = align_obligation(
                        obl.clause_id,
                        obl.text,
                        relationships,
                        baseline_docs,
                        table_cell_text=obl.supporting_excerpt,
                    )
                    obl.change_classification = cls_val  # type: ignore[assignment]
                    obl.previous_requirement = prev_req
                    obl.amended_requirement = obl.text
                    obl.baseline_citation = base_cit
                    obl.changed_values = diff_values(prev_req, obl.text) if prev_req else []
                    obl.baseline_available = bool(baseline_docs)
            except Exception as align_exc:
                logger.warning("Amendment alignment skipped/fallback: %s", align_exc)

            obligations = [item.model_dump(mode="json") for item in results]

            print(f"[AGENT 1] ✅ AGENT 1 COMPLETED: Extracted {len(obligations)} regulatory obligations successfully!", flush=True)
            for idx, obl in enumerate(obligations[:3], start=1):
                print(f"[AGENT 1]   • [{obl.get('obligation_id', f'OBL-{idx}')}] {obl.get('clause_id', '')}: {obl.get('text', '')[:90]}...", flush=True)
            print("=" * 80 + "\n", flush=True)
            return {"obligations": obligations, "stage": "understood"}
        except Exception as exc:
            return failure("circular_understanding", exc)

    def mapping_node(state: WorkflowState) -> dict:
        try:
            print("\n" + "=" * 80, flush=True)
            print("[AGENT 2] 🤖 AGENT 2 RUNNING: Policy Mapping & Gap Analysis...", flush=True)
            obligations = [Obligation.model_validate(item) for item in state["obligations"]]
            from cidan.ingestion.retrieval import retrieve

            print(f"[AGENT 2] 🔍 Cross-referencing {len(obligations)} obligations against bank internal policy handbook...", flush=True)
            import time
            from concurrent.futures import ThreadPoolExecutor
            from cidan.config import get_settings

            use_nvidia = bool(get_settings().nvidia_api_key)

            def _map_one(obligation: Obligation):
                from cidan.ingestion.retrieval import retrieve_policy_candidates

                policy_docs = retrieve_policy_candidates(obligation, top_k=4)
                if not policy_docs:
                    query = (
                        f"{obligation.text} {obligation.applicability} "
                        f"{obligation.product_type} {obligation.required_action}"
                    )
                    policy_docs = retrieve(query, ["policy_handbook", "baseline_policy"], k=4)
                return policy_mapping.run([obligation], policy_docs)

            findings = []
            if use_nvidia and len(obligations) > 1:
                with ThreadPoolExecutor(max_workers=min(4, len(obligations))) as pool:
                    mapped_batches = list(pool.map(_map_one, obligations))
                for idx, (obligation, mapped) in enumerate(zip(obligations, mapped_batches), start=1):
                    findings.extend(mapped)
                    status_label = mapped[0].status if mapped else "requires_human_review"
                    print(f"[AGENT 2]   [{idx}/{len(obligations)}] Obligation {obligation.obligation_id} -> Finding: {status_label}", flush=True)
            else:
                for idx, obligation in enumerate(obligations, start=1):
                    if idx > 1 and not use_nvidia:
                        time.sleep(1.8)  # Allow TPM bucket to replenish
                    mapped = _map_one(obligation)
                    findings.extend(mapped)
                    status_label = mapped[0].status if mapped else "requires_human_review"
                    print(f"[AGENT 2]   [{idx}/{len(obligations)}] Obligation {obligation.obligation_id} -> Finding: {status_label}", flush=True)

            findings_json = [item.model_dump(mode="json") for item in findings]
            print(f"[AGENT 2] ✅ AGENT 2 COMPLETED: Identified {len(findings_json)} policy gaps and alignment findings!", flush=True)
            print("=" * 80 + "\n", flush=True)
            return {"findings": findings_json, "stage": "mapped"}
        except Exception as exc:
            return failure("policy_mapping", exc)

    def author_node(state: WorkflowState) -> dict:
        try:
            print("\n" + "=" * 80, flush=True)
            print("[AGENT 3] 🤖 AGENT 3 RUNNING: Rule Authoring & Synthesis...", flush=True)
            findings = [PolicyFinding.model_validate(item) for item in state["findings"]]
            print(f"[AGENT 3] ✍️ Synthesizing declarative rule proposals for {len(findings)} findings...", flush=True)

            proposals = rule_authoring.run(state["obligations"], findings)
            proposals_json = [item.model_dump(mode="json") for item in proposals]

            print(f"[AGENT 3] ✅ AGENT 3 COMPLETED: Authored {len(proposals_json)} compliance rule proposals!", flush=True)
            for idx, p in enumerate(proposals_json[:3], start=1):
                print(f"[AGENT 3]   • Rule {p.get('rule_id', idx)}: {p.get('title', 'Rule Proposal')} (Status: {p.get('status', 'draft')})", flush=True)
            print("=" * 80 + "\n", flush=True)
            return {"proposals": proposals_json, "stage": "authored"}
        except Exception as exc:
            return failure("rule_authoring", exc)

    def test_node(state: WorkflowState) -> dict:
        try:
            print("\n" + "=" * 80, flush=True)
            print("[AGENT 4] 🤖 AGENT 4 RUNNING: Testing & Sandbox Validation...", flush=True)
            from cidan.models import RuleProposal

            from concurrent.futures import ThreadPoolExecutor
            from cidan.config import get_settings

            proposals = [RuleProposal.model_validate(p) for p in state["proposals"]]
            obligations = [Obligation.model_validate(o) for o in state.get("obligations", [])]
            print(f"[AGENT 4] 🧪 Generating and executing synthetic validation test suites for {len(proposals)} rules...", flush=True)

            use_nvidia = bool(get_settings().nvidia_api_key)
            summaries = []
            doc_cases = []
            if use_nvidia and proposals:
                with ThreadPoolExecutor(max_workers=min(5, len(proposals) + 1)) as pool:
                    rule_futures = [pool.submit(testing_validation.run, p) for p in proposals]
                    doc_future = pool.submit(
                        testing_validation.generate_llm_document_cases,
                        obligations,
                        proposals,
                        target_count=25,
                    )
                    for idx, (proposal, fut) in enumerate(zip(proposals, rule_futures), start=1):
                        summary = fut.result()
                        summaries.append(summary)
                        print(f"[AGENT 4]   [{idx}/{len(proposals)}] Rule {proposal.rule_id}: {summary.total} tests executed (Passed: {summary.passed}, Failed: {summary.failed})", flush=True)
                    doc_cases = doc_future.result()
            else:
                for idx, proposal in enumerate(proposals, start=1):
                    summary = testing_validation.run(proposal)
                    summaries.append(summary)
                    print(f"[AGENT 4]   [{idx}/{len(proposals)}] Rule {proposal.rule_id}: {summary.total} tests executed (Passed: {summary.passed}, Failed: {summary.failed})", flush=True)
                doc_cases = testing_validation.generate_llm_document_cases(
                    obligations, proposals, target_count=25
                )
            if doc_cases:
                if summaries:
                    summaries[0] = summaries[0].model_copy(
                        update={"results": doc_cases + summaries[0].results}
                    )
                else:
                    from cidan.models import TestSummary

                    total_doc = len(doc_cases)
                    passed_doc = sum(1 for r in doc_cases if r.passed)
                    failed_doc = total_doc - passed_doc
                    summaries.append(
                        TestSummary(
                            total=total_doc,
                            passed=passed_doc,
                            failed=failed_doc,
                            skipped=0,
                            invalid=0,
                            pass_rate=(passed_doc / total_doc) if total_doc else None,
                            results=doc_cases,
                        )
                    )

            summaries = testing_validation.ensure_25_test_suite(proposals, summaries, target_count=25)

            tested = []
            for proposal, summary in zip(state["proposals"], summaries):
                updated = dict(proposal)
                updated["status"] = "validated" if summary.failed == 0 and summary.invalid == 0 else "draft"
                tested.append(updated)

            total_cases = sum(s.total for s in summaries)
            total_passed = sum(s.passed for s in summaries)
            print(f"[AGENT 4] ✅ AGENT 4 COMPLETED: Validation finished ({total_passed}/{total_cases} test cases passed across all rules)!", flush=True)
            print("=" * 80 + "\n", flush=True)
            return {
                "proposals": tested,
                "tests": [item.model_dump(mode="json") for item in summaries],
                "stage": "tested",
            }
        except Exception as exc:
            return failure("testing_validation", exc)

    def report_node(state: WorkflowState) -> dict:
        try:
            print("\n" + "=" * 80, flush=True)
            print("[REPORTING] 📊 REPORTING AGENT RUNNING: Generating Final Compliance Report...", flush=True)
            from cidan.models import RuleProposal, TestSummary

            report_data = reporting.run(
                [Obligation.model_validate(item) for item in state["obligations"]],
                [PolicyFinding.model_validate(item) for item in state["findings"]],
                [RuleProposal.model_validate(item) for item in state["proposals"]],
                [TestSummary.model_validate(item) for item in state["tests"]],
            )
            print("[REPORTING] ✅ REPORTING AGENT COMPLETED: Executive summary, risk metrics, and audit pack synthesized!", flush=True)
            print("=" * 80, flush=True)
            print(f"[CIDAN PIPELINE] 🎉 ALL 4 AGENTS COMPLETED SUCCESSFULLY! Workflow ready for review.", flush=True)
            print("=" * 80 + "\n", flush=True)
            return {"report": report_data, "stage": "awaiting_human_review"}
        except Exception as exc:
            return failure("impact_reporting", exc)

    builder = StateGraph(WorkflowState)
    for name, node in [
        ("ingest", ingest_node),
        ("understand", understand_node),
        ("map", mapping_node),
        ("author", author_node),
        ("test", test_node),
        ("report", report_node),
    ]:
        builder.add_node(name, node)
    builder.set_entry_point("ingest")
    chain = [("ingest", "understand"), ("understand", "map"), ("map", "author"),
             ("author", "test"), ("test", "report")]
    for current, following in chain:
        builder.add_conditional_edges(
            current,
            lambda state: "stop" if state.get("error") else "continue",
            {"stop": END, "continue": following},
        )
    builder.add_edge("report", END)
    return builder.compile()


def run_graph(workflow_id: str) -> dict[str, Any]:
    graph = build_graph()
    return graph.invoke({"workflow_id": workflow_id, "stage": "started", "error": None})
