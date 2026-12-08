[lang:ru]
### Что нового в версии 2.0.5 (**AccessTube**):
- **Исправлена загрузка комментариев при входе в аккаунт Google**: в авторизованных ответах YouTube появились токены ИИ-ассистента `PAyouchat` перед разделом комментариев; теперь токен продолжения берётся строго из `engagement-panel-comments-section` / `comment-item-section` (включая сортировку «Сначала популярные / Сначала новые»)

### Что нового в версии 2.0.4 (**AccessTube**):
- **Выбор папки `Data` портативного Firefox при пустом стандартном профиле**: если в системе найден пустой/старый профиль Firefox без входа в YouTube (`no_session`), программа предлагает указать папку `Data` (или папку профиля) портативного Firefox вручную и запоминает её

### Что нового в версии 2.0.3 (**AccessTube**):
- **Возврат окна из системного трея по `Ctrl+M`**: при сворачивании в трей горячая клавиша (`Ctrl+M` по умолчанию) теперь регистрируется глобально на Windows, разворачивает окно обратно в фокус и после восстановления сразу освобождает комбинацию
- **Поддержка портативного Firefox при импорте сессии**: если стандартный профиль Firefox не найден автоматически, программа предлагает выбрать папку `Data` (или папку профиля) портативного Firefox и запоминает путь для следующих запусков

### Что нового в версии 2.0.2 (**AccessTube**):
- **Исправлены обновления `yt-dlp-ejs` и `FFmpeg / FFprobe`**: внешняя папка `bin/ytdlp_ext` теперь подключается к `sys.path` даже при обновлении одного `yt-dlp-ejs` (без повторных ложных запросов `0.8.0 -> 0.9.0`); обновление `FFmpeg` переведено на надёжные релизы `GyanD/codexffmpeg` на GitHub вместо отдающего `HTTP 503` сайта `gyan.dev`
- **Очередь окон при запуске и фокус окна**: проверки обновлений (`AccessTube`, `yt-dlp`, прочие движки, уведомления) теперь выполняются строго по очереди без наложения диалогов и потери фокуса окна; перезапуск предлагается кнопками «Да / Нет» только когда он действительно нужен (например, для `libmpv`), а ошибки установки движков не скрываются
- **Чистое меню YouTube Music и перевод описания видео**: в контекстном меню YouTube Music вместо лишнего «Слушать только аудио» отображается обычный пункт **Воспроизвести**; в окне описания видео переведены счётчики **Просмотры**, **Лайки** и заголовок **Главы**

### Что нового в версии 2.0.1 (**AccessTube**):
- **Локализация относительных дат в списке результатов**: даты вида `4 months ago`, `Streamed 2 days ago`, `Premiered 3 hours ago` теперь переводятся на все 9 встроенных языков (включая правильные склонения, например `4 месяца назад` / `4 ay önce`)
- **Навигация стрелками по вкладкам**: при фокусе на полосе вкладок (`YouTube` / `YouTube Music`) стрелки `Влево` / `Вправо` переключают вкладки вместо перемотки
- **Улучшенное турецкое описание**: обновлены формулировки в окне «О программе» и в турецкой справке (`help_tr.html`)

### Что нового в версии 2.0.0 (**AccessTube**):
- **Отдельный файл `AccessTube.exe` и полная папка `locales`**: сборка выпускается под именем `AccessTube.exe` (`AccessTube-windows-x64.zip`), а все 9 языковых `.json`-файлов теперь сразу лежат в папке `locales` рядом с программой
- **Две независимые вкладки (`YouTube` и `YouTube Music`)**: переключение через `Ctrl+Tab` и **Вид → Переключить вкладку**; свой поиск, типы, списки, `Backspace`-история, отметки `Ctrl+Space`, раздельные Избранное и История (убран лишний пункт поиска из меню YouTube Music; активные разделы отмечаются галочкой в меню)
- **Фильтры поиска YouTube, поиск внутри канала и TikTok-ссылки**: серверные фильтры (сортировка, дата, длительность), **Поиск внутри канала...**, кнопки **Играть аудио / видео** в диалоге ссылки и передача всех HTTP-заголовков/cookies в `mpv` для TikTok и других сайтов
- **YouTube Music: Текст песни, Настроения и жанры, Исполнитель, бесшовный автопереход**: просмотр текста песни (`Lyrics`), выбор настроений и жанров, страница исполнителя, фоновая подгрузка следующей страницы на предпоследнем треке во всех списках и Авторадио в конце списка YTM

