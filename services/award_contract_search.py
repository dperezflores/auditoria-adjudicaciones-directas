"""Búsqueda textual de contratos en la prueba AD-06, sin efectos laterales.

Combina la denominación del expediente, contrato, contratista, RFC y
campos normalizados/corregidos. Solo afecta la vista de la prueba.
"""
from __future__ import annotations

from typing import Sequence
import unicodedata

from services.contract_normalization import normalized_values
from services.contract_portfolio import ContractRecord


def _fold(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    return "".join(c for c in text if not unicodedata.combining(c))


def search_award_contracts(
    records: Sequence[ContractRecord], query: str,
) -> tuple[ContractRecord, ...]:
    """Coincidencia de todos los términos, sin distinguir mayúsculas o acentos."""
    words = tuple(_fold(word) for word in query.split() if word.strip())
    if not words:
        return tuple(records)
    matches: list[ContractRecord] = []
    for record in records:
        values, _ = normalized_values(record)
        raw = record.full_values or {}
        # En contratos v2, los campos heredados de v1 pueden ser antiguos
        # o contradictorios: buscar solo en la versión vigente/corregida.
        legacy = record.values if not record.full_values else {}
        haystack = _fold(" ".join(str(part or "") for part in (
            record.nombre_carpeta,
            record.documento,
            record.signature_year,
            legacy.get("numero_contrato"),
            legacy.get("nombre_obra"),
            legacy.get("contratista"),
            values.get("numero_contrato"),
            values.get("contratista"),
            values.get("obra_servicio"),
            values.get("rfc"),
            raw.get("rfc"),
        )))
        if all(word in haystack for word in words):
            matches.append(record)
    return tuple(matches)
