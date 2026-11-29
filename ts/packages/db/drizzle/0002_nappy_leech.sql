CREATE TABLE "eventscout_snapshot" (
	"id" bigint PRIMARY KEY NOT NULL,
	"at" double precision,
	"data" text,
	CONSTRAINT "eventscout_snapshot_id_check" CHECK ("eventscout_snapshot"."id" = 1)
);
