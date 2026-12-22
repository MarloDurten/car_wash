-- Финансовые снимки и DB-инварианты для уже существующих баз.
-- NOT VALID сохраняет возможность обновления старых данных, но защищает все новые записи.

ALTER TABLE orders
    ADD COLUMN IF NOT EXISTS discount_amount_at_close numeric(12, 2) NULL,
    ADD COLUMN IF NOT EXISTS total_at_close numeric(12, 2) NULL;

ALTER TABLE order_services
    ADD COLUMN IF NOT EXISTS unit_price_at_close numeric(12, 2) NULL,
    ADD COLUMN IF NOT EXISTS service_name_at_close varchar(120) NOT NULL DEFAULT '';

-- Возвраты: отдельная строка с отрицательной суммой и ссылкой на исходную оплату.
ALTER TABLE payments
    ADD COLUMN IF NOT EXISTS is_refund boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS reverses_payment_id bigint NULL REFERENCES payments (id) ON DELETE RESTRICT;

CREATE UNIQUE INDEX IF NOT EXISTS ux_payments_one_refund ON payments (reverses_payment_id)
    WHERE reverses_payment_id IS NOT NULL AND NOT is_voided;

ALTER TABLE payments
    DROP CONSTRAINT IF EXISTS chk_payments_amount_positive;
ALTER TABLE payments
    DROP CONSTRAINT IF EXISTS chk_payments_amount_sign;
ALTER TABLE payments
    ADD CONSTRAINT chk_payments_amount_sign
    CHECK ((is_refund AND amount < 0) OR (NOT is_refund AND amount > 0)) NOT VALID;

ALTER TABLE order_services
    DROP CONSTRAINT IF EXISTS chk_order_services_quantity_positive;
ALTER TABLE order_services
    ADD CONSTRAINT chk_order_services_quantity_positive CHECK (quantity > 0) NOT VALID;

ALTER TABLE orders
    DROP CONSTRAINT IF EXISTS chk_orders_status;
ALTER TABLE orders
    ADD CONSTRAINT chk_orders_status
    CHECK (status IN ('pending', 'in_progress', 'ready_for_payment', 'closed', 'cancelled', 'refunded')) NOT VALID;
