CREATE TABLE "site_events_seen" (
	"source" text NOT NULL,
	"item" text NOT NULL,
	"at" double precision NOT NULL,
	"posted" integer NOT NULL,
	CONSTRAINT "site_events_seen_source_item_pk" PRIMARY KEY("source","item")
);
--> statement-breakpoint
CREATE TABLE "site_events_state" (
	"source" text PRIMARY KEY NOT NULL,
	"first_at" double precision,
	"cursor" text,
	"tried_at" double precision,
	"ok_at" double precision,
	"fail_since" double precision,
	"error" text
);
