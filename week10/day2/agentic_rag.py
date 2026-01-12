from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv

from langchain_groq import ChatGroq
from langchain_tavily import TavilySearch

from langchain_community.document_loaders import DirectoryLoader, TextLoader
from langchain_community.vectorstores.faiss import FAISS
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings

from langchain_core.messages import HumanMessage


# ============================================================
# Configuration
# ============================================================

@dataclass(frozen=True)
class AgenticRAGConfig:
    docs_dir: str = "docs"
    index_dir: str = ".faiss_index"
    top_k: int = 4

    chunk_size: int = 900
    chunk_overlap: int = 150

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"

    llm_model: str = "llama-3.1-8b-instant"
    temperature: float = 0.2


# ============================================================
# Agentic RAG Implementation (NO langchain.agents)
# ============================================================

class AgenticRAG:
    def __init__(self, config: AgenticRAGConfig):
        load_dotenv()
        self.cfg = config

        # --- Validate environment ---
        if not os.getenv("GROQ_API_KEY"):
            raise RuntimeError("Missing GROQ_API_KEY in .env")
        if not os.getenv("TAVILY_API_KEY"):
            raise RuntimeError("Missing TAVILY_API_KEY in .env")

        # --- Initialize components ---
        self.llm = ChatGroq(
            model=self.cfg.llm_model,
            temperature=self.cfg.temperature,
        )

        self.web_search = TavilySearch(max_results=5)

        self.embeddings = HuggingFaceEmbeddings(
            model_name=self.cfg.embedding_model
        )

        self.vectorstore = self._load_or_build_vectorstore()

    # ============================================================
    # Vector Store
    # ============================================================

    def _load_or_build_vectorstore(self) -> FAISS:
        index_path = Path(self.cfg.index_dir)
        index_path.mkdir(parents=True, exist_ok=True)

        faiss_file = index_path / "index.faiss"
        pkl_file = index_path / "index.pkl"

        if faiss_file.exists() and pkl_file.exists():
            return FAISS.load_local(
                folder_path=str(index_path),
                embeddings=self.embeddings,
                allow_dangerous_deserialization=True,
            )

        documents = self._load_documents()

        if not documents:
            # Create an empty index to keep pipeline alive
            vs = FAISS.from_texts(
                ["(empty knowledge base)"],
                embedding=self.embeddings,
                metadatas=[{"source_id": "doc-0"}],
            )
            vs.save_local(str(index_path))
            return vs

        splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.cfg.chunk_size,
            chunk_overlap=self.cfg.chunk_overlap,
        )

        chunks = splitter.split_documents(documents)

        for i, chunk in enumerate(chunks, start=1):
            chunk.metadata["source_id"] = f"doc-{i}"

        vs = FAISS.from_documents(chunks, self.embeddings)
        vs.save_local(str(index_path))
        return vs

    def _load_documents(self):
        docs_dir = Path(self.cfg.docs_dir)
        if not docs_dir.exists():
            return []

        loader = DirectoryLoader(
            str(docs_dir),
            glob="**/*.*",
            loader_cls=TextLoader,
            loader_kwargs={"encoding": "utf-8", "autodetect_encoding": True},
            silent_errors=True,
        )

        try:
            return loader.load()
        except Exception:
            return []
        
    def _decide_tools(self, question: str) -> Dict[str, bool]:
        """
        Step 1: Reason about which tools are needed.
        """
        prompt = (
            "You are deciding how to answer a question.\n"
            "Should you use:\n"
            "- local_docs (internal knowledge base)\n"
            "- web_search (external search)\n\n"
            "Return JSON ONLY in this format:\n"
            '{ "use_local": true/false, "use_web": true/false }\n\n'
            f"Question: {question}"
        )

        response = self.llm.invoke([HumanMessage(content=prompt)])
        return json.loads(response.content)

    def _retrieve_local(self, question: str) -> List[Dict]:
        """
        Step 2: Retrieve from FAISS vector store.
        """
        docs = self.vectorstore.similarity_search(question, k=self.cfg.top_k)
        results = []

        for doc in docs:
            results.append({
                "source_id": doc.metadata.get("source_id", "doc-unknown"),
                "content": doc.page_content,
            })

        return results

    def _search_web(self, question: str) -> List[Dict]:
        """
        Step 3: Web search via Tavily.
        """
        res = self.web_search.invoke({"query": question})
        results = []

        for i, r in enumerate(res.get("results", []), start=1):
            results.append({
                "source_id": f"web-{i}",
                "content": r.get("content", ""),
                "url": r.get("url", ""),
            })

        return results

    def _synthesize(self, question: str, sources: List[Dict]) -> str:
        """
        Step 4: Final answer synthesis with citations.
        """
        context = "\n\n".join(
            f"[{s['source_id']}]\n{s['content']}"
            for s in sources
        )

        prompt = (
            "You are an Agentic RAG assistant.\n"
            "Answer the question using ONLY the sources below.\n"
            "Cite facts using [source_id].\n\n"
            f"SOURCES:\n{context}\n\n"
            f"QUESTION:\n{question}"
        )

        response = self.llm.invoke([HumanMessage(content=prompt)])
        return response.content

    # ============================================================
    # Public API
    # ============================================================

    def answer(self, question: str) -> Dict:
        start = time.time()
        question = question.strip()

        if not question:
            return {
                "answer": "Please provide a question.",
                "sources": [],
                "timing_s": 0.0,
            }

        decision = self._decide_tools(question)

        sources: List[Dict] = []

        if decision.get("use_local", True):
            sources.extend(self._retrieve_local(question))

        if decision.get("use_web", False):
            sources.extend(self._search_web(question))

        if not sources:
            return {
                "answer": "No relevant information found.",
                "sources": [],
                "timing_s": round(time.time() - start, 3),
            }

        answer = self._synthesize(question, sources)

        return {
            "answer": answer,
            "sources": sources,
            "timing_s": round(time.time() - start, 3),
        }
