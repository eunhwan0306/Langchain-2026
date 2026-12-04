import os
import re
import sys
import shutil
from pathlib import Path
from typing import List
from dotenv import load_dotenv
from langchain_ollama import OllamaEmbeddings
from langchain_community.vectorstores import FAISS
from sec_edgar_downloader import Downloader
from loaders import load_and_split_file, load_directory

load_dotenv()

VECTORSTORE_DIR = "vectorstore"
DATA_DIR = "data"
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")


def get_embeddings() -> OllamaEmbeddings:
    return OllamaEmbeddings(model=EMBED_MODEL, base_url=OLLAMA_BASE_URL)


def clean_sec_text(raw_text: str, max_chars: int = 120000) -> str:
    text = re.sub(r"<[^>]+>", " ", raw_text)
    text = re.sub(r"&[a-zA-Z0-9#]+;", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


def ingest_single_file(filepath: str, vectorstore_dir: str = VECTORSTORE_DIR) -> int:
    chunks, _ = load_and_split_file(filepath)
    if not chunks:
        return 0

    embeddings = get_embeddings()
    index_path = os.path.join(vectorstore_dir, "index.faiss")

    if os.path.exists(index_path):
        vs = FAISS.load_local(vectorstore_dir, embeddings, allow_dangerous_deserialization=True)
        vs.add_documents(chunks)
    else:
        vs = FAISS.from_documents(chunks, embeddings)

    vs.save_local(vectorstore_dir)
    return len(chunks)


def download_sec_10q(tickers: List[str], limit: int = 1):
    user_agent = os.getenv("SEC_USER_AGENT", "StudentProject student@example.com")
    parts = user_agent.split(" ", 1)
    company = parts[0]
    email = parts[1] if len(parts) > 1 else "student@example.com"

    dl_root = "sec_downloads"
    dl = Downloader(company, email, dl_root)
    os.makedirs(DATA_DIR, exist_ok=True)

    for ticker in tickers:
        ticker = ticker.upper()
        print(f"[SEC] Downloading {ticker} 10-Q filings...")
        dl.get("10-Q", ticker, limit=limit)

        filing_dir = Path(dl_root) / "sec-edgar-filings" / ticker / "10-Q"
        if not filing_dir.exists():
            continue

        for idx, sub in enumerate(sorted(filing_dir.iterdir(), reverse=True), start=1):
            txt_file = sub / "full-submission.txt"
            if txt_file.exists():
                raw = txt_file.read_text(encoding="utf-8", errors="ignore")
                cleaned = clean_sec_text(raw)
                dest_name = f"{ticker}_2026_Q{idx}_10Q.txt"
                dest_path = os.path.join(DATA_DIR, dest_name)
                with open(dest_path, "w", encoding="utf-8") as f:
                    f.write(cleaned)
                print(f"[SEC] Cleaned & Saved -> {dest_path} ({len(cleaned):,} chars)")

    if os.path.exists(dl_root):
        shutil.rmtree(dl_root)


def show_chunk_stats(data_dir: str = DATA_DIR):
    chunks, file_stats = load_directory(data_dir)
    print(f"입력 폴더: {data_dir}/")
    for st in file_stats:
        print(f" - {st['file']}: Document {st['documents']}개 -> 청크 {st['chunks']}개")

    if not chunks:
        print("분할된 청크가 없습니다. data/ 폴더에 문서를 넣어주세요.")
        return

    lengths = [len(c.page_content) for c in chunks]
    avg_len = sum(lengths) // len(lengths)
    max_len = max(lengths)
    print(f"출력 대상: {VECTORSTORE_DIR}/ (임베딩 모델: {EMBED_MODEL})")
    print(f"① 전체 분할 요약: 총 청크 {len(chunks)}개 | 평균 {avg_len}자 | 최대 {max_len}자")
    print("② 청크 샘플 및 metadata 확인:")
    sample_indices = [0, len(chunks) // 2, len(chunks) - 1]
    for idx in sorted(set(sample_indices)):
        c = chunks[idx]
        preview = c.page_content[:110].replace("\n", " ")
        print(f"  {c.metadata}")
        print(f"  내용: {preview}...")


def build_full_index(batch_size: int = 50):
    chunks, file_stats = load_directory(DATA_DIR)
    if not chunks:
        print("[Ingest] No documents found in data/ directory.")
        return

    for st in file_stats:
        print(f"[File] {st['file']} -> Document {st['documents']}개, 청크 {st['chunks']}개")

    print(f"[Ingest] Total chunks to embed: {len(chunks)}")
    embeddings = get_embeddings()
    vs = None

    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        if vs is None:
            vs = FAISS.from_documents(batch, embeddings)
        else:
            vs.add_documents(batch)
        print(f"[Ingest] Embedded {min(i + batch_size, len(chunks))}/{len(chunks)} chunks...")

    vs.save_local(VECTORSTORE_DIR)
    print(f"[Ingest] Built FAISS index successfully in '{VECTORSTORE_DIR}/'.")


if __name__ == "__main__":
    if "--show" in sys.argv:
        show_chunk_stats(DATA_DIR)
    else:
        if not os.path.exists(DATA_DIR) or not any(
            f.endswith((".pdf", ".md", ".txt")) for f in os.listdir(DATA_DIR)
        ):
            download_sec_10q(["AAPL", "MSFT"], limit=1)
        build_full_index()
