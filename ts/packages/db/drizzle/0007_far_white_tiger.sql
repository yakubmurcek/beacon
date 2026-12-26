CREATE TABLE "day_marks" (
	"day" text NOT NULL,
	"hour" bigint NOT NULL,
	"pillar" text NOT NULL,
	"note" text DEFAULT '' NOT NULL,
	"at" double precision NOT NULL,
	CONSTRAINT "day_marks_day_hour_pillar_pk" PRIMARY KEY("day","hour","pillar")
);
