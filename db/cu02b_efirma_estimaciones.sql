-- =====================================================================
-- Incremento 2 · Aprobación de estimaciones sellada con la e.firma del sistema (Supervisor y Residente).
-- Cada validación aprobada guarda la cadena original de la estimación, el sello y el certificado.
-- Script INCREMENTAL: no borra datos y se puede ejecutar más de una vez.
-- =====================================================================
ALTER TABLE validaciones_estimaciones ADD COLUMN IF NOT EXISTS cadena_original    TEXT;
ALTER TABLE validaciones_estimaciones ADD COLUMN IF NOT EXISTS sello              TEXT;
ALTER TABLE validaciones_estimaciones ADD COLUMN IF NOT EXISTS certificado        TEXT;
ALTER TABLE validaciones_estimaciones ADD COLUMN IF NOT EXISTS certificado_numero VARCHAR(40);
ALTER TABLE validaciones_estimaciones ADD COLUMN IF NOT EXISTS firmante_nombre    VARCHAR(255);