### Что нового в версии 1.9.6 (**AccessTube**):
- **Новое название — AccessTube**: отражает единую работу с YouTube и YouTube Music
- **Меню «YouTube», Прямые трансляции и живые заголовки**: разделы YouTube вынесены в отдельное меню **YouTube** (добавлены **YouTube: Прямые трансляции**), меню **Вид** оставлено для Сортировки, Фильтра списка и Истории поиска, а заголовок над списком динамически меняется под открытый поиск или раздел
- **Чистое меню YouTube Music и оценки**: из Alt-меню **YouTube Music** убран дубликат «Открыть радио / микс»; в контекстном меню **YouTube Music** скрыты лишние видео-пункты (при поиске музыки через обычный YouTube всё сохраняется); при входе в Google пункты Лайк / Дизлайк больше не содержат лишнего слова `Google`
- **Предложение обновления движков при запуске**: по умолчанию проверяет обновления `yt-dlp-ejs`, `QuickJS`, `FFmpeg`, `libmpv` и спрашивает пользователя перед установкой

### Что нового в версии 1.9.5:
- **Лицензионное соглашение при первом запуске**: окно соглашения (AS IS, отказ от гарантий, добровольный вход в Google под ответственность пользователя, список компонентов) с кнопками «Согласен» и «Не согласен (Выход)»; доступно также в **Справка → Лицензионное соглашение...** и в **О программе**
- **Описание программы в «О программе»**: добавлено краткое описание назначения клиента и кнопка **Лицензионное соглашение...**
- **Очистка контекстного меню Shorts и меню «Вид»**: для **Shorts** скрыт пункт *YouTube Music: Открыть радио / микс*; в подменю **Оценить → Нравится / Не нравится** без входа в Google все пункты отключены и явно помечены *(требуется аккаунт Google)*; убран лишний пункт *Показать область видео* из меню **Вид**

### Что нового в версии 1.9.4:
- **Подменю «Вид → Рекомендации и ленты» + горячие клавиши**: добавлены **YouTube: Главная (Рекомендации)** (при входе в Google), бесконечная **Лента Shorts** (переключение клавишами Следующий/Предыдущий трек с фоновой предзагрузкой) и **Похожие видео**
- **Комментарии (сортировка, ответы в ветку и лайки)**: переключатель «Сначала популярные / Сначала новые», ответы прямо на комментарий и лайк/дизлайк комментариев
- **Плейлисты (приватность, описание и перестановка треков)**: изменение приватности/описания и перемещение треков вверх/вниз в своих плейлистах
- **Умные загрузки и опции истории**: автоматический пропуск уже скачанных видео (`download_archive`), а также выключенные по умолчанию опции вшивания обложки/тегов и синхронизации истории просмотров с YouTube

[lang:tr]
### Sürüm 2.0.5 yenilikleri (**AccessTube**):
- **Google Hesabı ile Girişte Yorumların Yüklenmemesi Düzeltildi**: oturum açıkken YouTube yanıtında yorumlardan önce yer alan `PAyouchat` devam token'ı yerine artık doğrudan `engagement-panel-comments-section` / `comment-item-section` bölümünden yorum token'ı alınır (En Popüler ve En Yeni sıralamaları dahil)

### Sürüm 2.0.4 yenilikleri (**AccessTube**):
- **Boş Standart Firefox Profilinde Taşınabilir `Data` Klasörü Seçimi**: sistemde oturumsuz eski veya boş bir Firefox profili bulunduğunda, taşınabilir Firefox `Data` (veya profil) klasörünü elle seçmeyi teklif eder ve yolu kaydeder

