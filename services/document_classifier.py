"""Codificación documental por nombre de archivo, sin verificar su contenido.

La política aprobada de AuditorIA exige nombres canónicos por expediente.
NO se lee el PDF/Excel para asignar un tipo ni se invoca Gemini.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePath
import re

PDF_MIME = "application/pdf"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

DOCUMENT_CODES = (
    "CONTRATO",
    "PUC",
    "CATALOGO",
    "DICTAMEN_AD",
    "NOTIFICACION_AD",
    "ORDEN_AD",
)
PDF_CODES = tuple(code for code in DOCUMENT_CODES if code != "CATALOGO")

# Variantes de nomenclatura del contrato según procedimiento:
# ADJ / DIR = nomenclaturas de adjudicación directa;
# LSI = licitación simplificada; LPU = licitación pública.
# La variante NO cambia el extractor ni determina por sí misma
# la modalidad legal: esta se obtiene del contenido contractual.
# Todas se envían como CONTRATO al mismo prompt y esquema contrato-v2.
CONTRACT_FILENAME_ALIASES = (
    "CNT_ADJ_CNT.PDF",
    "CNT_DIR_CNT.PDF",
    "CNT_LSI_CNT.PDF",
    "CNT_LPU_CNT.PDF",
)

# Los códigos están vinculados a la extensión real y al tipo MIME de Drive.
# Además de mayúsculas/minúsculas, se toleran espacios accidentales JUSTO
# antes de la extensión; los únicos nombres alternativos autorizados son los
# del contrato enumerados explícitamente arriba.
FILENAME_CODES: dict[tuple[str, str], str] = {
    **{(f"{code}.PDF", PDF_MIME): code for code in PDF_CODES},
    **{(alias, PDF_MIME): "CONTRATO" for alias in CONTRACT_FILENAME_ALIASES},
    ("CATALOGO.XLSX", XLSX_MIME): "CATALOGO",
}


@dataclass(frozen=True)
class Classification:
    code: str | None
    status: str
    detail: str
    confirmed: bool = False

    @property
    def label(self) -> str:
        return self.code or "POR_IDENTIFICAR"


def code_from_filename(name: str, mime_type: str) -> str | None:
    """Resolver el tipo EXCLUSIVAMENTE por nombre y MIME, sin leer el archivo.

    Ejemplo: 'PUC.pdf' y 'PUC .pdf' -> 'PUC'.
    'DICTAMEN TECNICO.pdf' -> None: no es el tipo DICTAMEN_AD.
    """
    basename = PurePath(name).name.strip().upper()
    # Google Drive puede contener "CONTRATO .pdf" o "PUC .pdf". Eliminar
    # únicamente blancos inmediatamente anteriores a la extensión conocida;
    # no reinterpretar palabras, sufijos, copias ni el tipo MIME declarado.
    basename = re.sub(r"\s+(?=\.(?:PDF|XLSX)$)", "", basename)
    return FILENAME_CODES.get((basename, mime_type))


def guess_from_name(name: str, mime_type: str) -> Classification:
    """Compatibilidad con la UI original, ahora con asignación automática.

    El campo 'confirmed' aquí significa *aceptado según nombre*, NO
    validado por contenido. Nunca debe presentarse como cotejo técnico.
    """
    code = code_from_filename(name, mime_type)
    if code:
        return Classification(
            code, "Asignado por nombre",
            "Código asignado por convención de nombre y formato; "
            "el contenido no fue verificado.",
            True,
        )
    return Classification(
        None, "Sin código",
        "El archivo no tiene un nombre estándar reconocido. "
        "Utiliza un código canónico o una variante de contrato autorizada.",
        False,
    )
