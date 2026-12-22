-- Применить к существующей БД, если кластер Postgres создан до добавления колонок в docker/init/01_schema.sql
ALTER TABLE order_services ADD COLUMN IF NOT EXISTS line_subtotal numeric(12, 2) NULL;
ALTER TABLE payments ADD COLUMN IF NOT EXISTS is_voided boolean NOT NULL DEFAULT false;