### Sürüm 2.0.3 yenilikleri (**AccessTube**):
- **Sistem Tepsisinden `Ctrl+M` ile Geri Getirme**: tepsiye küçültüldüğünde `Ctrl+M` kısayolu (veya özel atanan tuş) Windows üzerinde küresel olarak dinlenir, pencereyi tekrar açıp odağı geri getirir
- **Taşınabilir Firefox Desteği**: otomatik olarak Firefox profili bulunamazsa taşınabilir Firefox'un `Data` veya profil klasörünü seçmenizi ister ve yolu kaydeder

### Sürüm 2.0.2 yenilikleri (**AccessTube**):
- **`yt-dlp-ejs` ve `FFmpeg / FFprobe` Güncelleme Düzeltmesi**: yalnızca `yt-dlp-ejs` güncellendiğinde bile `bin/ytdlp_ext` artık `sys.path` içine eklenir (`0.8.0 -> 0.9.0` tekrarı giderildi); `FFmpeg` güncellemeleri `HTTP 503` veren `gyan.dev` yerine doğrudan GitHub `GyanD/codexffmpeg` sürümlerinden indirilir
- **Başlangıç Güncellemeleri Sıralı Kuyruk ve Odak Koruması**: uygulama, `yt-dlp`, diğer motorlar ve bildirim pencereleri artık çakışmadan sırayla açılır ve pencere odağı korunur; yalnızca gerçekten gerektiğinde (ör. `libmpv`) Evet/Hayır ile yeniden başlatma sorulur ve kurulum hataları açıkça bildirilir
- **Daha Sade YouTube Music Menüsü ve Açıklama Çevirileri**: YouTube Music bağlam menüsünde gereksiz *Sadece Ses Oynat* yerine **Oynat** gösterilir; video açıklamasındaki **Görüntülenme**, **Beğeni** ve **Bölümler** başlıkları yerelleştirildi

### Sürüm 2.0.1 yenilikleri (**AccessTube**):
- **Sonuç Listesinde Yerelleştirilmiş Tarihler**: `4 months ago`, `Streamed 2 days ago` ve `Premiered 3 hours ago` gibi göreli tarihler artık tüm 9 dilde yerelleştirilerek gösterilir (örn. `4 ay önce`)
- **Sekmelerde Yön Tuşlarıyla Geçiş**: odak sekme çubuğundayken (`YouTube` / `YouTube Music`) `Sol` / `Sağ` ok tuşları sarma yerine sekmeler arasında geçiş yapar
- **Güncellenmiş Türkçe Tanıtım ve Kılavuz**: Hakkında penceresi ve Türkçe kullanım kılavuzundaki program açıklaması daha doğal şekilde yenilendi

### Sürüm 2.0.0 yenilikleri (**AccessTube**):
- **`AccessTube.exe` ve Tam `locales` Klasörü**: uygulama artık `AccessTube.exe` (`AccessTube-windows-x64.zip`) olarak paketlenir ve 9 dil dosyasının tümü doğrudan `.exe` yanındaki `locales` klasörüne kopyalanır
- **İki Bağımsız Sekme (`YouTube` ve `YouTube Music`)**: `Ctrl+Tab` veya **Görünüm → Sekme Değiştir**; ayrı arama, liste, `Backspace` geçmişi, işaretleme, Favoriler ve Geçmiş
- **YouTube Arama Filtreleri, Kanal İçi Arama ve Dış Bağlantılar**: sıralama/tarih/süre filtreleri, **Kanal İçinde Ara...**, URL penceresinde doğrudan oynatma ve TikTok gibi bağlantılar için tam `mpv` HTTP üstbilgisi desteği
- **Şarkı Sözleri, Ruh Halleri/Türler, Sanatçı Sayfası ve Kesintisiz Oynatma**: tüm listelerde sondan ikinci parçada otomatik sonraki sayfayı yükleme ve YTM listesi sonunda Otomatik Radyo

