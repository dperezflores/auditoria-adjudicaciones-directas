"""Mensajes seguros para diagnosticar fallos de actualización Drive/Sheets.

No imprime tokens, respuestas crudas de la API, IDs privados ni datos
de documentos en la interfaz. El traceback completo solo va a los logs
del servidor Streamlit para investigación técnica.
"""
from __future__ import annotations

from services.drive_service import DriveConfigurationError, DriveConnectionError
from services.sync_engine import SchemaMismatch


class RefreshStageError(RuntimeError):
    """Fallo de sincronización identificado por etapa, con causa original."""

    def __init__(self, stage: str, cause: Exception):
        self.stage = stage
        self.cause_type = type(cause).__name__
        self.http_status = _http_status(cause)
        super().__init__(safe_refresh_message(stage, cause))


def _http_status(exc: Exception) -> int | None:
    """Google HttpError y otras respuestas HTTP con el atributo resp.status."""
    response = getattr(exc, "resp", None)
    value = getattr(response, "status", None)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def safe_refresh_message(stage: str, cause: Exception) -> str:
    """Interpretar el error, sin mostrar el cuerpo HTTP ni excepciones arbitrarias."""
    prefix = f"No se pudo completar la actualización durante {stage}. "
    if isinstance(cause, SchemaMismatch):
        return (
            prefix + str(cause)
            + " No edites ni elimines filas de la hoja maestra; revisa su estructura."
        )
    if isinstance(cause, (DriveConfigurationError, DriveConnectionError)):
        return prefix + str(cause)
    status = _http_status(cause)
    if status == 400:
        return (
            prefix + "Google rechazó la operación (HTTP 400). "
            "Revisa los rangos, límites y estructura de la hoja en los logs de Streamlit."
        )
    if status == 401:
        return (
            prefix + "Google rechazó las credenciales (HTTP 401). "
            "Revisa las credenciales de la cuenta de servicio en Secrets."
        )
    if status == 403:
        return (
            prefix + "Google rechazó la solicitud (HTTP 403). "
            "Puede deberse a permisos o límites de cuota; revisa los logs de Streamlit."
        )
    if status == 404:
        return (
            prefix + "Google no encontró o no autorizó el recurso (HTTP 404). "
            "Verifica el ID de carpeta/hoja y que la cuenta de servicio tenga acceso."
        )
    if status == 429:
        return (
            prefix + "Google alcanzó temporalmente un límite de solicitudes "
            "(HTTP 429). No vuelvas a lanzar análisis mientras persista el error."
        )
    if status in (500, 502, 503, 504):
        return (
            prefix + f"El servicio de Google devolvió un error temporal "
            f"(HTTP {status}). Consulta los logs si se repite."
        )
    if status is not None:
        return (
            prefix + f"Google devolvió HTTP {status}. "
            "Consulta los logs de Streamlit para identificar la causa."
        )
    return (
        prefix + f"Tipo de error: {type(cause).__name__}. "
        "Consulta los logs de Streamlit para conocer el detalle técnico. "
        "La última vista de expedientes se conserva en esta sesión."
    )
