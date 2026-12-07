# Skaner okazji rynkowych (chmura)

Co 30 minut GitHub sprawdza ok. 27 instrumentów (indeksy z DAX i WIG20, surowce, waluty, krypto, największe spółki USA) i wysyła nowe okazje na wybrany kanał. Działa bez włączonego komputera.

## Jak działa
- Dane: Yahoo Finance przez bibliotekę yfinance, bez klucza.
- Interwały: domyślnie 1 h i 1 dzień (zmienna `INTERVALS`, np. `15m,1h,4h,1d`).
- Powiadomienie tylko, gdy siła sygnału ≥ `MIN_SCORE` (domyślnie 5) i tylko raz na świecę.
- Sygnały i punkty: wybicie z 20 świec (3), duży ruch > 2× ATR (2, > 3× ATR: 3), wolumen > 2× średnia (2), RSI < 30 lub > 70 (2), przecięcie EMA 20/50 (2), ściśnięcie Bollingera (1).

## Ustawienia (Settings > Secrets and variables > Actions)
Zmienne (zakładka Variables):
- `CHANNEL` (domyślnie telegram): `telegram`, `callmebot`, `textmebot`, `email` lub `none`
- `INTERVALS`: np. `1h,1d`
- `MIN_SCORE`: np. `5`

Sekrety (zakładka Secrets), zależnie od kanału:
- Telegram: `TELEGRAM_TOKEN` (ID czatu skaner wykryje sam po wysłaniu /start do bota; opcjonalnie `TELEGRAM_CHAT_ID`)
- WhatsApp (CallMeBot): `WHATSAPP_PHONE` (np. +48600100200), `CALLMEBOT_APIKEY`
- WhatsApp (TextMeBot): `WHATSAPP_PHONE`, `TEXTMEBOT_APIKEY`
- E-mail (Gmail): `SMTP_USER`, `SMTP_PASSWORD` (hasło aplikacji), `EMAIL_TO`

## Lista instrumentów
Plik `watchlist.txt`, jedna linia: `SYMBOL_YAHOO;Nazwa`. Symbole znajdziesz na finance.yahoo.com.

## Ograniczenia
- GitHub uruchamia harmonogram z opóźnieniem, zwykle kilka minut, czasem więcej.
- W repozytorium prywatnym darmowy limit to 2000 minut miesięcznie, a każde uruchomienie liczy się jako min. 1 minuta. Skan co 30 min to ok. 1500-2500 minut, więc może przekroczyć limit. Wtedy zmień harmonogram na co godzinę (`5 * * * *` w `.github/workflows/skaner.yml`) albo ustaw repozytorium jako publiczne (bez limitu minut, sekrety zostają ukryte).
- Dane Yahoo są nieoficjalne i bywają opóźnione o kilkanaście minut (giełdy) lub chwilowo niedostępne.
- To narzędzie do wyszukiwania sygnałów, nie rekomendacja inwestycyjna.
