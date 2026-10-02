-- Restore required, immutable safety-metric reference data.
-- Safe to re-run: never overwrites an existing definition.

BEGIN;

INSERT INTO analysis.metric_definition
    (code, name, unit, danger_direction, source_system, validation_status, description)
VALUES
    ('TTC', 'Time to Collision', 's', 'lower', 'multiple', 'draft', '碰撞時間'),
    ('PET', 'Post-Encroachment Time', 's', 'lower', 'multiple', 'draft', '後侵入時間'),
    ('PPET', 'Predictive Post-Encroachment Time', 's', 'lower', 'multiple', 'draft', '預測後侵入時間'),
    ('DRAC', 'Deceleration Rate to Avoid a Crash', 'm/s²', 'higher', 'multiple', 'draft', '避免碰撞所需減速度'),
    ('MDRAC', 'Modified DRAC', 'm/s²', 'higher', 'multiple', 'draft', '含反應時間的修正 DRAC'),
    ('BR', 'Brake Rate', 'm/s²', 'higher', 'sumo', 'draft', '煞車率'),
    ('SGAP', 'Space Gap', 'm', 'lower', 'sumo', 'draft', '空間間距'),
    ('TGAP', 'Time Gap', 's', 'lower', 'sumo', 'draft', '時間車頭距')
ON CONFLICT (code) DO NOTHING;

COMMIT;
