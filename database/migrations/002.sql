-- Internal partition labels only. No questions, dates, results or source identifiers.
CREATE TABLE disclosure_partitions (
 family text NOT NULL, member_key text NOT NULL, bucket uuid NOT NULL,
 PRIMARY KEY (family, member_key)
);
