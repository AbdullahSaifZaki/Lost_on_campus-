"""The report graph ends at review. Only the authorized API can commit approval."""

from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from opentelemetry import trace

from backend.config import WorkflowSettings
from backend.schemas import (
    EditableRevision,
    ExtractionInput,
    ExtractionResult,
    Review,
    SavedDraft,
    ValidationResult,
)
from backend.workflow.components import Components, WorkflowNodes
from backend.workflow.review import make_review, merge_suggestions
from backend.workflow.state import (
    ExtractionUpdate,
    GraphInput,
    GraphOutput,
    GraphState,
    NormalizationUpdate,
    ValidationUpdate,
)

__all__ = ["ReportWorkflow", "WorkflowNodes", "build_graph"]

_tracer = trace.get_tracer(__name__)


def route_extraction(state: GraphState) -> Literal["normalize", "validate"]:
    return (
        "normalize" if isinstance(state["extraction"], ExtractionResult) else "validate"
    )


def build_graph(
    components: Components,
) -> CompiledStateGraph[GraphState, ExtractionInput, GraphInput, GraphOutput]:
    async def extract(
        state: GraphState, runtime: Runtime[ExtractionInput]
    ) -> ExtractionUpdate:
        return {"extraction": await components.extract(runtime.context)}

    async def normalize(state: GraphState) -> NormalizationUpdate:
        result = state["extraction"]
        if not isinstance(result, ExtractionResult):
            raise TypeError("Normalization requires successful extraction")
        return {"normalization": await components.normalize(result.attributes)}

    async def validate(state: GraphState) -> ValidationUpdate:
        editable = merge_suggestions(state["draft"], state.get("normalization"))
        return {"editable": editable, "validation": await components.validate(editable)}

    def review(state: GraphState) -> GraphOutput:
        return {
            "review": make_review(
                state["draft"],
                state["extraction"],
                state.get("normalization"),
                state["editable"],
                state["validation"],
            )
        }

    graph = StateGraph(
        GraphState,
        context_schema=ExtractionInput,
        input_schema=GraphInput,
        output_schema=GraphOutput,
    )
    graph.add_node("extract", extract)
    graph.add_node("normalize", normalize)
    graph.add_node("validate", validate)
    graph.add_node("review", review)
    graph.add_edge(START, "extract")
    graph.add_conditional_edges("extract", route_extraction)
    graph.add_edge("normalize", "validate")
    graph.add_edge("validate", "review")
    graph.add_edge("review", END)
    return graph.compile()


class ReportWorkflow:
    """Compile once at startup. Each invocation starts from an authorized snapshot."""

    def __init__(self, nodes: WorkflowNodes, settings: WorkflowSettings | None = None):
        self.settings = settings or WorkflowSettings()
        self._components = Components(nodes, self.settings)
        self._graph = build_graph(self._components)
        self.has_extractor = nodes.extract_item is not None

    async def ainvoke(
        self, draft: SavedDraft, *, evidence: ExtractionInput | None = None
    ) -> Review:
        saved = SavedDraft.model_validate(draft)
        permitted = (
            ExtractionInput()
            if evidence is None
            else ExtractionInput.model_validate(evidence)
        )
        # Never export drafts, images, model payloads or validation exceptions in traces.
        with (
            tracing_context(enabled=False),
            _tracer.start_as_current_span(
                "workflow.review", record_exception=False, set_status_on_exception=False
            ) as span,
        ):
            output = await self._graph.ainvoke(
                {"draft": saved},
                context=permitted,
                config={"recursion_limit": self.settings.recursion_limit},
            )
            review = Review.model_validate(output["review"])
            span.set_attribute(
                "workflow.outcome",
                review.processing_error.code if review.processing_error else "ok",
            )
            span.set_attribute("workflow.issue_count", len(review.issues))
            return review

    async def validate_report(self, editable: EditableRevision) -> ValidationResult:
        """Revalidate a saved human revision without calling extraction or normalization."""
        return await self._components.validate(
            EditableRevision.model_validate(editable)
        )

    async def manual_review(self, draft: SavedDraft) -> Review:
        saved = SavedDraft.model_validate(draft)
        validation = await self.validate_report(saved.editable)
        return make_review(saved, None, None, saved.editable, validation)
