import os
import sys
import asyncio
from typing import TypedDict, Literal, List
from dotenv import load_dotenv
from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser
from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.prebuilt import create_react_agent

load_dotenv()

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
LLM_MODEL = os.getenv("LLM_MODEL", "llama3.2:3b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
VECTORSTORE_DIR = "vectorstore"


class AgentState(TypedDict):
    question: str
    chat_history: str
    route: Literal["rag", "mcp", "both", "chat"]
    rag_context: str
    citations: List[str]
    mcp_tools_used: List[str]
    mcp_output: str
    final_answer: str


def get_llm() -> ChatOllama:
    return ChatOllama(model=LLM_MODEL, base_url=OLLAMA_BASE_URL, temperature=0.1)


def supervisor_node(state: AgentState) -> dict:
    llm = get_llm()
    prompt = ChatPromptTemplate.from_messages([
        ("system", (
            "You are a routing supervisor for a US stock financial assistant.\n"
            "Analyze the user's question (considering chat history for follow-ups like '그럼 그거는?') and classify into ONE category:\n"
            "- 'rag': Questions about historical earnings calls, 10-Q filings, FOMC minutes, company risks, or uploaded documents.\n"
            "- 'mcp': Questions about current/live stock prices, real-time USD/KRW exchange rates, or latest breaking news.\n"
            "- 'both': Questions requiring BOTH historical filing analysis and current stock price/news.\n"
            "- 'chat': Simple greetings or general small talk that need neither document search nor tools.\n"
            "Respond ONLY with one word: rag, mcp, both, or chat."
        )),
        ("human", "Chat History:\n{chat_history}\n\nCurrent Question: {question}")
    ])
    chain = prompt | llm | StrOutputParser()
    decision = chain.invoke({
        "chat_history": state.get("chat_history", "None"),
        "question": state["question"],
    }).strip().lower()

    if "both" in decision:
        route = "both"
    elif "mcp" in decision:
        route = "mcp"
    elif "chat" in decision:
        route = "chat"
    else:
        route = "rag"

    print(f"[Supervisor] 경로 분류 -> {route}")
    return {"route": route, "citations": [], "mcp_tools_used": [], "rag_context": "", "mcp_output": ""}


def rag_node(state: AgentState) -> dict:
    index_path = os.path.join(VECTORSTORE_DIR, "index.faiss")
    if not os.path.exists(index_path):
        print("[RAG] 벡터 인덱스가 존재하지 않습니다.")
        return {"rag_context": "No indexed documents found in vectorstore.", "citations": []}

    # Expand follow-up query using chat history if needed
    search_query = state["question"]
    if state.get("chat_history") and len(search_query) < 25:
        llm = get_llm()
        rewrite_prompt = ChatPromptTemplate.from_messages([
            ("system", "Rewrite the follow-up question into a standalone search query using the chat history. Output only the rewritten query."),
            ("human", "History:\n{chat_history}\nFollow-up: {question}")
        ])
        search_query = (rewrite_prompt | llm | StrOutputParser()).invoke({
            "chat_history": state["chat_history"],
            "question": state["question"],
        }).strip()

    embeddings = OllamaEmbeddings(model=EMBED_MODEL, base_url=OLLAMA_BASE_URL)
    vs = FAISS.load_local(VECTORSTORE_DIR, embeddings, allow_dangerous_deserialization=True)
    retriever = vs.as_retriever(search_type="mmr", search_kwargs={"k": 4, "fetch_k": 12})
    docs = retriever.invoke(search_query)

    formatted = []
    citations = []
    for d in docs:
        meta = d.metadata
        cite_str = f"{meta.get('source', 'doc')} (ticker={meta.get('ticker', '')}, quarter={meta.get('quarter', '')}, p.{meta.get('page', 1)}, chunk={meta.get('chunk_id', 0)})"
        if cite_str not in citations:
            citations.append(cite_str)
        formatted.append(f"[{cite_str}]\n{d.page_content}")

    print(f"[RAG] 검색 완료 -> {len(docs)}개 청크 추출 | 출처: {citations}")
    return {"rag_context": "\n\n---\n\n".join(formatted), "citations": citations}


async def mcp_node(state: AgentState) -> dict:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["finance_mcp_server.py"],
    )
    tools_called: List[str] = []
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await load_mcp_tools(session)
            llm = get_llm()
            agent = create_react_agent(llm, tools)
            result = await agent.ainvoke({"messages": [("user", state["question"])]})

            for msg in result["messages"]:
                if hasattr(msg, "tool_calls") and msg.tool_calls:
                    for tc in msg.tool_calls:
                        tools_called.append(f"{tc['name']}({tc['args']})")

            last_msg = result["messages"][-1].content
            print(f"[MCP 도구] 호출 내역 -> {tools_called if tools_called else '도구 미호출'}")
            return {"mcp_output": last_msg, "mcp_tools_used": tools_called}


