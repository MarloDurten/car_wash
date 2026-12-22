-- Актуальная схема для Docker/PostgreSQL: docker/init/01_schema.sql
-- (bigint, Django-совместимые users, исправленный аудит для составных PK).

BEGIN;



CREATE TABLE IF NOT EXISTS public.audit_log
(
    id serial NOT NULL,
    table_name character varying(50) COLLATE pg_catalog."default",
    record_id integer,
    action character varying(10) COLLATE pg_catalog."default",
    old_values jsonb,
    new_values jsonb,
    changed_by integer,
    comment text COLLATE pg_catalog."default" NOT NULL,
    changed_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT audit_log_pkey PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS public.boxes
(
    id serial NOT NULL,
    name character varying(50) COLLATE pg_catalog."default" NOT NULL,
    CONSTRAINT boxes_pkey PRIMARY KEY (id),
    CONSTRAINT boxes_name_key UNIQUE (name)
);

CREATE TABLE IF NOT EXISTS public.cars
(
    id serial NOT NULL,
    owner_id integer,
    license_plate character varying(20) COLLATE pg_catalog."default" NOT NULL,
    model character varying(100) COLLATE pg_catalog."default",
    category character varying(50) COLLATE pg_catalog."default",
    CONSTRAINT cars_pkey PRIMARY KEY (id),
    CONSTRAINT cars_license_plate_key UNIQUE (license_plate)
);

CREATE TABLE IF NOT EXISTS public.clients
(
    id serial NOT NULL,
    full_name character varying(255) COLLATE pg_catalog."default" NOT NULL,
    phone character varying(20) COLLATE pg_catalog."default",
    client_type character varying(20) COLLATE pg_catalog."default" DEFAULT 'physical'::character varying,
    permanent_discount numeric(5, 2) DEFAULT 0,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT clients_pkey PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS public.discounts
(
    id serial NOT NULL,
    name_of_discount character varying(50) COLLATE pg_catalog."default",
    percentage numeric(5, 2),
    type_of_discount character varying(30) COLLATE pg_catalog."default",
    CONSTRAINT discounts_pkey PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS public.order_services
(
    order_id integer NOT NULL,
    service_id integer NOT NULL,
    quantity integer DEFAULT 1,
    line_subtotal numeric(12, 2),
    CONSTRAINT order_services_pkey PRIMARY KEY (order_id, service_id)
);

CREATE TABLE IF NOT EXISTS public.order_washers
(
    order_id integer NOT NULL,
    washer_id integer NOT NULL,
    CONSTRAINT order_washers_pkey PRIMARY KEY (order_id, washer_id)
);

CREATE TABLE IF NOT EXISTS public.orders
(
    id serial NOT NULL,
    client_id integer,
    car_id integer,
    box_id integer,
    manager_id integer,
    discount_id integer,
    status character varying(20) COLLATE pg_catalog."default" DEFAULT 'pending'::character varying,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    updated_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    comment text COLLATE pg_catalog."default",
    photo_urls jsonb DEFAULT '[]'::jsonb,
    CONSTRAINT orders_pkey PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS public.payments
(
    id serial NOT NULL,
    order_id integer,
    amount numeric(10, 2) NOT NULL,
    payment_type character varying(20) COLLATE pg_catalog."default",
    payment_method character varying(50) COLLATE pg_catalog."default",
    is_advance boolean DEFAULT false,
    is_voided boolean NOT NULL DEFAULT false,
    paid_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT payments_pkey PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS public.roles
(
    id serial NOT NULL,
    name character varying(50) COLLATE pg_catalog."default" NOT NULL,
    CONSTRAINT roles_pkey PRIMARY KEY (id),
    CONSTRAINT roles_name_key UNIQUE (name)
);

CREATE TABLE IF NOT EXISTS public.services
(
    id serial NOT NULL,
    name character varying(40) COLLATE pg_catalog."default" NOT NULL,
    type_of_service character varying(30) COLLATE pg_catalog."default" NOT NULL,
    price numeric(10, 2) NOT NULL,
    manager_cut numeric(5, 2) NOT NULL,
    washer_cut numeric(5, 2) NOT NULL,
    CONSTRAINT services_pkey PRIMARY KEY (id)
);

CREATE TABLE IF NOT EXISTS public.users
(
    id serial NOT NULL,
    username character varying(100) COLLATE pg_catalog."default" NOT NULL,
    role_id integer,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT users_pkey PRIMARY KEY (id),
    CONSTRAINT users_username_key UNIQUE (username)
);

ALTER TABLE IF EXISTS public.audit_log
    ADD CONSTRAINT audit_log_changed_by_fkey FOREIGN KEY (changed_by)
    REFERENCES public.users (id) MATCH SIMPLE
    ON UPDATE CASCADE
    ON DELETE NO ACTION;


ALTER TABLE IF EXISTS public.cars
    ADD CONSTRAINT cars_owner_id_fkey FOREIGN KEY (owner_id)
    REFERENCES public.clients (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS idx_cars_owner
    ON public.cars(owner_id);


ALTER TABLE IF EXISTS public.order_services
    ADD CONSTRAINT order_services_order_id_fkey FOREIGN KEY (order_id)
    REFERENCES public.orders (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE CASCADE;


ALTER TABLE IF EXISTS public.order_services
    ADD CONSTRAINT order_services_service_id_fkey FOREIGN KEY (service_id)
    REFERENCES public.services (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE RESTRICT;


ALTER TABLE IF EXISTS public.order_washers
    ADD CONSTRAINT order_washers_order_id_fkey FOREIGN KEY (order_id)
    REFERENCES public.orders (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE CASCADE;


ALTER TABLE IF EXISTS public.order_washers
    ADD CONSTRAINT order_washers_washer_id_fkey FOREIGN KEY (washer_id)
    REFERENCES public.users (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE RESTRICT;


ALTER TABLE IF EXISTS public.orders
    ADD CONSTRAINT orders_box_id_fkey FOREIGN KEY (box_id)
    REFERENCES public.boxes (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE SET NULL;


ALTER TABLE IF EXISTS public.orders
    ADD CONSTRAINT orders_car_id_fkey FOREIGN KEY (car_id)
    REFERENCES public.cars (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE SET NULL;


ALTER TABLE IF EXISTS public.orders
    ADD CONSTRAINT orders_client_id_fkey FOREIGN KEY (client_id)
    REFERENCES public.clients (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS idx_orders_client
    ON public.orders(client_id);


ALTER TABLE IF EXISTS public.orders
    ADD CONSTRAINT orders_discount_id_fkey FOREIGN KEY (discount_id)
    REFERENCES public.discounts (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE SET NULL;


ALTER TABLE IF EXISTS public.orders
    ADD CONSTRAINT orders_manager_id_fkey FOREIGN KEY (manager_id)
    REFERENCES public.users (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE SET NULL;


ALTER TABLE IF EXISTS public.payments
    ADD CONSTRAINT payments_order_id_fkey FOREIGN KEY (order_id)
    REFERENCES public.orders (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE CASCADE;
CREATE INDEX IF NOT EXISTS idx_payments_order
    ON public.payments(order_id);


ALTER TABLE IF EXISTS public.users
    ADD CONSTRAINT users_role_id_fkey FOREIGN KEY (role_id)
    REFERENCES public.roles (id) MATCH SIMPLE
    ON UPDATE NO ACTION
    ON DELETE SET NULL;

END;

-- 1. Функция триггера аудита
-- changed_by берётся из сессионной настройки app.current_user_id (выставляет Django middleware).
CREATE OR REPLACE FUNCTION public.audit_trigger_func()
RETURNS TRIGGER AS $$
DECLARE
    app_user_id integer;
    raw text;
BEGIN
    raw := current_setting('app.current_user_id', true);
    IF raw IS NULL OR btrim(raw) = '' THEN
        app_user_id := NULL;
    ELSE
        app_user_id := raw::integer;
    END IF;

    IF TG_OP = 'INSERT' THEN
        INSERT INTO public.audit_log (
            table_name, record_id, action, new_values,
            changed_by, comment
        ) VALUES (
            TG_TABLE_NAME::varchar(50),
            NEW.id,
            'INSERT',
            row_to_json(NEW)::jsonb,
            app_user_id,
            'Автоматический аудит: создание записи'
        );
        RETURN NEW;

    ELSIF TG_OP = 'UPDATE' THEN
        INSERT INTO public.audit_log (
            table_name, record_id, action, old_values, new_values,
            changed_by, comment
        ) VALUES (
            TG_TABLE_NAME::varchar(50),
            NEW.id,
            'UPDATE',
            row_to_json(OLD)::jsonb,
            row_to_json(NEW)::jsonb,
            app_user_id,
            'Автоматический аудит: изменение записи'
        );
        RETURN NEW;

    ELSIF TG_OP = 'DELETE' THEN
        INSERT INTO public.audit_log (
            table_name, record_id, action, old_values,
            changed_by, comment
        ) VALUES (
            TG_TABLE_NAME::varchar(50),
            OLD.id,
            'DELETE',
            row_to_json(OLD)::jsonb,
            app_user_id,
            'Автоматический аудит: удаление записи'
        );
        RETURN OLD;
    END IF;
END;
$$ LANGUAGE plpgsql;

-- 2. ТРИГГЕРЫ на КЛЮЧЕВЫХ таблицах (DROP IF EXISTS для безопасности)

-- Клиенты
DROP TRIGGER IF EXISTS trg_audit_clients ON public.clients;
CREATE TRIGGER trg_audit_clients
    AFTER INSERT OR UPDATE OR DELETE ON public.clients
    FOR EACH ROW EXECUTE FUNCTION public.audit_trigger_func();

-- Заказы (центральная таблица)
DROP TRIGGER IF EXISTS trg_audit_orders ON public.orders;
CREATE TRIGGER trg_audit_orders
    AFTER INSERT OR UPDATE OR DELETE ON public.orders
    FOR EACH ROW EXECUTE FUNCTION public.audit_trigger_func();

-- Машины
DROP TRIGGER IF EXISTS trg_audit_cars ON public.cars;
CREATE TRIGGER trg_audit_cars
    AFTER INSERT OR UPDATE OR DELETE ON public.cars
    FOR EACH ROW EXECUTE FUNCTION public.audit_trigger_func();

-- Платежи
DROP TRIGGER IF EXISTS trg_audit_payments ON public.payments;
CREATE TRIGGER trg_audit_payments
    AFTER INSERT OR UPDATE OR DELETE ON public.payments
    FOR EACH ROW EXECUTE FUNCTION public.audit_trigger_func();

-- Услуги (изменения цен)
DROP TRIGGER IF EXISTS trg_audit_services ON public.services;
CREATE TRIGGER trg_audit_services
    AFTER UPDATE OR DELETE ON public.services
    FOR EACH ROW EXECUTE FUNCTION public.audit_trigger_func();

-- Связующие таблицы (опционально, для полноты)
DROP TRIGGER IF EXISTS trg_audit_order_services ON public.order_services;
CREATE TRIGGER trg_audit_order_services
    AFTER INSERT OR UPDATE OR DELETE ON public.order_services
    FOR EACH ROW EXECUTE FUNCTION public.audit_trigger_func();

DROP TRIGGER IF EXISTS trg_audit_order_washers ON public.order_washers;
CREATE TRIGGER trg_audit_order_washers
    AFTER INSERT OR UPDATE OR DELETE ON public.order_washers
    FOR EACH ROW EXECUTE FUNCTION public.audit_trigger_func();

-- 3. Индекс для быстрого поиска аудита
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_audit_log_table_time 
ON public.audit_log (table_name, changed_at DESC);

-- 4. VIEW для удобного просмотра аудита
CREATE OR REPLACE VIEW public.audit_summary AS
SELECT 
    al.table_name,
    al.record_id,
    al.action,
    al.changed_at,
    u.username as changed_by_user,
    al.comment,
    al.old_values,
    al.new_values
FROM public.audit_log al
LEFT JOIN public.users u ON u.id = al.changed_by
ORDER BY al.changed_at DESC;




