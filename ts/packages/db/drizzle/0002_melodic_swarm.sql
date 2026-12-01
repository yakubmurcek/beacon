CREATE TABLE "xfeed_snapshot" (
	"id" bigint PRIMARY KEY NOT NULL,
	"at" double precision,
	"data" text,
	CONSTRAINT "xfeed_snapshot_id_check" CHECK ("xfeed_snapshot"."id" = 1)
);
