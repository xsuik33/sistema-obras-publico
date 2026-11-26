-- =====================================================================
-- Incremento 2 · Datos que pide la carátula de la estimación (revisión del profesor, 2026-11-25).
-- 1) Contrato: RFC del contratista y número de fianza del anticipo.
-- 2) Tipos de estimación: Normal, Adicional o Extraordinaria (las «Ordinaria» existentes pasan a «Normal»).
-- Script INCREMENTAL: no borra datos y se puede ejecutar más de una vez.
-- =====================================================================
ALTER TABLE contratos ADD COLUMN IF NOT EXISTS contratista_rfc        VARCHAR(13);
ALTER TABLE contratos ADD COLUMN IF NOT EXISTS numero_fianza_anticipo VARCHAR(100);

ALTER TABLE estimaciones DROP CONSTRAINT IF EXISTS estimaciones_tipo_check;
ALTER TABLE estimaciones DROP CONSTRAINT IF EXISTS ck_estimaciones_tipo;
UPDATE estimaciones SET tipo = 'Normal' WHERE tipo = 'Ordinaria';
ALTER TABLE estimaciones ALTER COLUMN tipo SET DEFAULT 'Normal';
ALTER TABLE estimaciones ADD CONSTRAINT ck_estimaciones_tipo
  CHECK (tipo IN ('Normal', 'Adicional', 'Extraordinaria', 'Finiquito'));
