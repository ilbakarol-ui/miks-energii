## Ceny day-ahead – przebieg popołudniowy

Ceny na 2026-12-30: 15 z 15 stref

| strefa | dzień | śr. €/MWh | min | maks |
|---|---|---|---|---|
| AT | 2026-12-30 | 110,8 | 22,6 | 189,6 |
| BE | 2026-12-30 | 87,5 | 11,1 | 159,8 |
| CH | 2026-12-30 | 108,9 | 19,3 | 180,5 |
| CZ | 2026-12-30 | 94,6 | 6,9 | 158,4 |
| DE-LU | 2026-12-30 | 78,6 | 0,0 | 158,4 |
| DK1 | 2026-12-30 | 90,4 | 16,0 | 158,4 |
| DK2 | 2026-12-30 | 91,3 | 15,6 | 158,4 |
| FR | 2026-12-30 | 87,1 | 13,6 | 159,6 |
| HU | 2026-12-30 | 107,1 | 22,0 | 176,8 |
| IT-North | 2026-12-30 | 191,6 | 168,2 | 238,2 |
| NL | 2026-12-30 | 92,1 | 13,5 | 161,1 |
| NO2 | 2026-12-30 | 138,7 | 114,5 | 163,9 |
| PL | 2026-12-30 | 101,0 | 26,6 | 158,4 |
| SE4 | 2026-12-30 | 86,0 | 16,4 | 143,0 |
| SI | 2026-12-30 | 110,7 | 39,4 | 164,5 |

Dane produkcji do 2026-12-28; zapytania do Energy-Charts: 29; czas: 78 min
- ceny AT: ReadTimeout: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Read timed out. (read timeout=180)
- ceny BE: ReadTimeout: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Read timed out. (read timeout=180)
- ceny: Energy-Charts niedostępne (ReadTimeout: HTTPSConnectionPool(host='a) dla 2 stref z rzędu – pominięto strefy od CH; uzupełni następny przebieg
- ceny na jutro z ENTSO-E (brak w Energy-Charts): AT, BE, CH, CZ, DE-LU, DK1, DK2, FR, HU, IT-North, NL, NO2, PL, SE4, SI
- dociąganie po nocnym przebiegu: EU, EE, DE, UK
- EU: błąd pobierania produkcji 2026-12-17..2026-12-28: ReadTimeout: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Read timed out. (read timeout=180)
- EE: błąd pobierania produkcji 2026-12-17..2026-12-28: ReadTimeout: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Read timed out. (read timeout=180)
- DE: błąd pobierania produkcji 2026-12-17..2026-12-28: ConnectionError: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Max retries exceeded with url: /public_power?country=de&start=2026-12-17&end=2026-12-28 (Caused by NewConnectionError("HTTPSConnection(host='api.energy-charts.info', port=443): Failed to establish a new connection: [Errno 101] Network is unreachable"))
- UK: błąd pobierania produkcji 2026-12-16..2026-12-28: ReadTimeout: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Read timed out. (read timeout=60.0)
- EU: błąd pobierania produkcji 2026-12-17..2026-12-28: ConnectionError: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Max retries exceeded with url: /public_power?country=eu&start=2026-12-17&end=2026-12-28 (Caused by NewConnectionError("HTTPSConnection(host='api.energy-charts.info', port=443): Failed to establish a new connection: [Errno 101] Network is unreachable"))
- EE: błąd pobierania produkcji 2026-12-17..2026-12-28: ReadTimeout: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Read timed out. (read timeout=60.0)
- DE: błąd pobierania produkcji 2026-12-17..2026-12-28: ConnectionError: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Max retries exceeded with url: /public_power?country=de&start=2026-12-17&end=2026-12-28 (Caused by NewConnectionError("HTTPSConnection(host='api.energy-charts.info', port=443): Failed to establish a new connection: [Errno 101] Network is unreachable"))
- UK: błąd pobierania produkcji 2026-12-16..2026-12-28: ConnectionError: HTTPSConnectionPool(host='api.energy-charts.info', port=443): Max retries exceeded with url: /public_power?country=uk&start=2026-12-16&end=2026-12-28 (Caused by NewConnectionError("HTTPSConnection(host='api.energy-charts.info', port=443): Failed to establish a new connection: [Errno 101] Network is unreachable"))
- Energy-Charts: bez świeżych danych po dwóch próbach albo z braku czasu: EU, EE, DE, UK
- Zastępczo z ENTSO-E (Energy-Charts bez danych): DE 1 doba, EE 1 doba, EU 1 doba
