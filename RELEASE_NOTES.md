[lang:ru]
### Что нового в версии 1.1.3:
- **Исправлена ошибка `Requested format is not available` при воспроизведении и скачивании**:
  - В сборку добавлен пакет `yt-dlp-ejs` и разрешён `remote_components: ejs:github` для корректного решения YouTube JS challenge через `qjs.exe` даже при входе в аккаунт
  - Добавлен автоматический повторный запрос потока без cookies, если для аккаунта на конкретном видео включён эксперимент YouTube SABR

[lang:tr]
### Sürüm 1.1.3 yenilikleri:
- **Oynatma ve indirmede `Requested format is not available` hatası düzeltildi**:
  - Hesap girişi aktifken `qjs.exe` ile YouTube JS doğrulamasını çözmek için `yt-dlp-ejs` ve `remote_components: ejs:github` eklendi
  - Hesapta SABR kısıtlaması olduğunda otomatik cookies olmadan yeniden deneme eklendi

[lang:en]
### What's new in v1.1.3:
- **Fixed `Requested format is not available` error during playback & downloads**:
  - Bundled `yt-dlp-ejs` and enabled `remote_components: ejs:github` so QuickJS (`qjs.exe`) solves YouTube JS challenges reliably when signed in
  - Added automatic fallback without `cookiefile` if a logged-in account hits YouTube's SABR format restrictions

[lang:az]
### 1.1.3 versiyasındakı yeniliklər:
- **Oxutma və yükləmə zamanı `Requested format is not available` xətası düzəldildi**:
  - Hesab aktiv olduqda `qjs.exe` ilə YouTube JS yoxlamasını həll etmək üçün `yt-dlp-ejs` və `remote_components: ejs:github` əlavə edildi
  - Hesabda SABR məhdudiyyəti yarandıqda avtomatik cookies olmadan təkrar cəhd əlavə edildi
