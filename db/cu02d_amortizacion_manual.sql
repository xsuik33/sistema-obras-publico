-- Incremento 2 · La amortización del anticipo se puede capturar en cada estimación.
-- amortizacion_manual = TRUE: el Superintendente capturó cuánto amortizar; FALSE: se usa el % de anticipo del contrato.
-- Idempotente: se puede correr varias veces.
ALTER TABLE estimaciones ADD COLUMN IF NOT EXISTS amortizacion_manual BOOLEAN NOT NULL DEFAULT FALSE;
