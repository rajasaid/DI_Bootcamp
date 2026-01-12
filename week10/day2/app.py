import os
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

# Your clean API
from agentic_rag import AgenticRAG, AgenticRAGConfig


def _set_langsmith_env():
    """
    Sets LangSmith tracing flags if LANGCHAIN_API_KEY exists.
    App requirement: set LANGCHAIN_TRACING_V2 and LANGCHAIN_ENDPOINT.
    """
    # Allow user to run without LangSmith
    if os.getenv("LANGCHAIN_API_KEY"):
        os.environ.setdefault("LANGCHAIN_TRACING_V2", "true")
        os.environ.setdefault("LANGCHAIN_ENDPOINT", "https://api.smith.langchain.com")


def _load_notebook_text(nb_path: Path) -> str:
    if not nb_path.exists():
        return f"[Not found] {nb_path}"
    try:
        return nb_path.read_text(encoding="utf-8", errors="replace")
    except Exception as e:
        return f"[Failed to read notebook] {nb_path}\nError: {e}"


def main() -> None:
    load_dotenv()
    _set_langsmith_env()

    st.set_page_config(page_title="Agentic RAG (Tool-Using) Demo", layout="wide")
    st.title("Agentic RAG Streamlit App + Tool-Using Agent")

    # Display key availability (do not print secrets)
    with st.sidebar:
        st.header("Environment")
        st.caption("Keys are read from .env (do not paste them here).")

        def present(name: str) -> str:
            return "✅" if os.getenv(name) else "❌"

        st.write(f"**GROQ_API_KEY**: {present('GROQ_API_KEY')}")
        st.write(f"**TAVILY_API_KEY**: {present('TAVILY_API_KEY')}")
        st.write(f"**GOOGLE_API_KEY**: {present('GOOGLE_API_KEY')} (optional)")
        st.write(f"**LANGCHAIN_API_KEY**: {present('LANGCHAIN_API_KEY')} (optional, tracing)")

        st.divider()
        st.write("**LangSmith flags**")
        st.write(f"LANGCHAIN_TRACING_V2 = `{os.getenv('LANGCHAIN_TRACING_V2', '')}`")
        st.write(f"LANGCHAIN_ENDPOINT = `{os.getenv('LANGCHAIN_ENDPOINT', '')}`")

        st.divider()
        st.subheader("RAG Settings")
        docs_dir = st.text_input("Docs directory", value="docs")
        index_dir = st.text_input("FAISS index directory", value=".faiss_index")
        top_k = st.slider("Retriever top_k", 2, 10, 4)

    # Load notebook as text (per requirement)
    nb_text = _load_notebook_text(Path("agentic_rag.ipynb"))
    with st.expander("Show agentic_rag.ipynb (loaded as text)"):
        st.code(nb_text, language="json")

    question = st.text_area("Ask a question", placeholder="e.g., Summarize the key ideas in our docs and provide sources.")
    submit = st.button("Submit", type="primary")

    if submit:
        if not os.getenv("GROQ_API_KEY"):
            st.error("Missing GROQ_API_KEY in .env")
            return
        if not os.getenv("TAVILY_API_KEY"):
            st.error("Missing TAVILY_API_KEY in .env")
            return

        cfg = AgenticRAGConfig(
            docs_dir=docs_dir,
            index_dir=index_dir,
            top_k=top_k,
        )

        rag = AgenticRAG(cfg)

        with st.spinner("Running agentic RAG..."):
            result = rag.answer(question)

        st.subheader("Answer")
        st.write(result["answer"])

        st.subheader("Sources")
        if result["sources"]:
            for s in result["sources"]:
                st.write(f"- [{s['source_id']}] {s.get('title','(no title)')} — {s.get('url','')}")
        else:
            st.write("No sources returned.")

        with st.expander("Debug / trace-friendly metadata"):
            st.json({k: v for k, v in result.items() if k not in ("answer",)})


if __name__ == "__main__":
    main()
