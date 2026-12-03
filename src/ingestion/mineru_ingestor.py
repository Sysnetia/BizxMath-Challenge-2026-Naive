"""Compatibility imports for applications using the former PDF upload entry point."""
from .pdf_ingestor import ingest_pdf as ingest_pdf_with_mineru, validate_pdf_bytes

__all__ = ["ingest_pdf_with_mineru", "validate_pdf_bytes"]
