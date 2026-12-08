-- how to run the program
-- From the jp directory: sqlite3 -csv db/Japanese.db < db/Search.sql > Search.csv
-- In sqlite3 opened from jp: .read db/Search.sql

.header on
SELECT G.CHN AS GRAMMAR, F.ITEM AS FORMATION, P.ITEM AS PATTERN
FROM GRAMMAR AS G
JOIN GRAMMAR_FORMATION AS GF ON G.ID = GF.GRAMMAR_ID
JOIN FORMATION AS F ON GF.FORMATION_ID = F.ID
JOIN PATTERN AS P ON F.PATTERN_ID = P.ID
WHERE G.LEVEL = 1
ORDER BY G.ID, F.ID
LIMIT 10;

