"""Retrieval over course files. Every chunk keeps its source and page / slide / section."""
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from rank_bm25 import BM25Plus

STOP = set("a an and are as at be by for from how in is it of on or that the this to was what when "
           "which why with does do explain describe about notes quiz".split())
SUPPORTED = {".pdf", ".docx", ".pptx", ".txt", ".md"}


@dataclass
class Chunk:
    id: str
    source: str
    location: str
    text: str

    def cite(self) -> str:
        return f"{self.source}, {self.location}"


def tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP:
            continue
        # very light stemming so "stomata"/"stomatal", "reactions"/"reaction" match
        for suffix in ("ing", "al", "es", "s"):
            if len(w) > len(suffix) + 3 and w.endswith(suffix):
                w = w[: -len(suffix)]
                break
        out.append(w)
    return out


def _sections(path: Path):
    """Yield (location, text) pairs."""
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        for i, page in enumerate(PdfReader(path).pages, 1):
            yield f"page {i}", page.extract_text() or ""
    elif ext == ".pptx":
        from pptx import Presentation
        for i, slide in enumerate(Presentation(path).slides, 1):
            yield f"slide {i}", "\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
    else:
        if ext == ".docx":
            from docx import Document
            lines = [("# " + p.text) if p.style.name.startswith("Heading") else p.text
                     for p in Document(path).paragraphs]
        else:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        title, buf = "Introduction", []
        for line in lines:
            m = re.match(r"^#{1,6}\s+(.*)", line)
            if m:
                if "".join(buf).strip():
                    yield f"section '{title}'", "\n".join(buf)
                title, buf = m.group(1).strip(), []
            else:
                buf.append(line)
        if "".join(buf).strip():
            yield f"section '{title}'", "\n".join(buf)


def load_chunks(folder: Path, max_words: int = 160, overlap: int = 30) -> list[Chunk]:
    chunks = []
    for path in sorted(folder.glob("*")):
        if path.suffix.lower() not in SUPPORTED:
            continue
        for location, text in _sections(path):
            words = text.split()
            for start in range(0, len(words), max_words - overlap):
                piece = " ".join(words[start:start + max_words])
                chunks.append(Chunk(f"C{len(chunks) + 1}", path.name, location, piece))
                if start + max_words >= len(words):
                    break
    return chunks


def retrieve(folder: Path, query: str, k: int = 6) -> tuple[list[dict], float]:
    """Return the top-k passages and the fraction of query terms they cover."""
    chunks = load_chunks(folder)
    q = tokens(query)
    if not chunks or not q:
        return [], 0.0
    docs = [tokens(c.location + " " + c.text) for c in chunks]
    scores = BM25Plus(docs).get_scores(q)
    ranked = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)
    hits = [i for i in ranked if set(q) & set(docs[i])][:k]
    found = set().union(*(set(docs[i]) for i in hits)) if hits else set()
    coverage = len(set(q) & found) / len(set(q))
    return [asdict(chunks[i]) for i in hits], coverage
