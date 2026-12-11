#!/usr/bin/env bash
sqlite3 -csv ../db/Study.db << 'SQL' > Record.csv
.header on
SELECT ID, CHN, TARGET, ITEM, TIME FROM MAKE_SENTENCE ORDER BY TIME DESC;
SQL




