from __future__ import annotations

import time
import uuid
from typing import Any, Callable, Dict, Iterator, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from app.ai.checkpointer import SQLAlchemyCheckpointSaver
from app.ai.guardrails import detect_language_code, detect_prompt_injection, sanitize_ai_input
from app.ai.logging import log_ai_event, persist_workflow_execution
from app.ai.providers import ModelProviderService, ProviderError, ProviderNotConfiguredError
from app.ai.state import OrchestratorState
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import ADMIN_ROLES, EDITOR_ROLES, REVIEWER_ROLES, UserRole, role_in
from app.models.ai import AIConversation, AIMessage, AIModelConfiguration

WORKFLOW_MODULES = {
    "legal_assistant",
    "document_analyzer",
    "recruitment_analyzer",
    "grievance_assistant",
    "content_assistant",
    "news_monitor",
    "petition_assistant",
}

STAFF_ONLY_WORKFLOWS = {
    "document_analyzer",
    "content_assistant",
    "news_monitor",
    "petition_assistant",
}


class AIOrchestrator:
    """
    Central LangGraph StateGraph router directing requests to modular AI workflows
    with RBAC checks, prompt-injection defense, persistent SQLAlchemy checkpointing,
    and execution telemetry.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        provider_service: Optional[ModelProviderService] = None,
    ) -> None:
        self.session_factory = session_factory
        self.provider_service = provider_service or ModelProviderService()
        self.checkpointer = SQLAlchemyCheckpointSaver(session_factory=session_factory)
        self.graph = self._build_graph()

    def _build_graph(self):
        builder = StateGraph(OrchestratorState)
        builder.add_node("receive_request", self._node_receive_request)
        builder.add_node("detect_language", self._node_detect_language)
        builder.add_node("classify_intent", self._node_classify_intent)
        builder.add_node("check_access_and_module", self._node_check_access_and_module)
        builder.add_node("dispatch_workflow", self._node_dispatch_workflow)
        builder.add_node("handle_rejection", self._node_handle_rejection)

        builder.add_edge(START, "receive_request")
        builder.add_conditional_edges(
            "receive_request",
            self._route_after_receive,
            {"reject": "handle_rejection", "continue": "detect_language"},
        )
        builder.add_edge("detect_language", "classify_intent")
        builder.add_edge("classify_intent", "check_access_and_module")
        builder.add_conditional_edges(
            "check_access_and_module",
            self._route_after_access,
            {"dispatch": "dispatch_workflow", "reject": "handle_rejection"},
        )
        builder.add_edge("dispatch_workflow", END)
        builder.add_edge("handle_rejection", END)

        return builder.compile(checkpointer=self.checkpointer)

    def _node_receive_request(self, state: OrchestratorState) -> Dict[str, Any]:
        raw = state.get("raw_query", "")
        cleaned = sanitize_ai_input(raw)
        is_injection, pattern = detect_prompt_injection(raw)
        steps = list(state.get("trace_steps", []))
        steps.append("receive_request")
        if not cleaned:
            return {
                "sanitized_query": "",
                "injection_detected": False,
                "access_granted": False,
                "rejection_reason": "Query cannot be empty.",
                "trace_steps": steps,
            }
        if is_injection:
            log_ai_event("prompt_injection_blocked", pattern=pattern, thread_id=state.get("thread_id", ""))
            return {
                "sanitized_query": cleaned,
                "injection_detected": True,
                "injection_pattern": pattern,
                "access_granted": False,
                "rejection_reason": "Request blocked by security guardrails (unsafe instruction override pattern).",
                "trace_steps": steps,
            }
        return {
            "sanitized_query": cleaned,
            "injection_detected": False,
            "injection_pattern": "",
            "trace_steps": steps,
        }

    def _route_after_receive(self, state: OrchestratorState) -> str:
        if state.get("injection_detected") or not state.get("sanitized_query"):
            return "reject"
        return "continue"

    def _node_detect_language(self, state: OrchestratorState) -> Dict[str, Any]:
        lang = detect_language_code(state.get("sanitized_query", ""))
        steps = list(state.get("trace_steps", []))
        steps.append(f"detect_language:{lang}")
        return {"language": lang, "trace_steps": steps}

    def _node_classify_intent(self, state: OrchestratorState) -> Dict[str, Any]:
        requested = (state.get("requested_module") or "").strip().lower()
        q = state.get("sanitized_query", "").lower()
        steps = list(state.get("trace_steps", []))

        if requested in WORKFLOW_MODULES:
            workflow = requested
            intent = f"explicit:{requested}"
        elif any(k in q for k in ("grievance", "complaint", "roll number", "शिकायत", "मामला")):
            workflow = "grievance_assistant"
            intent = "grievance_intake"
        elif any(k in q for k in ("analyze pdf", "compare order", "government order analysis", "दस्तावेज़ विश्लेषण")):
            workflow = "document_analyzer"
            intent = "document_analysis"
        elif any(k in q for k in ("cutoff", "vacancy", "selection data", "मेरिट विश्लेषण", "कटऑफ")):
            workflow = "recruitment_analyzer"
            intent = "recruitment_data_analysis"
        elif any(k in q for k in ("translate", "draft article", "press release", "अनुवाद")):
            workflow = "content_assistant"
            intent = "bilingual_content"
        elif any(k in q for k in ("news monitor", "latest notification check", "ताज़ा समाचार")):
            workflow = "news_monitor"
            intent = "official_source_monitoring"
        elif any(k in q for k in ("petition draft", "memorandum draft", "ज्ञापन मसौदा", "याचिका")):
            workflow = "petition_assistant"
            intent = "petition_memorandum"
        else:
            workflow = "legal_assistant"
            intent = "legal_reservation_qa"

        steps.append(f"classify_intent:{workflow}")
        return {"intent": intent, "target_workflow": workflow, "trace_steps": steps}

    def _node_check_access_and_module(self, state: OrchestratorState) -> Dict[str, Any]:
        settings = get_settings()
        workflow = state.get("target_workflow", "legal_assistant")
        user_role = state.get("user_role", UserRole.PUBLIC_VISITOR.value)
        steps = list(state.get("trace_steps", []))

        if not settings.AI_ENABLED:
            steps.append("check_access:ai_disabled")
            return {
                "access_granted": False,
                "module_enabled": False,
                "rejection_reason": "AI subsystem is currently disabled by administrator configuration.",
                "trace_steps": steps,
            }

        db = self.session_factory()
        try:
            cfg = (
                db.query(AIModelConfiguration)
                .filter(AIModelConfiguration.module_name == workflow)
                .first()
            )
            module_enabled = cfg.is_enabled if cfg else True
            requires_approval = cfg.requires_human_approval if cfg else (workflow != "legal_assistant")
        finally:
            db.close()

        if not module_enabled:
            steps.append(f"check_access:module_disabled:{workflow}")
            return {
                "access_granted": False,
                "module_enabled": False,
                "rejection_reason": f"AI module '{workflow}' is currently disabled by administrator.",
                "trace_steps": steps,
            }

        if workflow in STAFF_ONLY_WORKFLOWS and not role_in(
            user_role, EDITOR_ROLES | REVIEWER_ROLES | ADMIN_ROLES
        ):
            steps.append(f"check_access:forbidden:{user_role}")
            return {
                "access_granted": False,
                "module_enabled": True,
                "rejection_reason": f"Role '{user_role}' is not authorized to execute '{workflow}'.",
                "trace_steps": steps,
            }

        steps.append("check_access:granted")
        return {
            "access_granted": True,
            "module_enabled": True,
            "requires_human_approval": requires_approval,
            "trace_steps": steps,
        }

    def _route_after_access(self, state: OrchestratorState) -> str:
        return "dispatch" if state.get("access_granted") else "reject"

    def _node_handle_rejection(self, state: OrchestratorState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        steps.append("handle_rejection")
        return {
            "status": "rejected",
            "response_text": state.get("rejection_reason") or "Request could not be processed.",
            "citations": [],
            "trace_steps": steps,
        }

    def _node_dispatch_workflow(self, state: OrchestratorState) -> Dict[str, Any]:
        workflow = state.get("target_workflow", "legal_assistant")
        lang = state.get("language", "en")
        query = state.get("sanitized_query", "")
        user_id = state.get("user_id")
        exec_id = state.get("request_id", "")
        steps = list(state.get("trace_steps", []))
        steps.append(f"dispatch_workflow:{workflow}")

        # Delegate to specialized modular LangGraph sub-workflows (Phases 2-7)
        if workflow == "legal_assistant":
            from app.ai.workflows.legal_assistant import LegalAssistantGraph

            sub = LegalAssistantGraph(
                session_factory=self.session_factory,
                provider_service=self.provider_service,
            )
            mode = state.get("response_mode", "direct")
            out = sub.invoke(query, execution_id=exec_id, response_mode=mode)
            steps.extend(out.get("trace_steps", []))
            return {
                "status": out["status"],
                "response_text": out["response_text"],
                "offer_simple_explanation": bool(out.get("offer_simple_explanation", False)),
                "citations": out.get("citations", []),
                "provider_used": out.get("provider_used", "none"),
                "model_used": out.get("model_used", "none"),
                "prompt_tokens": out.get("prompt_tokens", 0),
                "completion_tokens": out.get("completion_tokens", 0),
                "estimated_cost_usd": out.get("estimated_cost_usd", 0.0),
                "trace_steps": steps,
            }

        if workflow == "grievance_assistant":
            from app.ai.workflows.grievance_assistant import GrievanceAssistantGraph

            sub = GrievanceAssistantGraph(
                session_factory=self.session_factory,
                provider_service=self.provider_service,
            )
            out = sub.start_draft(user_id=user_id, raw_input=query, execution_id=exec_id)
            steps.extend(out.get("trace_steps", []))
            draft_text = (out.get("structured_draft") or {}).get("suggested_grievance_draft", "")
            return {
                "status": "completed" if out.get("draft_id") else out.get("status", "rejected"),
                "response_text": draft_text or out.get("rejection_reason", ""),
                "citations": (out.get("structured_draft") or {}).get("relevant_rules", []),
                "provider_used": out.get("provider_used", "none"),
                "model_used": "grievance-workflow",
                "requires_human_approval": True,
                "trace_steps": steps,
            }

        if workflow == "recruitment_analyzer":
            from app.ai.workflows.recruitment_analyzer import RecruitmentAnalyzerGraph

            sub = RecruitmentAnalyzerGraph(session_factory=self.session_factory)
            out = sub.analyze(user_id=user_id, raw_text=query, execution_id=exec_id)
            steps.extend(out.get("trace_steps", []))
            if out.get("validation_error"):
                return {
                    "status": "rejected",
                    "response_text": out["validation_error"],
                    "citations": [],
                    "provider_used": "deterministic_python",
                    "model_used": "deterministic_python",
                    "trace_steps": steps,
                }
            return {
                "status": "completed",
                "response_text": (
                    f"Deterministic Recruitment Analysis queued (Report ID #{out.get('report_id')}, stage={out.get('stage')}). "
                    f"Categories evaluated: {out.get('statistics', {}).get('categories_analyzed', 0)}."
                ),
                "citations": [],
                "provider_used": "deterministic_python",
                "model_used": "deterministic_python",
                "requires_human_approval": True,
                "trace_steps": steps,
            }

        if workflow == "document_analyzer":
            from app.ai.workflows.document_analyzer import DocumentAnalyzerGraph

            sub = DocumentAnalyzerGraph(
                session_factory=self.session_factory,
                provider_service=self.provider_service,
            )
            out = sub.start_analysis(user_id=user_id, filename="orchestrator-input.txt", raw_text=query, execution_id=exec_id)
            steps.extend(out.get("trace_steps", []))
            return {
                "status": "completed",
                "response_text": out.get("summary_en") or out.get("validation_error") or "",
                "citations": [],
                "provider_used": "document_workflow",
                "model_used": "document_workflow",
                "requires_human_approval": True,
                "trace_steps": steps,
            }

        if workflow == "content_assistant":
            from app.ai.workflows.content_assistant import ContentAssistantGraph

            sub = ContentAssistantGraph(
                session_factory=self.session_factory,
                provider_service=self.provider_service,
            )
            out = sub.start_generation(user_id=user_id, task="translate_en_hi" if lang == "en" else "summarize", tone="institutional", source_text=query, execution_id=exec_id)
            steps.extend(out.get("trace_steps", []))
            return {
                "status": "completed",
                "response_text": out.get("output_en") or out.get("output_hi") or "",
                "citations": [],
                "provider_used": out.get("provider_used", "none"),
                "model_used": "content_workflow",
                "requires_human_approval": True,
                "trace_steps": steps,
            }

        if workflow == "petition_assistant":
            from app.ai.workflows.petition_assistant import PetitionAssistantGraph

            sub = PetitionAssistantGraph(
                session_factory=self.session_factory,
                provider_service=self.provider_service,
            )
            out = sub.start_draft(user_id=user_id, topic=query, execution_id=exec_id)
            steps.extend(out.get("trace_steps", []))
            return {
                "status": "completed",
                "response_text": out.get("draft_en", ""),
                "citations": out.get("legal_refs", []),
                "provider_used": out.get("provider_used", "none"),
                "model_used": "petition_workflow",
                "requires_human_approval": True,
                "trace_steps": steps,
            }

        # Fallback / news_monitor prompt dispatch
        try:
            system_instruction = (
                "You are the bilingual (English/Hindi) AI Foundation Orchestrator for the Reserved Category Janta Party "
                "(EWS, OBC, SC, ST) UPPSC Merit Migration & Reservation Transparency Platform. "
                "Follow strict legal responsibility: never fabricate case numbers, government orders, or statistics; "
                "never present interim or disputed appellate matters as final binding judgments."
            )
            llm_res = self.provider_service.invoke_chat(
                [
                    SystemMessage(content=system_instruction),
                    HumanMessage(content=f"[Language: {lang}] [Workflow: {workflow}] {query}"),
                ],
                tier="chat",
            )
            steps.append(f"provider_completed:{llm_res.provider}")
            return {
                "status": "completed",
                "response_text": llm_res.content,
                "citations": [],
                "provider_used": llm_res.provider,
                "model_used": llm_res.model,
                "prompt_tokens": llm_res.prompt_tokens,
                "completion_tokens": llm_res.completion_tokens,
                "estimated_cost_usd": llm_res.estimated_cost_usd,
                "trace_steps": steps,
            }
        except ProviderNotConfiguredError as exc:
            steps.append("provider_unconfigured")
            msg = (
                f"LangGraph AIOrchestrator routed your request to '{workflow}' (language={lang}), "
                f"but no LLM provider API key is configured yet ({exc}). "
                "Configure GEMINI_API_KEY or OPENAI_API_KEY in .env to enable live model responses."
                if lang == "en"
                else f"LangGraph AIOrchestrator ने आपका अनुरोध '{workflow}' (भाषा={lang}) पर रूट किया, "
                "परंतु अभी कोई LLM प्रदाता API कुंजी कॉन्फ़िगर नहीं है। लाइव उत्तरों के लिए .env में GEMINI_API_KEY या OPENAI_API_KEY सेट करें।"
            )
            return {
                "status": "provider_unconfigured",
                "response_text": msg,
                "citations": [],
                "provider_used": "none",
                "model_used": "none",
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "estimated_cost_usd": 0.0,
                "trace_steps": steps,
            }
        except ProviderError as exc:
            steps.append("provider_failed")
            return {
                "status": "failed",
                "response_text": f"AI model provider call failed safely without fabrication: {exc}",
                "citations": [],
                "provider_used": "error",
                "model_used": "error",
                "trace_steps": steps,
            }

    def run(
        self,
        db: Session,
        *,
        query: str,
        user_id: Optional[int],
        user_role: str,
        thread_id: Optional[str] = None,
        requested_module: Optional[str] = None,
        response_mode: str = "direct",
        session_key: str = "",
    ) -> Dict[str, Any]:
        exec_id = f"exec-{uuid.uuid4().hex[:16]}"
        resolved_thread = thread_id or f"thr-{uuid.uuid4().hex[:16]}"
        start = time.perf_counter()

        initial_state: OrchestratorState = {
            "request_id": exec_id,
            "thread_id": resolved_thread,
            "user_id": user_id,
            "user_role": user_role,
            "requested_module": requested_module,
            "response_mode": response_mode,
            "raw_query": query,
            "trace_steps": [],
        }

        result: OrchestratorState = self.graph.invoke(
            initial_state,
            config={"configurable": {"thread_id": resolved_thread}},
        )
        latency_ms = int((time.perf_counter() - start) * 1000)

        workflow_name = result.get("target_workflow", "orchestrator")
        status = result.get("status", "completed")

        # Persist conversation & message history for authenticated threads
        conv = db.query(AIConversation).filter(AIConversation.thread_id == resolved_thread).first()
        if not conv:
            conv = AIConversation(
                thread_id=resolved_thread,
                user_id=user_id,
                session_key=session_key,
                title=sanitize_ai_input(query, max_length=120) or "AI Query",
                language=result.get("language", "en"),
                active_module=workflow_name,
            )
            db.add(conv)
            db.flush()
        if result.get("sanitized_query"):
            db.add(
                AIMessage(
                    conversation_id=conv.id,
                    role="user",
                    content=result["sanitized_query"],
                    intent=result.get("intent", ""),
                )
            )
        db.add(
            AIMessage(
                conversation_id=conv.id,
                role="assistant",
                content=result.get("response_text", ""),
                intent=result.get("intent", ""),
                citations=result.get("citations", []),
                metadata_json={"execution_id": exec_id, "status": status},
            )
        )

        persist_workflow_execution(
            db,
            execution_id=exec_id,
            thread_id=resolved_thread,
            workflow_name=workflow_name,
            user_id=user_id,
            status=status,
            input_summary=result.get("sanitized_query", query),
            output_summary=result.get("response_text", ""),
            error_message=result.get("rejection_reason", "") if status == "rejected" else "",
            latency_ms=latency_ms,
            provider_used=result.get("provider_used", ""),
            model_used=result.get("model_used", ""),
            prompt_tokens=result.get("prompt_tokens", 0),
            completion_tokens=result.get("completion_tokens", 0),
            estimated_cost_usd=result.get("estimated_cost_usd", 0.0),
            trace_steps=result.get("trace_steps", []),
        )

        return {
            "execution_id": exec_id,
            "thread_id": resolved_thread,
            "workflow": workflow_name,
            "intent": result.get("intent", ""),
            "language": result.get("language", "en"),
            "status": status,
            "response_mode": result.get("response_mode", response_mode),
            "offer_simple_explanation": bool(result.get("offer_simple_explanation", False)),
            "requires_human_approval": bool(result.get("requires_human_approval", False)),
            "response": result.get("response_text", ""),
            "citations": result.get("citations", []),
            "trace_steps": result.get("trace_steps", []),
            "latency_ms": latency_ms,
            "provider_used": result.get("provider_used", ""),
            "model_used": result.get("model_used", ""),
        }

    def stream_events(
        self,
        db: Session,
        *,
        query: str,
        user_id: Optional[int],
        user_role: str,
        thread_id: Optional[str] = None,
        requested_module: Optional[str] = None,
        response_mode: str = "direct",
    ) -> Iterator[Dict[str, Any]]:
        yield {"event": "status", "stage": "orchestrating"}
        res = self.run(
            db,
            query=query,
            user_id=user_id,
            user_role=user_role,
            thread_id=thread_id,
            requested_module=requested_module,
            response_mode=response_mode,
        )
        yield {"event": "routing", "workflow": res["workflow"], "language": res["language"]}
        yield {"event": "final", "data": res}
