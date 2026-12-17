-- adds the customer role (shop customers who log in to order). Safe to run twice.
SET search_path TO auth;

DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'roles_name_check' AND conrelid = 'auth.roles'::regclass) THEN
    ALTER TABLE auth.roles DROP CONSTRAINT roles_name_check;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'chk_role_name') THEN
    ALTER TABLE auth.roles ADD CONSTRAINT chk_role_name
      CHECK (name IN ('admin','catalog_manager','analyst','logistics','service_account','customer'));
  END IF;
END $$;

INSERT INTO auth.roles (name, description)
VALUES ('customer', 'Shop customer: reads the catalog, orders, reads only their own orders')
ON CONFLICT (name) DO NOTHING;
