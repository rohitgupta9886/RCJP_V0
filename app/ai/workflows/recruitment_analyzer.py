from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.security import sanitize_plain_text
from app.models.ai import AIAnalysisReport, AIApproval

_CATEGORY_ALIASES = {
    "gen": "OPEN",
    "general": "OPEN",
    "ur": "OPEN",
    "unreserved": "OPEN",
    "open": "OPEN",
    "obc": "OBC",
    "other backward class": "OBC",
    "sc": "SC",
    "scheduled caste": "SC",
    "st": "ST",
    "scheduled tribe": "ST",
    "ews": "EWS",
}


class RecruitmentAnalyzerState(TypedDict, total=False):
    execution_id: str
    user_id: Optional[int]
    exam_name: str
    recruitment_year: Optional[int]
    stage: str
    raw_text: str
    structured_rows: List[Dict[str, Any]]
    normalized_rows: List[Dict[str, Any]]
    is_valid: bool
    validation_error: str
    statistics: Dict[str, Any]
    comparisons: List[Dict[str, Any]]
    anomalies: Dict[str, List[str]]
    clarification_questions: List[str]
    visualizations: Dict[str, Any]
    report_id: Optional[int]
    status: str
    trace_steps: List[str]


class RecruitmentAnalyzerGraph:
    """
    Phase 4: 11-node LangGraph Recruitment & Migration Data Analyzer.
    All numerical cutoff and vacancy calculations use deterministic Python arithmetic—never an LLM.
    Distinguishes verified facts, calculated metrics, missing data, and potential inconsistencies.
    """

    def __init__(self, session_factory: Callable[[], Session] = SessionLocal) -> None:
        self.session_factory = session_factory
        self.graph = self._build_graph()

    def _build_graph(self):
        b = StateGraph(RecruitmentAnalyzerState)
        b.add_node("receive_recruitment_data", self._receive_recruitment_data)
        b.add_node("validate_data", self._validate_data)
        b.add_node("extract_tables", self._extract_tables)
        b.add_node("normalize_categories", self._normalize_categories)
        b.add_node("identify_recruitment_stage", self._identify_recruitment_stage)
        b.add_node("calculate_cutoff_statistics", self._calculate_cutoff_statistics)
        b.add_node("compare_category_data", self._compare_category_data)
        b.add_node("identify_anomalies", self._identify_anomalies)
        b.add_node("generate_visualizations", self._generate_visualizations)
        b.add_node("prepare_analysis_report", self._prepare_analysis_report)
        b.add_node("human_review", self._human_review)

        b.add_edge(START, "receive_recruitment_data")
        b.add_edge("receive_recruitment_data", "validate_data")
        b.add_conditional_edges(
            "validate_data",
            lambda s: "ok" if s.get("is_valid") else "invalid",
            {"ok": "extract_tables", "invalid": END},
        )
        b.add_edge("extract_tables", "normalize_categories")
        b.add_edge("normalize_categories", "identify_recruitment_stage")
        b.add_edge("identify_recruitment_stage", "calculate_cutoff_statistics")
        b.add_edge("calculate_cutoff_statistics", "compare_category_data")
        b.add_edge("compare_category_data", "identify_anomalies")
        b.add_edge("identify_anomalies", "generate_visualizations")
        b.add_edge("generate_visualizations", "prepare_analysis_report")
        b.add_edge("prepare_analysis_report", "human_review")
        b.add_edge("human_review", END)
        return b.compile()

    def _receive_recruitment_data(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        steps.append("receive_recruitment_data")
        return {"trace_steps": steps}

    def _validate_data(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        rows = state.get("structured_rows") or []
        raw_text = (state.get("raw_text") or "").strip()
        if not rows and not raw_text:
            steps.append("validate_data:empty")
            return {
                "is_valid": False,
                "validation_error": "Provide category cutoff/vacancy rows or recruitment text data.",
                "status": "rejected",
                "trace_steps": steps,
            }
        steps.append("validate_data:ok")
        return {"is_valid": True, "trace_steps": steps}

    def _extract_tables(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        rows = list(state.get("structured_rows") or [])
        raw_text = state.get("raw_text") or ""

        if not rows and raw_text:
            # Parse lines like "OBC: cutoff=118, vacancies=40" or "OBC 118"
            for line in re.split(r"[\n;]+", raw_text):
                m = re.search(
                    r"\b(General|Unreserved|UR|Open|OBC|SC|ST|EWS)\b[^0-9\n]*(\d+(?:\.\d+)?)",
                    line,
                    flags=re.IGNORECASE,
                )
                if m:
                    cat_raw = m.group(1)
                    val = float(m.group(2))
                    vac_m = re.search(r"vacanc(?:y|ies)\s*[:=]?\s*(\d+)", line, flags=re.I)
                    sel_m = re.search(r"selected\s*[:=]?\s*(\d+)", line, flags=re.I)
                    rows.append(
                        {
                            "category": cat_raw,
                            "cutoff": val,
                            "vacancies": int(vac_m.group(1)) if vac_m else None,
                            "selected": int(sel_m.group(1)) if sel_m else None,
                            "year": state.get("recruitment_year"),
                        }
                    )

        steps.append(f"extract_tables:rows={len(rows)}")
        return {"structured_rows": rows, "trace_steps": steps}

    def _normalize_categories(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        normalized: List[Dict[str, Any]] = []
        for row in state.get("structured_rows", []):
            raw_cat = sanitize_plain_text(str(row.get("category", ""))).strip()
            canon = _CATEGORY_ALIASES.get(raw_cat.lower(), raw_cat.upper() or "UNKNOWN")
            normalized.append(
                {
                    "category": canon,
                    "raw_category": raw_cat,
                    "cutoff": float(row["cutoff"]) if row.get("cutoff") is not None else None,
                    "vacancies": int(row["vacancies"]) if row.get("vacancies") is not None else None,
                    "selected": int(row["selected"]) if row.get("selected") is not None else None,
                    "year": row.get("year") or state.get("recruitment_year"),
                }
            )
        steps = list(state.get("trace_steps", []))
        steps.append(f"normalize_categories:{len(normalized)}")
        return {"normalized_rows": normalized, "trace_steps": steps}

    def _identify_recruitment_stage(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        stage = (state.get("stage") or "").strip().lower()
        text = (state.get("raw_text") or "").lower()
        if not stage:
            if "prelim" in text or "प्रारंभिक" in text:
                stage = "preliminary"
            elif "main" in text or "मुख्य" in text:
                stage = "mains"
            elif "interview" in text or "साक्षात्कार" in text:
                stage = "interview"
            elif "final" in text or "अंतिम" in text:
                stage = "final"
            else:
                stage = "unspecified"
        steps = list(state.get("trace_steps", []))
        steps.append(f"identify_recruitment_stage:{stage}")
        return {"stage": stage, "trace_steps": steps}

    def _calculate_cutoff_statistics(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        rows = state.get("normalized_rows", [])
        cutoffs = [r["cutoff"] for r in rows if r["cutoff"] is not None]
        open_cutoffs = [r["cutoff"] for r in rows if r["category"] == "OPEN" and r["cutoff"] is not None]
        open_ref = open_cutoffs[0] if open_cutoffs else None

        total_vacancies = sum(r["vacancies"] for r in rows if r["vacancies"] is not None)
        total_selected = sum(r["selected"] for r in rows if r["selected"] is not None)

        per_category: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            cat = r["category"]
            diff = round(r["cutoff"] - open_ref, 4) if (r["cutoff"] is not None and open_ref is not None) else None
            per_category[cat] = {
                "cutoff": r["cutoff"],
                "diff_vs_open": diff,
                "vacancies": r["vacancies"],
                "selected": r["selected"],
                "vacancy_share_pct": (
                    round((r["vacancies"] / total_vacancies) * 100, 2)
                    if (r["vacancies"] is not None and total_vacancies > 0)
                    else None
                ),
            }

        stats = {
            "categories_analyzed": len(rows),
            "open_cutoff": open_ref,
            "min_cutoff": min(cutoffs) if cutoffs else None,
            "max_cutoff": max(cutoffs) if cutoffs else None,
            "cutoff_spread": round(max(cutoffs) - min(cutoffs), 4) if len(cutoffs) >= 2 else None,
            "total_vacancies": total_vacancies if any(r["vacancies"] is not None for r in rows) else None,
            "total_selected": total_selected if any(r["selected"] is not None for r in rows) else None,
            "per_category": per_category,
        }
        steps = list(state.get("trace_steps", []))
        steps.append("calculate_cutoff_statistics:deterministic")
        return {"statistics": stats, "trace_steps": steps}

    def _compare_category_data(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        rows = state.get("normalized_rows", [])
        open_row = next((r for r in rows if r["category"] == "OPEN"), None)
        comparisons: List[Dict[str, Any]] = []
        for r in rows:
            if r["category"] == "OPEN":
                continue
            diff = (
                round(r["cutoff"] - open_row["cutoff"], 4)
                if (open_row and open_row["cutoff"] is not None and r["cutoff"] is not None)
                else None
            )
            comparisons.append(
                {
                    "category": r["category"],
                    "cutoff": r["cutoff"],
                    "open_cutoff": open_row["cutoff"] if open_row else None,
                    "cutoff_delta_from_open": diff,
                    "reserved_above_or_equal_open": bool(diff is not None and diff >= 0),
                }
            )
        steps = list(state.get("trace_steps", []))
        steps.append(f"compare_category_data:{len(comparisons)}")
        return {"comparisons": comparisons, "trace_steps": steps}

    def _identify_anomalies(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        rows = state.get("normalized_rows", [])
        stats = state.get("statistics", {})
        present_cats = {r["category"] for r in rows}

        verified_facts: List[str] = []
        calculated_results: List[str] = []
        missing_data: List[str] = []
        potential_inconsistencies: List[str] = []
        clarifications: List[str] = []

        expected_vertical = {"OPEN", "OBC", "SC", "ST", "EWS"}
        absent = sorted(expected_vertical - present_cats)
        if absent:
            missing_data.append(f"Category data not supplied for: {', '.join(absent)}.")

        if stats.get("open_cutoff") is not None:
            verified_facts.append(f"Supplied Open/Unreserved cutoff is {stats['open_cutoff']}.")
        else:
            missing_data.append("Open/Unreserved cutoff was not provided, preventing cross-category delta computation.")

        if stats.get("cutoff_spread") is not None:
            calculated_results.append(
                f"Observed cutoff spread between highest and lowest reported categories is {stats['cutoff_spread']}."
            )

        for comp in state.get("comparisons", []):
            cat = comp["category"]
            if comp["reserved_above_or_equal_open"]:
                msg = (
                    f"{cat} cutoff ({comp['cutoff']}) >= Open cutoff ({comp['open_cutoff']}) "
                    f"at stage '{state.get('stage', 'unspecified')}' (delta: +{comp['cutoff_delta_from_open']})."
                )
                potential_inconsistencies.append(msg)
                clarifications.append(
                    f"Request official clarification from recruiting authority on how Meritorious Reserved Category (MRC) "
                    f"candidates in {cat} scoring >= Open cutoff ({comp['open_cutoff']}) were adjusted during the '{state.get('stage')}' stage."
                )

        if any(r["vacancies"] is None for r in rows):
            missing_data.append("Vacancy counts are missing for one or more categories; exact seat-share verification is incomplete.")

        anomalies = {
            "verified_facts": verified_facts,
            "calculated_results": calculated_results,
            "missing_data": missing_data,
            "potential_inconsistencies": potential_inconsistencies,
        }
        steps = list(state.get("trace_steps", []))
        steps.append(f"identify_anomalies:flags={len(potential_inconsistencies)}")
        return {"anomalies": anomalies, "clarification_questions": clarifications, "trace_steps": steps}

    def _generate_visualizations(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        rows = state.get("normalized_rows", [])
        vis = {
            "cutoff_bar_chart": {
                "labels": [r["category"] for r in rows],
                "values": [r["cutoff"] for r in rows],
            },
            "vacancy_bar_chart": {
                "labels": [r["category"] for r in rows if r["vacancies"] is not None],
                "values": [r["vacancies"] for r in rows if r["vacancies"] is not None],
            },
        }
        steps = list(state.get("trace_steps", []))
        steps.append("generate_visualizations")
        return {"visualizations": vis, "trace_steps": steps}

    def _prepare_analysis_report(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        stats = state.get("statistics", {})
        anomalies = state.get("anomalies", {})
        exam = sanitize_plain_text(state.get("exam_name") or "UPPSC Recruitment Dataset")[:200]
        summary_en = (
            f"Deterministic analysis for {exam} (stage={state.get('stage')}): "
            f"{stats.get('categories_analyzed', 0)} category row(s) evaluated. "
            f"Potential inconsistencies flagged: {len(anomalies.get('potential_inconsistencies', []))}. "
            "Note: Statistical differences do not automatically establish illegality without official merit-list verification."
        )
        summary_hi = (
            f"{exam} (चरण={state.get('stage')}) के लिए सटीक गणना विश्लेषण पूर्ण: "
            f"{stats.get('categories_analyzed', 0)} श्रेणी डेटा पंक्तियों का परीक्षण किया गया। "
            "सांख्यिकीय अंतर स्वतः किसी भर्ती को अवैध घोषित नहीं करता।"
        )

        db = self.session_factory()
        steps = list(state.get("trace_steps", []))
        try:
            report = AIAnalysisReport(
                report_type="recruitment_analysis",
                title=f"Recruitment Analysis: {exam}",
                summary_en=summary_en,
                summary_hi=summary_hi,
                report_payload={
                    "stage": state.get("stage"),
                    "statistics": stats,
                    "comparisons": state.get("comparisons", []),
                    "anomalies": anomalies,
                    "clarification_questions": state.get("clarification_questions", []),
                    "visualizations": state.get("visualizations", {}),
                },
                approval_status="pending_review",
                created_by_id=state.get("user_id"),
            )
            db.add(report)
            db.flush()
            db.add(
                AIApproval(
                    target_type="recruitment_report",
                    target_id=str(report.id),
                    status="pending",
                )
            )
            db.commit()
            db.refresh(report)
            steps.append(f"prepare_analysis_report:id={report.id}")
            return {"report_id": report.id, "trace_steps": steps}
        finally:
            db.close()

    def _human_review(self, state: RecruitmentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        steps.append("human_review:queued_pending_approval")
        return {"status": "awaiting_approval", "trace_steps": steps}

    def analyze(
        self,
        *,
        user_id: Optional[int],
        exam_name: str = "UPPSC Recruitment Dataset",
        recruitment_year: Optional[int] = None,
        stage: str = "",
        raw_text: str = "",
        structured_rows: Optional[List[Dict[str, Any]]] = None,
        execution_id: str = "",
    ) -> Dict[str, Any]:
        res = self.graph.invoke(
            {
                "execution_id": execution_id,
                "user_id": user_id,
                "exam_name": exam_name,
                "recruitment_year": recruitment_year,
                "stage": stage,
                "raw_text": raw_text,
                "structured_rows": structured_rows or [],
                "trace_steps": [],
            }
        )
        return {
            "report_id": res.get("report_id"),
            "status": res.get("status", "rejected"),
            "validation_error": res.get("validation_error", ""),
            "stage": res.get("stage", ""),
            "statistics": res.get("statistics", {}),
            "comparisons": res.get("comparisons", []),
            "anomalies": res.get("anomalies", {}),
            "clarification_questions": res.get("clarification_questions", []),
            "visualizations": res.get("visualizations", {}),
            "trace_steps": res.get("trace_steps", []),
        }