### Sürüm 1.9.6 yenilikleri (**AccessTube**):
- **Yeni Uygulama Adı — AccessTube**: YouTube ve YouTube Music deneyimini birlikte yansıtan sade ve güvenli ad
- **Ayrı YouTube Menüsü, Canlı Yayınlar ve Dinamik Başlıklar**: YouTube bölümleri **YouTube** menüsüne taşındı (**YouTube: Canlı Yayınlar** eklendi), **Görünüm** yalnızca Sıralama, Filtre ve Arama Geçmişi için bırakıldı; liste başlığı açık bölüme veya aramaya göre değişir
- **Temiz YouTube Music Menüsü ve Beğeni Etiketleri**: üst **YouTube Music** menüsünden *Radyo / Karışık Aç* kaldırıldı; YTM içeriklerinde gereksiz video seçenekleri gizlendi (normal YouTube aramasında tüm video seçenekleri korunur) ve giriş yapılmışken Beğen/Beğenme etiketlerindeki gereksiz `Google` ifadesi kaldırıldı
- **Başlangıçta Motor Güncelleme Onayı**: açılışta yardımcı motorları denetleyip kurulum öncesi kullanıcıya sorar

### Sürüm 1.9.5 yenilikleri:
- **İlk Açılışta Lisans Sözleşmesi**: ilk çalıştırmada "OLDUĞU GİBİ" (AS IS), garanti reddi ve Google hesabı sorumluluğu onayı ("Kabul Ediyorum" / "Kabul Etmiyorum (Çıkış)"); ayrıca **Yardım → Lisans Sözleşmesi...** ve **Hakkında** içinden açılır
- **Hakkında Penceresine Kısa Açıklama**: programın kısa tanıtımı ve **Lisans Sözleşmesi...** düğmesi eklendi
- **Shorts Bağlam Menüsü ve Görünüm Menüsü Temizliği**: **Shorts** öğelerinde *YouTube Music: Radyo / Karışık Aç* gizlendi; **Puan Ver → Beğen / Beğenme** giriş yapılmadığında devre dışı bırakıldı ve *(Google hesabı gerekli)* eklendi; *Video Alanını Göster* **Görünüm** menüsünden kaldırıldı

### Sürüm 1.9.4 yenilikleri:
- **Görünüm → Akışlar ve Öneriler Alt Menüsü + Kısayollar**: **YouTube: Ana Sayfa**, arka plan ön yüklemeli **Shorts Akışı** (sonraki/önceki parça kısayollarıyla) ve **Benzer Videolar** eklendi
- **Yorum Sıralama, Yanıt ve Beğeni**: En Popüler / En Yeni sıralaması, yoruma doğrudan yanıt ve yorum beğenme
- **Liste Gizliliği ve Parça Taşıma**: kendi listelerinizde gizlilik/açıklama ve parçaları yukarı/aşağı taşıma
- **İndirme Arşivi, Kapak/Etiket ve Geçmiş Eşitleme**: indirilenleri atlama ve varsayılan kapalı etiket/kapak gömme ile YouTube izleme geçmişi eşitleme seçenekleri

[lang:en]
### What's new in v2.0.5 (**AccessTube**):
- **Fixed Comments Loading When Signed in with Google**: authenticated YouTube `next` responses now include `PAyouchat` assistant continuation tokens ahead of comments; comment extraction now targets `engagement-panel-comments-section` / `comment-item-section` directly (including Top and Newest sort headers)

### What's new in v2.0.4 (**AccessTube**):
- **Portable Firefox `Data` Folder Prompt on Empty Standard Profile**: when an existing installed Firefox profile has no active YouTube session (`no_session`), **Connect from Firefox** offers to manually browse to your portable Firefox `Data` (or profile) folder and remembers it

### What's new in v2.0.3 (**AccessTube**):
- **Restore from System Tray with `Ctrl+M`**: when minimized to the system tray, the tray shortcut (`Ctrl+M` by default) is temporarily registered globally on Windows so pressing it brings AccessTube back into focus
- **Portable Firefox Support**: when no standard Firefox profile is found automatically, **Connect from Firefox** prompts you to select the portable Firefox `Data` (or profile) folder and saves it for future sessions

