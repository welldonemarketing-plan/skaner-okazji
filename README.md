# Skaner okazji rynkowych (chmura)

Co 30 minut GitHub sprawdza ok. 27 instrumentów (indeksy z DAX i WIG20, surowce, waluty, krypto, największe spółki USA) i wysyła nowe okazje na wybrany kanał. Działa bez włączonego komputera.

## Jak działa
- Dane: Yahoo Finance przez bibliotekę yfinance, bez klucza.
- Interwały: domyślnie 1 h i 1 dzień (zmienna `INTERVALS`, np. `15m,1h,4h,1d`).
- Powiadomienie tylko, gdy siła sygnału ≥ `MIN_SCORE` (domyślnie 5) i tylko raz na świecę.
- Sygnały i punkty: wybicie z 20 świec (3), duży ruch > 2× ATR (2, > 3× ATR: 3), wolumen > 2× średnia (2), RSI < 30 lub > 70 (2), przecięcie EMA 20/50 (2), ściśnięcie Bollingera (1).

## Skąd ten ruch
Do każdego alertu skaner dołącza kontekst:
- wydarzenia z kalendarza makro ±24 h dla walut powiązanych z instrumentem (ForexFactory, czas polski),
- termin wyników kwartalnych spółki, jeśli wypada ±3 dni,
- najnowsze nagłówki z Yahoo Finance i Google News (48 h) z linkami,
- opcjonalnie interpretację AI (Claude z wyszukiwarką): przyczyna, pewność, na co uważać, źródła. Wymaga sekretu `ANTHROPIC_API_KEY`. Model ustawia zmienna `AI_MODEL` (domyślnie `claude-opus-5-5`, tańszy `claude-haiku-5-5`, `none` wyłącza), a `AI_MAX` limituje liczbę analiz AI na jedno uruchomienie (domyślnie 3).

Test bez wysyłania: Actions > Skaner okazji > Run workflow > zaznacz „Test”.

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
