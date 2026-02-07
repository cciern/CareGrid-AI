from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List

from bs4 import BeautifulSoup
from docx import Document  # type: ignore
from pypdf import PdfReader


@dataclass
class ParsedDocument:
    path: str
    document_type: str
    text: str


class DocumentParser:
    SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".html", ".htm", ".txt", ".md"}

    def parse_paths(self, file_paths: Iterable[str]) -> List[ParsedDocument]:
        parsed: List[ParsedDocument] = []
        for file_path in file_paths:
            path = Path(file_path)
            if not path.exists():
                raise FileNotFoundError(f"Document not found: {file_path}")
            ext = path.suffix.lower()
            if ext not in self.SUPPORTED_EXTENSIONS:
                raise ValueError(f"Unsupported file type: {ext}")
            text = self._parse_single(path)
            parsed.append(
                ParsedDocument(path=str(path), document_type=ext.lstrip("."), text=text)
            )
        return parsed

    def _parse_single(self, path: Path) -> str:
        ext = path.suffix.lower()
        if ext == ".pdf":
            reader = PdfReader(str(path))
            pages = [page.extract_text() or "" for page in reader.pages]
            return "\n".join(pages)
        if ext == ".docx":
            doc = Document(str(path))
            return "\n".join(paragraph.text for paragraph in doc.paragraphs)
        if ext in {".html", ".htm"}:
            html = path.read_text(encoding="utf-8", errors="ignore")
            soup = BeautifulSoup(html, "html.parser")
            return soup.get_text("\n")
        return path.read_text(encoding="utf-8", errors="ignore")


class DocumentExtractionPreview:
    FACILITY_HINTS = ["hospital", "clinic", "health centre", "health center", "medical centre", "medical center"]
    CAPABILITY_HINTS = [
        "icu",
        "emergency",
        "oxygen",
        "c-section",
        "cesarean",
        "dialysis",
        "infectious",
        "trauma",
        "maternity",
        "surgery",
    ]

    def summarize(self, parsed_documents: List[ParsedDocument]) -> Dict[str, object]:
        entities: Dict[str, List[str]] = {
            "facilities": [],
            "ngos": [],
            "other_organizations": [],
        }
        capability_lines: List[str] = []
        rows = []

        for doc in parsed_documents:
            lines = [line.strip() for line in doc.text.splitlines() if line.strip()]
            for line in lines:
                lower = line.lower()
                if self._looks_like_facility(lower):
                    entities["facilities"].append(line)
                if "foundation" in lower or "ngo" in lower or "non-profit" in lower:
                    entities["ngos"].append(line)
                if any(keyword in lower for keyword in self.CAPABILITY_HINTS):
                    capability_lines.append(line)

            rows.append(
                {
                    "document": doc.path,
                    "document_type": doc.document_type,
                    "entities_detected": {
                        "facilities": len(entities["facilities"]),
                        "ngos": len(entities["ngos"]),
                    },
                    "capability_preview": capability_lines[:5],
                }
            )

        return {
            "documents": rows,
            "organization_extraction": {
                "facilities": self._dedupe(entities["facilities"])[:50],
                "ngos": self._dedupe(entities["ngos"])[:50],
                "other_organizations": self._dedupe(entities["other_organizations"])[:50],
            },
            "claims_preview": {
                "procedure": [line for line in self._dedupe(capability_lines) if self._contains_any(line, ["surgery", "c-section", "cesarean", "dialysis"])][:30],
                "equipment": [line for line in self._dedupe(capability_lines) if self._contains_any(line, ["oxygen", "scanner", "x-ray", "ct", "mri"])][:30],
                "capability": self._dedupe(capability_lines)[:30],
            },
        }

    def _looks_like_facility(self, line: str) -> bool:
        return any(keyword in line for keyword in self.FACILITY_HINTS)

    def _contains_any(self, value: str, terms: List[str]) -> bool:
        v = value.lower()
        return any(term in v for term in terms)

    def _dedupe(self, values: List[str]) -> List[str]:
        out: List[str] = []
        seen = set()
        for value in values:
            normalized = re.sub(r"\s+", " ", value.strip().lower())
            if not normalized or normalized in seen:
                continue
            seen.add(normalized)
            out.append(value)
        return out
