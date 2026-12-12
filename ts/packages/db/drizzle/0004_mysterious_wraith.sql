CREATE TABLE "page_opens" (
	"day" text NOT NULL,
	"page" text NOT NULL,
	"opens" integer DEFAULT 0 NOT NULL,
	CONSTRAINT "page_opens_day_page_pk" PRIMARY KEY("day","page")
);
