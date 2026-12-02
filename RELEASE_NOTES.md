[lang:ru]
### Что нового в версии 1.1.4:
- **Ускорен старт воспроизведения и скачивания в ~5 раз (~2 сек вместо ~12 сек)**:
  - Потоки сначала запрашиваются быстрым путём без лишнего прогона тяжёлого QuickJS-интерпретатора и cookies; если видео требует вход или JS-решение (`yt-dlp-ejs` / cookies), включается автоматический fallback
- **Мгновенная остановка предыдущего трека при нажатии Enter на другом**:
  - Если уже играет видео/аудио и вы нажимаете `Enter` на другом результате, предыдущее воспроизведение сразу останавливается, а при быстром переключении нескольких треков старые фоновые запросы больше не перебивают новый

[lang:tr]
### Sürüm 1.1.4 yenilikleri:
- **Oynatma ve indirme başlangıcı ~5 kat hızlandırıldı (~12 sn yerine ~2 sn)**:
  - Akışlar önce QuickJS / çerez gecikmesi olmadan hızlı yoldan çözülür; yaş sınırı veya JS doğrulaması gereken videolarda otomatik olarak tam moda geçer
- **Başka bir öğede Enter'a basıldığında önceki oynatma anında durdurulur** ve ardışık seçimlerde eski isteklerin yenisinin önüne geçmesi engellendi

[lang:en]
### What's new in v1.1.4:
- **~5x faster playback & download startup (~2s vs ~12s)**:
  - Stream URLs resolve via a fast path first without slow QuickJS bytecode interpretation, with automatic fallback to `cookies.txt` + `yt-dlp-ejs` when a video requires authentication or JS challenges
- **Immediate stop on new Enter**: pressing Enter on another item stops any currently playing track right away and ignores stale background fetches

[lang:az]
### 1.1.4 versiyasındakı yeniliklər:
- **Oxutma və yükləmə başlanğıcı ~5 dəfə sürətləndirildi (~12 san əvəzinə ~2 san)**:
  - Axınlar əvvəlcə QuickJS / cookies gecikməsi olmadan sürətli üsulla açılır; yaş və ya JS doğrulaması tələb edən videolarda avtomatik tam rejim işə düşür
- **Digər elementdə Enter basıldıqda əvvəlki oxutma dərhal dayandırılır** və sürətli keçidlərdə köhnə sorğuların yenisini əvəzləməsinin qarşısı alındı
