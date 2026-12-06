"""Hugging Face Space entry point for the Dredge Echo research demo."""

from __future__ import annotations

import os

import gradio as gr

from bridge.demo import present_result
from bridge.llm_adapter import LLMAdapter
from bridge.research_agent import ResearchAgent
from bridge.product_hunt import TOPICS, discover
from bridge.search_adapter import TavilySearchAdapter
from bridge.verification import NemotronVerifier

try:
    import spaces
except ImportError:  # Local and non-Space deployments do not need ZeroGPU.
    spaces = None


if spaces is not None:
    @spaces.GPU(duration=1)
    def _zero_gpu_capability_marker():
        """Declare free-tier compatibility; Dredge Echo never calls this function."""


def build_agent() -> ResearchAgent:
    architect_model = os.environ["NEBIUS_MODEL"]
    arbitration_model = os.environ.get("ARBITRATION_MODEL", "moonshotai/Kimi-K3")
    nemotron_model = os.environ["NVIDIA_MODEL"]
    architect = LLMAdapter(backend="nebius", model=architect_model, max_tokens=2048)
    nemotron = LLMAdapter(backend="nebius", model=nemotron_model, max_tokens=2048)
    kimi = LLMAdapter(backend="nebius", model=arbitration_model, max_tokens=2048)
    return ResearchAgent(
        search=TavilySearchAdapter(),
        llm=architect,
        verifier=NemotronVerifier(nemotron),
        repairer=architect,
        arbitrator=kimi,
        architect_model=architect_model,
        arbitrator_model=arbitration_model,
        nemotron_model=nemotron_model,
    )


def run_research(question: str):
    question = (question or "").strip()
    if not question:
        return "Ask a research question to begin.", "", "", "Waiting for a question.", "{}", "{}"
    if len(question) > 500:
        return "Please shorten the question to 500 characters or fewer.", "", "", "Input rejected.", "{}", "{}"

    try:
        result = build_agent().research(question)
        output = present_result(result)
        return (
            output.answer,
            output.route_summary,
            output.sources_markdown,
            output.evidence_status,
            output.verification_json,
            output.trace_json,
        )
    except KeyError:
        return "Demo configuration is incomplete.", "", "", "Unavailable.", "{}", "{}"
    except RuntimeError as exc:
        if "no sources" in str(exc).lower():
            return (
                "Insufficient evidence",
                "**Route:** Tavily retrieval stopped before model inference.",
                "No sources were retrieved.",
                "Evidence confidence: **LOW**",
                "{}",
                "{}",
            )
        return "The research pipeline is temporarily unavailable.", "", "", "Unavailable.", "{}", "{}"
    except Exception:  # noqa: BLE001
        return "The research pipeline is temporarily unavailable.", "", "", "Unavailable.", "{}", "{}"


def run_discovery(topic: str):
    try:
        leads = discover(topic)
        return leads, f"{len(leads)} public listings. These are leads, not verified claims."
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return [], "Product Hunt discovery is unavailable. The main research tool still works independently."


with gr.Blocks(title="Dredge Echo") as demo:
    gr.Markdown(
        "# Dredge Echo\n"
        "Current, verifiable research through Tavily retrieval, a fast GLM Architect, "
        "NVIDIA Nemotron citation checking, and Kimi escalation for disputed claims."
    )
    gr.HTML(
        '<div style="display:flex;align-items:center;flex-wrap:wrap;gap:.5rem .75rem">'
        '<a href="mailto:fi@dredgeoriongateway.com?subject=DREDGE%20Echo%20consultation" '
        'style="display:inline-flex;align-items:center;min-height:44px;'
        'padding:.4rem .85rem;border:1px solid var(--border-color-primary);'
        'border-radius:var(--radius-md);color:var(--body-text-color);'
        'background:var(--button-secondary-background-fill);'
        'font-weight:600;text-decoration:underline;text-underline-offset:.2em">'
        'Request a consultation</a>'
        '<span>Ask about using Echo for your team’s research workflow.</span></div>'
    )
    question = gr.Textbox(
        label="Research question",
        placeholder="Which current model is best suited to citation verification, and why?",
        lines=3,
        max_lines=6,
    )
    submit = gr.Button("Research", variant="primary")
    answer = gr.Markdown(label="Grounded answer")
    route_summary = gr.Markdown(label="Execution route")
    evidence_status = gr.Markdown(label="Evidence status")
    sources = gr.Markdown(label="Sources")
    with gr.Accordion("Citation-integrity assessment", open=False):
        verification = gr.Code(language="json", label="Nemotron verification")
    with gr.Accordion("Observability trace", open=False):
        trace = gr.Code(language="json", label="Pipeline trace")
    outputs = [answer, route_summary, sources, evidence_status, verification, trace]
    submit.click(run_research, inputs=question, outputs=outputs, concurrency_limit=2)
    question.submit(run_research, inputs=question, outputs=outputs, concurrency_limit=2)

    with gr.Accordion("Market Discovery · Product Hunt", open=False):
        gr.Markdown(
            "Find public product listings. Search topics are predefined; no research question, "
            "private documents, or account credentials are sent. A listing is not proof of traction."
        )
        discovery_topic = gr.Dropdown(choices=list(TOPICS), value=next(iter(TOPICS)), label="Public research topic")
        discovery_button = gr.Button("Find Product Hunt listings")
        discovery_status = gr.Markdown()
        discovery_results = gr.JSON(label="Public discovery leads")
        discovery_button.click(run_discovery, inputs=discovery_topic,
                               outputs=[discovery_results, discovery_status], concurrency_limit=1)


if __name__ == "__main__":
    demo.launch()
