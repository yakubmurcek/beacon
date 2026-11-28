CREATE TABLE "steamhits_snapshot" (
	"id" bigint PRIMARY KEY NOT NULL,
	"at" double precision,
	"data" text,
	CONSTRAINT "steamhits_snapshot_id_check" CHECK ("steamhits_snapshot"."id" = 1)
);
