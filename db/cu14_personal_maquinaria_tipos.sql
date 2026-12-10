-- Incremento 3 · Catálogos de personal y maquinaria de la institución, su registro en los reportes diarios
-- y tipo de concepto (Normal, Adicional, Extraordinaria) para que cada estimación use solo conceptos de su mismo tipo.
-- Idempotente: se puede correr varias veces.

CREATE TABLE IF NOT EXISTS catalogo_personal (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    nombre VARCHAR(150) NOT NULL,
    categoria VARCHAR(100) NOT NULL,          -- puesto u oficio: residente de obra, albañil, fierrero…
    area VARCHAR(150),                        -- área o dependencia de la institución
    activo BOOLEAN NOT NULL DEFAULT TRUE,
    fecha_registro TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS catalogo_maquinaria (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    descripcion VARCHAR(150) NOT NULL,        -- revolvedora, retroexcavadora…
    numero_economico VARCHAR(50) UNIQUE,      -- identificador interno del equipo
    marca_modelo VARCHAR(150),
    activo BOOLEAN NOT NULL DEFAULT TRUE,
    fecha_registro TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS reportes_diarios_personal (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    reporte_diario_id UUID NOT NULL REFERENCES reportes_diarios(id) ON DELETE CASCADE,
    personal_id UUID NOT NULL REFERENCES catalogo_personal(id) ON DELETE RESTRICT,
    CONSTRAINT uq_reporte_personal UNIQUE (reporte_diario_id, personal_id)
);

CREATE TABLE IF NOT EXISTS reportes_diarios_maquinaria (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    reporte_diario_id UUID NOT NULL REFERENCES reportes_diarios(id) ON DELETE CASCADE,
    maquinaria_id UUID NOT NULL REFERENCES catalogo_maquinaria(id) ON DELETE RESTRICT,
    CONSTRAINT uq_reporte_maquinaria UNIQUE (reporte_diario_id, maquinaria_id)
);

ALTER TABLE catalogo_conceptos ADD COLUMN IF NOT EXISTS tipo VARCHAR(20) NOT NULL DEFAULT 'Normal';
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_conceptos_tipo') THEN
        ALTER TABLE catalogo_conceptos ADD CONSTRAINT ck_conceptos_tipo
            CHECK (tipo IN ('Normal', 'Adicional', 'Extraordinaria'));
    END IF;
END $$;

-- Seguridad en Supabase (solo si existe el rol de la aplicación)
DO $$
DECLARE t TEXT;
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'obras_app') THEN
    FOREACH t IN ARRAY ARRAY['catalogo_personal', 'catalogo_maquinaria', 'reportes_diarios_personal', 'reportes_diarios_maquinaria'] LOOP
      EXECUTE format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I TO obras_app', t);
      EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
      EXECUTE format('DROP POLICY IF EXISTS app_total ON %I', t);
      EXECUTE format('CREATE POLICY app_total ON %I FOR ALL TO obras_app USING (true) WITH CHECK (true)', t);
    END LOOP;
  END IF;
END $$;
