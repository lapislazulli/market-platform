-- Market is a French grocer: "today" (best-before dates, sales of the day) is the Paris day, not the UTC day.
-- Timestamps are stored with their time zone, only the display and current_date change.
SELECT format('ALTER DATABASE %I SET timezone TO %L', current_database(), 'Europe/Paris')
\gexec
