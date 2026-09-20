BEGIN;

GRANT USAGE ON SCHEMA storage TO ssas_api;
GRANT SELECT, INSERT ON storage.artifact TO ssas_api;
GRANT SELECT ON public._systeminfo TO ssas_api;

COMMIT;