### What's new in v2.0.2 (**AccessTube**):
- **Fixed `yt-dlp-ejs` & `FFmpeg / FFprobe` Updates**: `bin/ytdlp_ext` is now added to `sys.path` even when only `yt-dlp-ejs` is updated (eliminating repeated `0.8.0 -> 0.9.0` prompts), and `FFmpeg` updates use GitHub `GyanD/codexffmpeg` releases first instead of `gyan.dev` (`HTTP 503`)
- **Serialized Startup Prompts & Window Focus Recovery**: startup checks/dialogs (app, `yt-dlp`, companion engines, notifications) run strictly one after another without overlapping dialogs or losing window focus; Yes/No restart is offered only when genuinely needed (such as `libmpv`), and install errors are reported clearly
- **Cleaner YouTube Music Context Menu & Localized Video Description Stats**: YouTube Music shows **Play** instead of redundant *Play Audio Only*, and **Views**, **Likes**, and **Chapters** in Description are now localized across all 9 languages

### What's new in v2.0.1 (**AccessTube**):
- **Localized Relative Dates in Results List**: relative timestamps (`4 months ago`, `Streamed 2 days ago`, `Premiered 3 hours ago`) are now localized across all 9 built-in UI languages
- **Arrow-Key Tab Navigation**: pressing `Left` / `Right` while focused on the tab strip switches between **YouTube** and **YouTube Music** instead of seeking
- **Improved Turkish About & Help Wording**: refined program summary in Turkish **About** and **User Guide**

### What's new in v2.0.0 (**AccessTube**):
- **Dedicated `AccessTube.exe` & Populated `locales` Folder**: builds as `AccessTube.exe` (`AccessTube-windows-x64.zip`) with all 9 language JSON files placed directly in `locales/` next to the executable
- **Dual Independent Tabs (`YouTube` & `YouTube Music`)**: switch with `Ctrl+Tab` or **View → Switch Tab**; each tab keeps its own search bar, types, list, `Backspace` history, mark mode, and separate Favorites / History (and active sections are marked in menus)
- **YouTube Search Filters, Search in Channel & Improved External URL Playback**: server-side sort/date/duration filters, **Search in Channel...**, direct **Play Audio / Video** buttons in Open URL, and full `mpv` HTTP header/Cookie forwarding for TikTok and other external sites
- **YouTube Music Lyrics, Moods & Genres, Artist View & Autoplay**: added track **Lyrics**, **Moods & Genres...**, artist browsing, automatic penultimate-track pagination across all lists, and Autoplay Radio when a YTM list finishes

### What's new in v1.9.6 (**AccessTube**):
- **Rebranded to AccessTube**: clearer accessible name covering both YouTube and YouTube Music
- **New Top-Level YouTube Menu, Live Streams & Dynamic Headers**: YouTube sections now live in a dedicated **YouTube** menu (including new **YouTube: Live Streams**), **View** focuses on Sorting, List Filter, and Search History, and the list heading dynamically updates to match the open view or search
- **Cleaner YouTube Music Menus & Rating Labels**: removed duplicate *Open Radio / Mix* from the top-level **YouTube Music** menu, hides irrelevant video options inside YouTube Music context menus (while keeping all video options for regular YouTube Search), and removes redundant `Google Account` text from Like/Dislike when signed in
- **Startup Companion Engine Prompt**: checks companion engine updates on startup and asks before downloading/installing (silent auto-install remains optional)

### What's new in v1.9.5:
- **First-Run License Agreement & As-Is Disclaimer**: first launch prompts with "AS IS" warranty disclaimer and optional Google sign-in responsibility ("I Agree" / "I Disagree (Exit)"); also accessible under **Help → License Agreement...** and **About**
- **Program Overview in About Dialog**: added a concise description of YouTube Client and a **License Agreement...** button
- **Shorts Context Menu & View Menu Cleanup**: hides *YouTube Music: Open Radio / Mix* on **Shorts**, marks and disables **Rate Video → Like / Dislike** as *(requires Google account)* when signed out, and removes the redundant *Show Video Area* toggle from the **View** menu

