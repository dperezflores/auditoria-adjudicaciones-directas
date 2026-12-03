# Contratos con nomenclatura CNT_DIR_CNT / CNT_LSI_CNT / CNT_LPU_CNT

AuditorIA reconoce los siguientes nombres de PDF como **CONTRATO**:

- `CONTRATO.pdf` (nombre canónico)
- `CNT_DIR_CNT.pdf` (nomenclatura de adjudicación directa)
- `CNT_LSI_CNT.pdf` (licitación simplificada)
- `CNT_LPU_CNT.pdf` (licitación pública)

Las variantes se identifican por su **nombre exacto y MIME de PDF**,
sin consultar el contenido antes del análisis. Las mayúsculas/minúsculas
y espacios inmediatamente antes de `.pdf` no afectan el reconocimiento.

**Todos usan exactamente el mismo flujo**:
`ui/expedientes.py` identifica `code == "CONTRATO"`, despacha a
`extract_or_reuse_v2`, que utiliza el prompt existente
`services/contract_prompt.py` y almacena en el esquema `contrato-v2`.
No se crean plantillas por procedimiento: la modalidad de adjudicación
se obtiene del **texto del contrato**, no del nombre del archivo.

Aplica a análisis individual, de varios archivos, de carpeta completa y
multicarpeta. Cuando varios PDFs del mismo expediente tienen nombres
reconocidos como `CONTRATO`, el análisis multicarpeta marca esa elección
como ambigua y requiere seleccionar el documento explícitamente.

## Pasos en la aplicación

1. Sin renombrar el PDF en Drive, entra a **Expedientes**.
2. Pulsa **Actualizar Google Drive** para recalcular la clasificación de
   los documentos existentes en Google Sheets. Solo sincroniza metadatos:
   **no llama a Gemini y no borra extracciones previas**.
3. Selecciona la obra y `CNT_DIR_CNT.pdf`, `CNT_LSI_CNT.pdf` o `CNT_LPU_CNT.pdf`.
   En la tabla debe mostrarse **Tipo documental: CONTRATO** y
   **Extractor: contrato-v2**.
4. Pulsa **Analizar** únicamente si no hay extracción especializada
   completa previamente guardada para ese documento.
5. Revisa la extracción en **Resultados** y las pruebas correspondientes.

No se cambia el prompt, ni la clave de la extracción o el esquema
actuales. Se conserva el historial de Google Sheets y la identidad
por `obra_id` y `documento_id`.

La política de nombres sigue siendo estricta: `CNT_ADJ_CNT.pdf` no se reconoce porque fue una nomenclatura introducida por error; la variante correcta es `CNT_DIR_CNT.pdf`. Los resultados guardados permanecen en Sheets, pero hay que usar el nombre correcto en Drive para nuevos análisis.

En particular, archivos tales como
`CNT_LSI_CNT (1).pdf` y `CNT_LPU_CNT_BORRADOR.pdf` no se consideran
automáticamente `CONTRATO`.
