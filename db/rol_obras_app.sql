-- Rol con el que se conecta la aplicación (sin permiso para crear tablas).
-- Correr en el SQL Editor de Supabase DESPUÉS de esquema_obras.sql y ANTES de los db/cu*.sql.
-- Cambia la contraseña antes de ejecutarlo; es la que va en DB_PASS de Render.

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'obras_app') THEN
    CREATE ROLE obras_app LOGIN PASSWORD 'CAMBIA_ESTA_CONTRASEÑA';
  END IF;
END $$;

GRANT USAGE ON SCHEMA public TO obras_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO obras_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO obras_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO obras_app;

-- Las tablas que cree después el usuario postgres (los cu*.sql y el migrate de Django)
-- quedan con los mismos permisos automáticamente.
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO obras_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
  GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO obras_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
  GRANT EXECUTE ON FUNCTIONS TO obras_app;
