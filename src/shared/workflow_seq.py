# Todo:
# -> assemble strict fixed linear StateGraph matching Figure 3.2 of the thesis proposal
# -> chain START -> analyzer -> sql_agent -> doc_agent -> critic_synthesizer -> END
# -> keep zero conditional branches and zero backward edges between nodes

from langgraph.graph import END, START, StateGraph

from src.nodes.analyzer_node import analyzer_node
from src.nodes.critic_synthesizer_node import critic_synthesizer_node
from src.nodes.doc_node import doc_node
from src.nodes.sql_node import sql_node
from src.services.state import AgentState


# --- Graph Builder ------------------------------------------------------------

# Purpose : Build and compile the fixed linear sequential Agentic RAG workflow
# Input   : none
# Output  : compiled LangGraph runnable
# Why/Note: Every turn traverses one straight line; unneeded stages pass through as no-op
def build_sequential_workflow():
    """Compile the fixed one-way LangGraph StateGraph for ASMI Sequential."""
    graph = StateGraph(AgentState)

    graph.add_node("analyzer", analyzer_node)
    graph.add_node("sql_agent", sql_node)
    graph.add_node("doc_agent", doc_node)
    graph.add_node("critic_synthesizer", critic_synthesizer_node)

    graph.add_edge(START, "analyzer")
    graph.add_edge("analyzer", "sql_agent")
    graph.add_edge("sql_agent", "doc_agent")
    graph.add_edge("doc_agent", "critic_synthesizer")
    graph.add_edge("critic_synthesizer", END)

    return graph.compile()


# --- end of Graph Builder -----------------------------------------------------
