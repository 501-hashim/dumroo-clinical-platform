CREATE TABLE datasets (
 id uuid PRIMARY KEY, family text NOT NULL, version integer NOT NULL CHECK(version>0),
 UNIQUE(family,version)
);
CREATE TABLE pipeline_runs (
 id uuid PRIMARY KEY, dataset_id uuid NOT NULL UNIQUE REFERENCES datasets,
 status text NOT NULL CHECK(status IN ('loading','ready','failed')), started_at timestamptz DEFAULT now()
);
CREATE TABLE patients (
 dataset_id uuid REFERENCES datasets, pid text, birth date NOT NULL, death date CHECK(death>=birth),
 PRIMARY KEY(dataset_id,pid)
);
CREATE TABLE conditions (
 dataset_id uuid, source_row bigint, pid text NOT NULL, start_date date NOT NULL, stop_date date CHECK(stop_date>=start_date),
 code text NOT NULL, encounter text, PRIMARY KEY(dataset_id,source_row),
 FOREIGN KEY(dataset_id,pid) REFERENCES patients
);
CREATE TABLE medications (LIKE conditions INCLUDING ALL);
ALTER TABLE medications ADD FOREIGN KEY(dataset_id,pid) REFERENCES patients;
CREATE TABLE medication_ingredients (
 dataset_id uuid, source_row bigint, ingredient text,
 PRIMARY KEY(dataset_id,source_row,ingredient),
 FOREIGN KEY(dataset_id,source_row) REFERENCES medications
);
CREATE TABLE observations (
 dataset_id uuid, source_row bigint, pid text NOT NULL, observed date NOT NULL, code text NOT NULL,
 encounter text, numeric_value numeric, unit text, category text,
 CHECK((numeric_value IS NOT NULL AND unit IS NOT NULL AND category IS NULL) OR
       (numeric_value IS NULL AND unit IS NULL AND category IS NOT NULL)),
 PRIMARY KEY(dataset_id,source_row), FOREIGN KEY(dataset_id,pid) REFERENCES patients
);
CREATE TABLE audit_logs (
 run_id uuid REFERENCES pipeline_runs, table_name text, source_row bigint CHECK(source_row>=2),
 reason text, PRIMARY KEY(run_id,table_name,source_row,reason)
);
CREATE TABLE data_quality_statistics (
 run_id uuid REFERENCES pipeline_runs, table_name text, statistics jsonb NOT NULL,
 PRIMARY KEY(run_id,table_name)
);
CREATE INDEX ON conditions(dataset_id,code,pid);
CREATE INDEX ON medications(dataset_id,pid,start_date);
CREATE INDEX ON medication_ingredients(dataset_id,ingredient,source_row);
CREATE INDEX ON observations(dataset_id,code,pid,observed) WHERE numeric_value IS NOT NULL;
