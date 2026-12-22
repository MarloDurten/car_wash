-- Прайс по классам машин и цены «от»: класс у услуги, минимальная цена, цена, вписанная в заказ.
ALTER TABLE public.services ALTER COLUMN name TYPE varchar(120);
ALTER TABLE public.services ADD COLUMN IF NOT EXISTS car_class smallint NULL;
ALTER TABLE public.services ADD COLUMN IF NOT EXISTS price_is_minimum boolean NOT NULL DEFAULT false;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_services_car_class') THEN
        ALTER TABLE public.services
            ADD CONSTRAINT chk_services_car_class CHECK (car_class IS NULL OR car_class BETWEEN 1 AND 5);
    END IF;
END $$;

-- Цена этой услуги в этом заказе, если в прайсе она «от». NULL — цена из прайса.
ALTER TABLE public.order_services ADD COLUMN IF NOT EXISTS unit_price numeric(12, 2) NULL;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_order_services_unit_price') THEN
        ALTER TABLE public.order_services
            ADD CONSTRAINT chk_order_services_unit_price CHECK (unit_price IS NULL OR unit_price >= 0);
    END IF;
END $$;

-- От какой суммы считать доли сотрудников при этой скидке: gross — от полной цены, net — от суммы после скидки.
ALTER TABLE public.discounts ADD COLUMN IF NOT EXISTS payroll_base varchar(10) NOT NULL DEFAULT 'gross';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_discounts_payroll_base') THEN
        ALTER TABLE public.discounts
            ADD CONSTRAINT chk_discounts_payroll_base CHECK (payroll_base IN ('gross', 'net'));
    END IF;
END $$;
