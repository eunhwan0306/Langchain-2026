import os
from pathlib import Path
from typing import List, Tuple
from langchain_core.documents import Document
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter


def parse_filename_metadata(filepath: str) -> dict:
    filename = Path(filepath).stem
    parts = filename.split("_")
    ticker = parts[0].upper() if len(parts) >= 1 else "UNKNOWN"
    year = parts[1] if len(parts) >= 2 else "UNKNOWN"
    quarter = parts[2].upper() if len(parts) >= 3 else "UNKNOWN"
    doc_type = "_".join(parts[3:]) if len(parts) >= 4 else "general"
    return {
        "source": os.path.basename(filepath),
        "ticker": ticker,
        "year": year,
        "quarter": f"{year}_{quarter}" if year != "UNKNOWN" else quarter,
        "doc_type": doc_type,
    }


def load_and_split_file(
    filepath: str, chunk_size: int = 1000, chunk_overlap: int = 200
) -> Tuple[List[Document], int]:
    ext = Path(filepath).suffix.lower()
    if ext == ".pdf":
        loader = PyPDFLoader(filepath)
    elif ext in [".md", ".txt"]:
        loader = TextLoader(filepath, encoding="utf-8")
    else:
        raise ValueError(f"Unsupported file format: {ext}")

    raw_docs = loader.load()
    base_meta = parse_filename_metadata(filepath)

    for doc in raw_docs:
        doc.metadata.update(base_meta)
        if "page" not in doc.metadata:
            doc.metadata["page"] = 1

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    chunks = splitter.split_documents(raw_docs)
    for idx, c in enumerate(chunks):
        c.metadata["chunk_id"] = idx
    return chunks, len(raw_docs)


def load_directory(
    data_dir: str = "data", chunk_size: int = 1000, chunk_overlap: int = 200
) -> Tuple[List[Document], List[dict]]:
    all_chunks: List[Document] = []
    file_stats: List[dict] = []
    if not os.path.exists(data_dir):
        return all_chunks, file_stats

    for root, _, filenames in os.walk(data_dir):
        for fname in sorted(filenames):
            if fname.lower().endswith((".pdf", ".md", ".txt")):
                full_path = os.path.join(root, fname)
                try:
                    chunks, raw_doc_count = load_and_split_file(full_path, chunk_size, chunk_overlap)
                    all_chunks.extend(chunks)
                    file_stats.append({
                        "file": fname,
                        "documents": raw_doc_count,
                        "chunks": len(chunks),
                    })
                except Exception as e:
                    print(f"[Loader Error] {fname}: {e}")
    return all_chunks, file_stats
