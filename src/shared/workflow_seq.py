# Todo:
# -> chain START -> analyzer -> sql_agent -> doc_agent -> critic_synthesizer -> END

from langgraph.graph import END, START, StateGraph

from src.nodes.analyzer_node import analyzer_node
from src.nodes.critic_synthesizer_node import critic_synthesizer_node
from src.nodes.doc_node import doc_node
from src.nodes.sql_node import sql_node
from src.services.state import AgentState


# --- Graph Builder ------------------------------------------------------------
def build_sequential_workflow():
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