### What's new in v1.9.4:
- **View → Feeds & Recommendations Submenu + Hotkeys**: added **YouTube: Home (Recommendations)**, infinite **Shorts Feed** (next/prev hotkeys + background stream prefetch), and **Related Videos**
- **Comments Sorting, Replies & Likes**: Top / Newest sorting, direct comment thread replies, and comment Like / Dislike
- **Playlist Privacy, Description & Track Reordering**: edit privacy/description and move tracks Up/Down inside owned playlists
- **Download Archive Skip & Opt-In Tags / History Sync**: skips already-downloaded videos, plus off-by-default metadata/cover embedding and YouTube Watch History sync

[lang:az]
### 2.0.5 versiyasındakı yeniliklər (**AccessTube**):
- **Google Hesabı ilə Girişdə Şərhlərin Yüklənməsi Düzəldildi**: hesabla giriş edildikdə YouTube cavabında şərhlərdən əvvəl gələn `PAyouchat` tokeni əvəzinə indi birbaşa `engagement-panel-comments-section` / `comment-item-section` bölməsindən şərh tokeni götürülür (Ən populyar və Ən yeni sıralama daxil)

### 2.0.4 versiyasındakı yeniliklər (**AccessTube**):
- **Boş Standart Firefox Profilində Portativ `Data` Qovluğu Seçimi**: sistemdə giriş olmayan köhnə və ya boş Firefox profili tapıldıqda portativ Firefox-un `Data` (və ya profil) qovluğunu əl ilə göstərməyi təklif edir və yadda saxlayır

### 2.0.3 versiyasındakı yeniliklər (**AccessTube**):
- **`Ctrl+M` ilə Sistem Treyindən Geri Qaytarma**: treyə yığıldıqda `Ctrl+M` qısayolu Windows-da qlobal olaraq aktivləşir, pəncərəni bərpa edir və fokusu geri qaytarır
- **Portativ Firefox Dəstəyi**: standart Firefox profili tapılmadıqda portativ Firefox-un `Data` (və ya profil) qovluğunu seçməyi təklif edir və yolu yadda saxlayır

### 2.0.2 versiyasındakı yeniliklər (**AccessTube**):
- **`yt-dlp-ejs` və `FFmpeg / FFprobe` Yeniləmə Düzəlişi**: yalnız `yt-dlp-ejs` yeniləndikdə belə `bin/ytdlp_ext` artıq `sys.path`-a qoşulur (təkrar `0.8.0 -> 0.9.0` bildirişi aradan qaldırıldı); `FFmpeg` yeniləməsi `HTTP 503` qaytaran `gyan.dev` əvəzinə birbaşa GitHub `GyanD/codexffmpeg` buraxılışlarından yüklənir
- **Başlanğıc Dialoqlarının Növbəsi və Fokus Bərpası**: proqram, `yt-dlp`, digər mühərriklər və bildiriş pəncərələri üst-üstə düşmədən növbə ilə açılır və fokus itmir; yalnız həqiqətən lazım olduqda (məs. `libmpv`) Bəli/Xeyr ilə yenidən başlatma təklif olunur
- **Təmiz YouTube Music Menyusu və Təsvir Tərcüməsi**: YouTube Music kontekst menyusunda artıq *Yalnız səs oxut* əvəzinə **Oxut** göstərilir; video təsvirində **Baxış sayı**, **Bəyənmə** və **Fəsillər** tərcümə edilib

### 2.0.1 versiyasındakı yeniliklər (**AccessTube**):
- **Nəticələr Siyahısında Tarixlərin Tərcüməsi**: `4 months ago`, `Streamed 2 days ago` kimi nisbi tarixlər bütün 9 dildə lokallaşdırılır (məs. `4 ay əvvəl`)
- **Ox Düymələri ilə Vərəq Dəyişmə**: fokus vərəq zolağında olduqda `Sol` / `Sağ` ox düymələri irəli/geri çəkmək əvəzinə vərəqləri dəyişir
- **Türkçe Haqqında və Bələdçi Mətni**: Proqram haqqında və türk dili bələdçi təsviri yeniləndi

