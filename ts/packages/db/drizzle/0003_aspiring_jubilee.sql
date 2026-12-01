CREATE TABLE "desk_features" (
	"key" text PRIMARY KEY NOT NULL,
	"enabled" integer NOT NULL,
	"updated_at" double precision NOT NULL
);
--> statement-breakpoint
CREATE TABLE "desk_focus" (
	"id" bigint PRIMARY KEY NOT NULL,
	"started_at" double precision NOT NULL,
	"until" double precision NOT NULL,
	"project" text,
	CONSTRAINT "desk_focus_id_check" CHECK ("desk_focus"."id" = 1)
);