def synthesize_node(state: AgentState) -> dict:
    llm = get_llm()
    prompt = ChatPromptTemplate.from_messages([
        ("system", (
            "You are a concise, accurate financial research assistant responding in Korean.\n"
            "Rules:\n"
            "1. Use ONLY the provided [RAG Document Context] and/or [Real-time MCP Tool Data] to answer.\n"
            "2. If the user asks about information NOT present in the provided documents or tool data, explicitly state: '제공된 자료에서 해당 내용을 찾지 못했습니다.' and do NOT hallucinate.\n"
            "3. Consider [Chat History] when answering follow-up questions.\n"
            "4. Do not give personal buy/sell investment advice."
        )),
        ("human", (
            "[Chat History]\n{chat_history}\n\n"
            "Question: {question}\n\n"
            "[RAG Document Context]\n{rag_context}\n\n"
            "[Real-time MCP Tool Data]\n{mcp_output}"
        ))
    ])
    chain = prompt | llm | StrOutputParser()
    body = chain.invoke({
        "chat_history": state.get("chat_history", "None"),
        "question": state["question"],
        "rag_context": state.get("rag_context") or "N/A",
        "mcp_output": state.get("mcp_output") or "N/A",
    }).strip()

    citations = state.get("citations", [])
    mcp_tools = state.get("mcp_tools_used", [])

    footer_lines = []
    if citations and "찾지 못했습니다" not in body:
        footer_lines.append("📌 *근거 (RAG 출처):*")
        for c in citations:
            footer_lines.append(f"  • `{c}`")
    if mcp_tools:
        footer_lines.append(f"🛠️ *호출된 MCP 도구:* `{', '.join(mcp_tools)}`")

    final_text = body
    if footer_lines:
        final_text += "\n\n" + "\n".join(footer_lines)

    return {"final_answer": final_text}


def route_after_supervisor(state: AgentState) -> str:
    return state["route"]


def route_after_rag(state: AgentState) -> str:
    if state["route"] == "both":
        return "mcp"
    return "synthesize"


def build_graph():
    workflow = StateGraph(AgentState)
    workflow.add_node("supervisor", supervisor_node)
    workflow.add_node("rag", rag_node)
    workflow.add_node("mcp", mcp_node)
    workflow.add_node("synthesize", synthesize_node)

    workflow.set_entry_point("supervisor")
    workflow.add_conditional_edges(
        "supervisor",
        route_after_supervisor,
        {
            "rag": "rag",
            "mcp": "mcp",
            "both": "rag",
            "chat": "synthesize",
        },
    )
    workflow.add_conditional_edges(
        "rag",
        route_after_rag,
        {
            "mcp": "mcp",
            "synthesize": "synthesize",
        },
    )
    workflow.add_edge("mcp", "synthesize")
    workflow.add_edge("synthesize", END)

    memory = MemorySaver()
    return workflow.compile(checkpointer=memory)


async def terminal_cli():
    graph = build_graph()
    print("=== US Stock RAG + LangGraph + MCP 터미널 실행 모드 (종료: exit) ===")
    history_log: List[str] = []
    config = {"configurable": {"thread_id": "terminal-session-1"}}

    while True:
        try:
            q = input("\n질문 입력 > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q or q.lower() in ["exit", "quit"]:
            break

        chat_history_str = "\n".join(history_log[-6:]) if history_log else "None"
        res = await graph.ainvoke(
            {
                "question": q,
                "chat_history": chat_history_str,
                "route": "rag",
                "rag_context": "",
                "citations": [],
                "mcp_tools_used": [],
                "mcp_output": "",
                "final_answer": "",
            },
            config=config,
        )
        print("\n[최종 답변]")
        print(res["final_answer"])
        history_log.append(f"User: {q}")
        history_log.append(f"Assistant: {res['final_answer'][:200]}")


if __name__ == "__main__":
    asyncio.run(terminal_cli())