### 2.0.0 versiyasındakı yeniliklər (**AccessTube**):
- **`AccessTube.exe` və Tam `locales` Qovluğu**: proqram `AccessTube.exe` (`AccessTube-windows-x64.zip`) kimi yığılır və bütün 9 dil faylı birbaşa `.exe` yanındakı `locales` qovluğuna yerləşdirilir
- **İki Müstəqil Vərəq (`YouTube` və `YouTube Music`)**: `Ctrl+Tab` ilə keçid; hər vərəqdə ayrı axtarış, siyahı, `Backspace` tarixçəsi, işarələmə, Sevimlilər və Tarixçə
- **YouTube Axtarış Süzgəcləri, Kanal Daxilində Axtarış və Xarici Keçidlər**: tarix/müddət/sıralama süzgəcləri, **Kanal Daxilində Axtar...**, link pəncərəsində birbaşa oxutma və TikTok kimi saytlar üçün tam `mpv` başlıq dəstəyi
- **Mahnı Sözləri, Əhval və Janrlar, İfaçı Səhifəsi və Avtoradio**: bütün siyahılarda sondan əvvəlki trekdə növbəti səhifənin avtomatik yüklənməsi və YTM siyahısı bitdikdə Avtoradio

### 1.9.6 versiyasındakı yeniliklər (**AccessTube**):
- **Yeni Ad — AccessTube**: YouTube və YouTube Music funksiyalarını birləşdirən əlçatan ad
- **Ayrı YouTube Menyusu, Canlı Yayımlar və Dinamik Başlıqlar**: YouTube bölmələri ayrı **YouTube** menyusuna keçirildi (**YouTube: Canlı Yayımlar** əlavə olundu), **Görünüş** menyusu Sıralama, Süzgəc və Axtarış tarixçəsinə fokuslanır, siyahı başlığı isə açılan bölməyə uyğun yenilənir
- **Təmiz YouTube Music Menyusu və Qiymətləndirmə**: üst **YouTube Music** menyusundan *Radio / Qarışıq Aç* çıxarıldı; YTM menyusunda uyğunsuz video bəndləri gizlədildi (adi YouTube axtarışında bütün video seçimləri qalır) və giriş edildikdə Bəyəndim/Bəyənmədim yazılarından artıq `Google` sözü silindi
- **Başlanğıcda Mühərrik Yeniləmə Təklifi**: açılışda köməkçi mühərrik yeniləmələrini yoxlayıb quraşdırmadan əvvəl istifadəçidən soruşur

### 1.9.5 versiyasındakı yeniliklər:
- **İlk Açılışda Lisenziya Razılaşması**: ilk işə salmada "OLDUĞU KİMİ" (AS IS), zəmanətdən imtina və Google hesabı məsuliyyəti pəncərəsi ("Razıyam" / "Razı deyiləm (Çıxış)"); həmçinin **Kömək → Lisenziya Razılaşması...** və **Haqqında** içində mövcuddur
- **Haqqında Pəncərəsində Qısa Təsvir**: proqramın qısa izahı və **Lisenziya Razılaşması...** düyməsi əlavə edildi
- **Shorts Kontekst Menyusu və Görünüş Menyusunun Təmizlənməsi**: **Shorts** üçün *YouTube Music: Radio / Qarışıq Aç* gizlədildi; hesab olmadan **Qiymətləndir → Bəyəndim / Bəyənmədim** deaktiv edilərək *(Google hesabı tələb olunur)* kimi işarələndi; artıq *Video Sahəsini Göstər* bəndi **Görünüş** menyusundan silindi

### 1.9.4 versiyasındakı yeniliklər:
- **Görünüş → Tövsiyələr və lentlər Alt Menyusu + Qısayollar**: **YouTube: Əsas**, ön-yükləməli **Shorts lenti** və **Oxşar videolar** əlavə edildi
- **Şərhlərdə Sıralama, Cavab və Bəyənmə**: Ən yeni / Məşhur sıralaması, şərhlərə cavab və bəyənmə
- **Pleylist Məxfiliyi və Trek Sırası**: öz pleylistlərinizdə məxfilik dəyişmə və trekləri yuxarı/aşağı köçürmə
- **Yükləmə Arxivi, Qapaq/Teq və Tarixçə Sinxronizasiyası**: yüklənmişləri keçmə, susmaya görə bağlı ID3/üz qabığı və YouTube tarixçəsi sinxronizasiyası
