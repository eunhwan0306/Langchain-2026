import os
import asyncio
import requests
from typing import Dict, List
from dotenv import load_dotenv
from slack_bolt.async_app import AsyncApp
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler
from graph_builder import build_graph
from auto_ingest import ingest_single_file, download_sec_10q, build_full_index

load_dotenv()

SLACK_BOT_TOKEN = os.getenv("SLACK_BOT_TOKEN")
SLACK_APP_TOKEN = os.getenv("SLACK_APP_TOKEN")
DATA_DIR = "data"

app = AsyncApp(token=SLACK_BOT_TOKEN)
graph = build_graph()

# Store conversation history per Slack thread_ts
THREAD_HISTORY: Dict[str, List[str]] = {}


@app.event("app_mention")
async def handle_mention(event, say):
    text = event.get("text", "")
    clean_q = " ".join(word for word in text.split() if not word.startswith("<@")).strip()
    thread_ts = event.get("thread_ts") or event.get("ts")

    if not clean_q:
        await say(text="질문을 입력해주세요. (예: `@봇 AAPL 최근 분기 주요 사업 부문 알려줘`)", thread_ts=thread_ts)
        return

    if clean_q.startswith("!수집"):
        parts = clean_q.split()
        tickers = [t.upper() for t in parts[1:]] if len(parts) > 1 else ["AAPL"]
        await say(text=f"⏳ `{', '.join(tickers)}`의 SEC 10-Q 공시 자동 수집 및 인덱싱을 시작합니다...", thread_ts=thread_ts)
        await asyncio.to_thread(download_sec_10q, tickers, 1)
        await asyncio.to_thread(build_full_index)
        await say(text=f"✅ `{', '.join(tickers)}` 공시 수집 및 벡터 DB 업데이트가 완료되었습니다!", thread_ts=thread_ts)
        return

    past_turns = THREAD_HISTORY.get(thread_ts, [])
    chat_history_str = "\n".join(past_turns[-6:]) if past_turns else "None"

    await say(text="🔍 분석 중입니다 (LangGraph + MCP 실행)...", thread_ts=thread_ts)

    try:
        config = {"configurable": {"thread_id": thread_ts}}
        result = await graph.ainvoke(
            {
                "question": clean_q,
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
        answer = result["final_answer"]

        past_turns.append(f"User: {clean_q}")
        past_turns.append(f"Assistant: {answer[:250]}")
        THREAD_HISTORY[thread_ts] = past_turns

        await say(text=answer, thread_ts=thread_ts)
    except Exception as e:
        await say(text=f"⚠️ 처리 중 오류가 발생했습니다: `{str(e)}`", thread_ts=thread_ts)


@app.event("file_shared")
async def handle_file_shared(event, client, say):
    file_id = event.get("file_id")
    channel_id = event.get("channel_id")
    if not file_id:
        return

    try:
        info = await client.files_info(file=file_id)
        file_obj = info["file"]
        filename = file_obj["name"]
        url = file_obj["url_private_download"]

        if not filename.lower().endswith((".pdf", ".md", ".txt")):
            return

        os.makedirs(DATA_DIR, exist_ok=True)
        save_path = os.path.join(DATA_DIR, filename)

        headers = {"Authorization": f"Bearer {SLACK_BOT_TOKEN}"}
        resp = await asyncio.to_thread(requests.get, url, headers=headers)
        with open(save_path, "wb") as f:
            f.write(resp.content)

        chunk_count = await asyncio.to_thread(ingest_single_file, save_path)
        await say(
            channel=channel_id,
            text=f"📄 *{filename}* 파일 업로드 감지 → 자동 분할 및 벡터 DB 학습 완료! (총 `{chunk_count}`개 청크 추가)",
        )
    except Exception as e:
        await say(channel=channel_id, text=f"⚠️ 파일 자동 인덱싱 실패: `{str(e)}`")


async def main():
    handler = AsyncSocketModeHandler(app, SLACK_APP_TOKEN)
    print("🚀 US Stock RAG + LangGraph + MCP Slack Bot is running...")
    await handler.start_async()


if __name__ == "__main__":
    asyncio.run(main())
