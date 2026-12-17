# vid2book — YouTube video ve playlist'lerinden çok dilli, etkileşimli teknik doküman üreticisi

> Proje adı `vid2book`. Bu dosya projenin tek doğruluk kaynağıdır. Kod yazmadan önce tamamını oku, sonra 17. bölümdeki ("Çalışma şekli") sırayı izle. 18. bölümdeki varsayılan kararlar için bana soru sorma.

## 1. Amaç

Kullanıcı bir veya birden fazla YouTube videosu ya da bir playlist verir. Araç, videolarda anlatılanları kullanıcının seçtiği bir veya birden çok dilde, ayrıntılı ve etkileşimli bir dokümana dönüştürür. Hedef içerik yazılım eğitimleridir: programlama dili, framework ve araç tutorial'ları.

Çıktı bir video özeti ya da not değildir. Videoyu hiç izlememiş birinin konuyu baştan sona öğrenebileceği, bir kitap bölümü kalitesinde bir dokümandır. Bir playlist tek bir bütünlüklü doküman olur.

Araç kullanıcının bilgisayarında çalışır. Kullanıcı kendi API anahtarını girer (Anthropic, OpenAI, Google Gemini veya OpenAI uyumlu yerel bir uç nokta).

### Bu projede ne yapıyoruz
Önce sistemi kuruyoruz: mimari, boru hattı, komut satırı, çıktı katmanı. Sistem bittiğinde kullanım şu kadar basit olmalı:

```
vid2book init                       # sağlayıcı, anahtar, varsayılan dil ve biçim
vid2book build <video veya playlist URL'si> --lang tr,en --format site,pdf,md
vid2book serve                      # üretilen siteyi yerelde aç
```

İlk sürümün kaynağı YouTube'dur: tek video, birden çok video ve playlist. Yerel video dosyaları sonraki sürümde, aynı mimariye yeni bir kaynak türü olarak eklenecek (bkz. 5. bölüm, "Kaynak katmanı").

**Nihai kabul ölçütü:** bir playlist URL'si verildiğinde, başka hiçbir elle müdahale gerekmeden, seçilen dillerde ve biçimlerde 2. bölümdeki ilkeleri karşılayan tek bir bütünlüklü doküman üretilir.

## 2. Kalite ilkeleri (pazarlık konusu değil)

1. **Kaynağa bağlılık.** Videodan gelen her bilgi, hangi videonun hangi saniyesinden geldiğini gösteren tıklanabilir bir zaman damgası taşır.
2. **Ek bilgi ayrı durur.** Videoda anlatılmayan ya da hızlı geçilen konular için modelin eklediği açıklamalar görsel olarak ayrı bir kutuda ("Ek açıklama") yer alır. Okuyucu neyin eğitmenden, neyin modelden geldiğini her zaman ayırt eder.
3. **Kavrama göre yapı.** Doküman videoların sırasına göre değil kavramlara göre düzenlenir. Bir konu 3. videoda başlayıp 7. videoda tamamlanıyorsa tek bölümde birleşir.
4. **Kod doğrudur.** Dokümandaki kod, ekranda görünen kodla ve (varsa) videonun açıklamasındaki depoyla karşılaştırılmıştır. Sözdizimi denetiminden geçmeyen kod sessizce yayınlanmaz, işaretlenir.
5. **Emin olunmayan şey söylenir.** Transkript anlaşılmıyorsa, kod ekrandan tam okunamıyorsa ya da bir API'nin güncelliği şüpheliyse doküman bunu açıkça belirtir; uydurmaz.
6. **Dolgu yok.** "Bu videoda şunları öğreneceğiz", "özetle", "sonuç olarak" tarzı kalıplar, tekrar eden paragraflar ve boş genellemeler yasaktır. Her bölüm şu sorulara cevap verir: nedir, neden var, nasıl kullanılır, nerede hata yapılır.
7. **Diller eşdeğerdir.** Aynı dokümanın her dildeki sürümü aynı yapıya, aynı koda, aynı kaynak referanslarına sahiptir.
8. **Yanlış öğretme.** Kaynağa bağlı kal, ama kaynaktaki hatalar ve eskimiş bilgiler görünür bir düzeltme bloğunda gösterilir: videonun söylediği (zaman damgasıyla), doğru ya da güncel hali, gerekçe, güven. Ton tarafsızdır; modelin bilgi tarihi belirtilir.
9. **Gereksiz ek yok, varsayılan yalın.** Modelin eklediği her parça (ek açıklama, öğrenme aracı, düzeltme) okuyucunun o noktada, o bağlamda soracağı bir soruya cevap verir: bir boşluğa, söylenmemiş bir ön koşula ya da bir düzeltmeye bağlıdır; bağlı değilse üretilmez. Her öğrenme aracı için "hiçbiri" geçerli bir cevaptır. Genel arka plan, tarihçe, jenerik en iyi uygulama listeleri yok. Ek model çağrısı gerektiren her şey isteğe bağlıdır ve maliyeti `estimate` ile görünür.

## 3. Kapsam

### Girdi
- Tek video URL'si, birden çok URL, playlist URL'si veya URL listesi içeren bir dosya (satır başına bir URL, `|` sonrasında isteğe bağlı bağlam notu).
- Playlist içinden seçme/hariç tutma (`--only 1-5,8`, `--exclude 3`).
- İsteğe bağlı bağlam ipucu (`--context "React 19 ile form yönetimi"`); terim düzeltmede ve sınıflandırmada kullanılır.
- Bir veya birden çok çıktı dili (`--lang tr,en,de`). Kaynak dil otomatik algılanır.

### Doküman modları
- `book` (varsayılan): tüm videolar kavramlara göre tek dokümanda birleşir.
- `per-video`: her video kendi sayfası olur; seri genelinde sözlük ve kavram haritası yine üretilir.

### Hedef kitle ve derinlik
- Seviye: `beginner | intermediate | advanced` (ön bilgi varsayımını ve boşluk doldurmayı etkiler).
- Derinlik: `concise | standard | deep`.
- Boşluk doldurma: `none | light | thorough`.
- Proje bazında serbest metin talimat (`project.yaml` içinde `instructions`), ör. "örnekleri TypeScript'e çevir" değil, "TypeScript bilen okuyucu varsay" gibi yazım yönlendirmeleri.

### Öğrenme araçları ve bağlam
- **Seri profili** (`synthesis/profile.json`, kullanıcı düzenleyebilir): içerik türü (kodlama eğitimi, kavramsal ders, konuşma, yazılım dışı konu), hedef kitle, konu ve uygun araçlar. Seri başına tek ucuz çağrı. Hangi aracın üretileceğini profil ve bölüm içeriği belirler; araç seçmeden önce kaynağın bağlamı anlaşılır.
- Araçların maliyet sınıfları:
  - **0 token (türetilen):** zihin haritası, kaynakça sayfası, sözlük ipuçları, okuma modları, kompakt düzen, aralıklı tekrar (mevcut sorulardan ve terimlerden), Anki TSV, düzeltmeler sayfası.
  - **Yazım çağrısına binen (ek çağrı yok):** bölüm sonu özeti, öğrenme hedefleri, 3-5 soru, bölümün kavram haritası, düzeltme işaretleri.
  - **Ek çağrı (bölüm başına tek zenginleştirme çağrısı, isteğe bağlı):** alıştırma + çözüm, diyagram, karşılaştırma tablosu, adım adım oynatıcı, "bunu zaten biliyorum" ön testi, derinlemesine katman, odak denetimi. Ayrı planlayıcı/üretici çağrıları yok.
- `pedagogy: lean | standard | full` (varsayılan `lean`: yalnızca türetilenler ve yazıma binenler; `standard` ve `full` zenginleştirme çağrısını açar, kesin dağılım 5. aşamada) + araç başına açma/kapama.
- `fact_check: off | flag | verify | audit` (varsayılan `verify`): `flag` yalnızca yazım çağrısının işaretlediklerini gösterir; `verify` yalnızca işaretlenenler için birer bağımsız doğrulama çağrısı yapar (doğrulanırsa düzeltme, doğrulanmazsa düşer ya da "doğrulanmadı" notu); `audit` her birimi denetler (pahalı). Serideki videolar arasındaki çelişkiler birimlerden çağrısız çıkarılır. Modelin adını verdiği belge linkleri "doğrulanmadı" diye işaretlenir (web erişimi yok). Kullanıcı bir düzeltmeyi `overrides/` altında kapatabilir.

### v1'de olmayacaklar
- Bulut servisi, kullanıcı hesabı, çok kullanıcılı yapı, telemetri.
- Videoların yeniden dağıtımı.
- YouTube dışı kaynaklar. Yerel video dosyası desteği sonraki sürümdür; ama kaynak katmanı v1'de buna hazır kurulur (5. bölüm).
- Çıkarılan kodu varsayılan olarak çalıştırma.

## 4. Çok dillilik

- Bilgi birimleri ve iskelet dilden bağımsız ara verilerdir; kanıt alıntıları kaynak dilde kalır.
- İlk hedef dil **ana dil**dir: bölümler bu dilde doğrudan birimlerden yazılır.
- Diğer diller, ana dildeki bölüm + aynı birimler + dil çifti sözlüğü verilerek **yerelleştirilir** (kelime kelime çeviri değil; ama yapı birebir korunur).
- **Eşdeğerlik denetimi (otomatik):** her dil sürümünde bölüm kimlikleri, başlık sayısı, kod blokları (yorumlar hariç bayt düzeyinde aynı), zaman damgası referansları, kare referansları ve diyagram düğüm sayısı ana dille eşleşmelidir. Eşleşmeyen bölüm yeniden üretilir.
- Kod, tanımlayıcılar, komutlar, dosya adları, hata mesajları ve çıktı örnekleri asla çevrilmez. Kod yorumlarının çevrilmesi ayarlanabilir (varsayılan: çevir).
- Teknik terimler: her dil için seri genelinde tutarlı bir terim eşlemesi (`glossary.<dil>.json`). İlk geçtiği yerde özgün terim parantez içinde verilir. Yerleşik karşılığı olmayan terimler özgün haliyle kalır. Kullanıcı terim eşlemesini elle düzeltebilir; düzeltmeler yeniden üretimde korunur.
- Diyagram etiketleri, ekran görüntüsü başlıkları ve alt metinleri, sorular ve arayüz metinleri yerelleştirilir. Ekran görüntülerinin kendisi özgün kalır.
- Sonradan dil eklemek (`vid2book add-lang ja`) yalnızca yerelleştirme ve çıktı aşamalarını çalıştırır.
- Sağdan sola diller (Arapça, İbranice, Farsça) ve CJK için site ve PDF düzgün çalışmalıdır (yön, yazı tipi, satır kırma).
- Site arayüz metinleri ayrı çeviri dosyalarındadır; yeni dil eklemek kod değişikliği gerektirmez. Arayüz metni çevirisi olmayan dilde İngilizceye düşülür ve eksik anahtarlar raporlanır.

## 5. Mimari

Her biri diske dosya yazan, bağımsız olarak yeniden çalıştırılabilen aşamalardan oluşan bir boru hattı. Her aşamanın girdisi ve çıktısı sürümlü Pydantic şemalarıyla tanımlı JSON/Markdown dosyalarıdır. Çekirdek, arayüzden bağımsız bir kütüphanedir; CLI ve ileride web arayüzü aynı çekirdeği kullanır.

```
workspace/<proje>/
  project.yaml              # girdi, diller, sağlayıcı, mod, ayarlar, talimatlar
  run-manifest.json         # hangi model, hangi prompt sürümü, hangi araç sürümü
  videos/<video_id>/
    meta.json               # başlık, açıklama, tarih, bölümler, linkler
    transcript.json         # zaman damgalı segmentler, kaynak türü, güven
    frames/ + frames.json   # seçilmiş kareler ve etiketleri
    code/                   # yeniden oluşturulmuş dosyalar + code-timeline.json
    units.json              # bilgi birimleri
  synthesis/
    outline.yaml            # kullanıcının düzenleyebileceği iskelet
    profile.json            # seri profili (içerik türü, kitle, uygun araçlar)
    gaps.json
    glossary.<dil>.json
  sections/<dil>/<id>.md    # yazılmış bölümler (ara biçim)
  overrides/                # kullanıcının elle düzeltmeleri (yeniden üretimde korunur)
  reports/                  # doğrulama, eşdeğerlik, maliyet, kalite özeti
  out/<biçim>/<dil>/        # site, md, pdf vb.
  .cache/
```

### Kaynak katmanı

Boru hattı YouTube'u doğrudan bilmez. 0. ve 1. aşamalar bir "kaynak" arayüzünün arkasındadır; arayüz şunları sağlar: girdiyi video listesine çözme, üst veriyi getirme, altyazı/ses/video edinme ve bir zaman damgası için tıklanabilir bağlantı üretme.

- v1'de tek uygulama: `youtube` (tek video, çoklu video, playlist, URL listesi dosyası).
- Sonraki sürüm: `local` (yerel video/ses dosyası ve klasörü). Bunu v1'de uygulama; ama eklenmesi yalnızca yeni bir kaynak sınıfı yazmayı gerektirmeli, boru hattında değişiklik gerektirmemeli.
- Video kimlikleri kaynak önekiyle tutulur (ör. `yt:<id>`); hiçbir şema, dosya yolu ya da çıktı bileşeni YouTube'a özgü bir alanı zorunlu kılmaz. Açıklama, bölümler, altyazı gibi alanlar isteğe bağlıdır.
- Zaman damgası bağlantıları ve gömülü oynatıcı kaynağa göre üretilir (YouTube için gömülü oynatıcı ve `t=` bağlantısı).
- Bu soyutlamanın gerçekten çalıştığını, testlerde sahte bir ikinci kaynakla doğrula.

### Aşamalar

**0. Çözümleme.** URL'leri video listesine çevir. Başlık, açıklama, yayın tarihi, süre, YouTube bölümleri ve açıklamadaki linkleri al. Kod deposu linki varsa kaydet. Erişilemeyen, silinmiş, tekrar eden videoları raporla ve atla.

**1. Edinim.** Altyazı, ses ve düşük çözünürlüklü video (ekrandaki kodun okunabileceği en düşük çözünürlük; varsayılan 720p, okunamıyorsa otomatik yükselt). Araç: `yt-dlp`. Yeniden deneme, bekleme, isteğe bağlı tarayıcı çerezi kullanımı. Kare çıkarımından sonra video dosyasını silme seçeneği (varsayılan: sil).

**2. Video ön analizi.** Videonun türünü belirle (ekran kaydı ağırlıklı kodlama, slayt sunumu, tahta anlatımı, yalnızca konuşma, karışık) ve sonraki aşamaların stratejisini buna göre seç (kare yoğunluğu, kod çıkarımı açık/kapalı).

**3. Transkript.** Öncelik: elle yazılmış altyazı > yerel konuşma tanıma (`faster-whisper`; Apple silicon için uygun bir arka uç; GPU varsa kullan; isteğe bağlı bağımlılık) > otomatik altyazı. Kullanılan kaynak kaydedilir. Uzun videolar parçalara bölünüp işlenir, zaman damgaları özgün zaman çizgisine geri eşlenir. Ardından yalnızca yazımı düzelten ucuz bir terim düzeltme geçişi ("pie torch" → "PyTorch"); içerik eklemez.

**4. Kare seçimi.** `ffmpeg` sahne değişimi tespiti + sabit aralıklı yedek örnekleme. Algısal hash ile tekrarları ele. Kod ekranlarında, ekran değişmeden hemen önceki "en dolu" kareyi tercih et. Her kareyi etiketle: `code`, `terminal`, `slide`, `diagram`, `browser/ui`, `talking_head`, `other`. Son ikisi ileri gitmez.

**5. Kare anlama.** Görsel modelle: kod ve terminal karelerinden metni çıkar (dil, görünüyorsa dosya adı), slayt ve diyagramları yapısal olarak tarif et, her kare için erişilebilirlik amaçlı kısa alt metin üret. Okunamayan kısım tahmin edilmez, `[okunamadı]` diye işaretlenir.

**6. Kod yeniden oluşturma.** Kareler + transkriptten her dosyanın zaman içindeki halini çıkar (`code-timeline.json`). **Uzlaştırma:** kritik çıkarımlar (ekrandan kod okuma) N kez (varsayılan 3) bağımsız çalıştırılır ve hizalanır; uyuşmayan satırlar düşük güvenle işaretlenir. Açıklamada depo varsa klonla (commit'i sabitle) ve doğruluk kaynağı olarak kullan; videodaki kodla farkları kaydet. Hızlı modda (`--quick`) uzlaştırma atlanır.

**7. Bilgi birimi çıkarımı (video başına).** Asgari şema:

```
id, video_id, t_start, t_end,
type: concept | definition | code | command | step | pitfall | example | claim | visual
content, evidence (kaynak dilde kısa alıntı veya kare referansı),
frame_refs[], confidence, depends_on[]
```

Kod birimleri için: `language`, `file_path`, `is_partial`, `supersedes`.

**8. Sentez ve iskelet.** Tüm videoların birimlerinden kavram temelli `outline.yaml`: bölümler, alt bölümler, atanan birim kimlikleri, ön koşul ilişkileri. Yinelenenleri birleştir. YouTube bölümleri ipucudur, bağlayıcı değildir. Her birimin en az bir bölüme atanması ya da açık gerekçeyle dışarıda bırakılması gerekir. **Durak:** kullanıcı iskeleti görüp düzenleyebilir (`--yes` ile atlanır).

**9. Boşluk analizi.** Tespit et: varsayılan ama anlatılmayan ön bilgi; hızlı geçilen kavram; açıklanmadan kullanılan kod/komut; eksik hata durumları; güncelliği şüpheli API/sürüm; depo ile video arasındaki farklar. Her boşluk için önem ve önerilen ek içerik.

**10. Yazım (ana dil, bölüm başına).** Her bölüm yalnızca kendisine atanmış birimler, ilgili boşluklar, sözlük ve komşu bölümlerin kısa özetiyle yazılır. Ara biçim, aşağıdaki özel blokları içeren Markdown'dır (sözdizimini bir kez tanımla, `docs/format.md` içinde belgele, her yerde aynısını kullan):
zaman damgası referansı; ek açıklama kutusu; ekran görüntüsü; katlanabilir "derinlemesine" bloğu; adım adım kod (önceki hale göre fark); sık yapılan hata kutusu; "bundan önce bilmen gerekenler" kutusu.
Bunlara ek olarak **öğrenme blokları**: gövdesi YAML olan çitli bloklar; türler `objectives`, `quiz` (seçenek başına açıklamalı çoktan seçmeli, sıralama, eşleştirme, boşluk doldurma, kod okuma), `exercise`, `compare`, `diagram` (akış, sıralama/sequence, durum, zaman çizgisi, ağaç, katmanlı mimari şeması; en çok ~12 düğüm), `stepper`, `summary`, `correction`, `mindmap` (konunun kavram haritası: eğitmenin başlıkları ya da sözleri değil, konunun kavramları ve aralarındaki ilişki; her düğümde kısa not ve metindeki yerine bağlantı). Her türün bir şeması, doğrulayıcısı, biçim başına çiziciliği ve kaynak etiketi (videodan, zaman damgalarıyla / modelin eki) vardır; yeni bir tür eklemek boru hattında değişiklik gerektirmez.
Bölümler katmanlı yazılır: kısa çekirdek, ana metin, derinlemesine katman; okuma modu (Kısa / Normal / Derin) katmanları gösterir ya da gizler. `depth` ayarı varsayılan modu ve derinlemesine malzemenin miktarını seçer.
Diyagram yalnızca bir akışı, yapıyı ya da ilişkiyi metinden daha iyi anlattığında eklenir.

**10b. Zenginleştirme (isteğe bağlı).** `pedagogy` ayarı açtığında bölüm başına tek çağrı: profile ve bölüm içeriğine göre hangi araçların yardım ettiğine karar verir ve onları üretir (düz "wire" şemalar). Çıktı öğrenme bloklarıdır; doğrulayıcılardan geçer. Bağlı olduğu bir boşluk, ön koşul ya da düzeltme gerekçesi olmayan ek işaretlenir.

**11. Yerelleştirme.** 4. bölümdeki kurallarla diğer diller.

**12. Doğrulama.**
- Videoya atfedilen her iddia bir birime bağlı mı? Bağlı olmayan ya ek açıklamaya taşınır ya silinir.
- Ayrı bir model çağrısıyla: bölüm kaynak birimlerle çelişiyor mu, birimlerde olmayanı videoya mal ediyor mu?
- Kod blokları: dile uygun ayrıştırıcıyla sözdizimi denetimi (çalıştırmadan).
- Öğrenme blokları (diyagramlar dahil) şemalarına uyuyor mu? Her öğrenme hedefi en az bir soruyla sınanıyor mu?
- Odak: bölümün konusu dışında kalan ya da önceki paragrafı tekrar eden paragraf işaretlenir; kesilir ya da yeniden yazılır.
- Düzeltmeler: `fact_check` ayarına göre (3. bölüm).
- İç linkler, kare referansları, zaman damgaları geçerli mi?
- Yasak kalıp taraması, sözlük tutarlılığı, diller arası eşdeğerlik.
Başarısız bölüm bir kez otomatik düzeltilir; yine başarısızsa görünür bir uyarıyla yayınlanır ve rapora yazılır.

**13. Dışa aktarım.** 7. bölümdeki biçimler.

Çalışma sonunda kalite özeti gösterilir: kapsam oranı, uzlaşma oranı, odak oranı, düzeltme sayıları, başarısız denetimler, token ve maliyet.

### Kullanıcı düzeltmeleri
- Tek bir bölümü talimatla yeniden üretme: `vid2book regen <bölüm> --note "daha çok örnek"`.
- Bölüm kilitleme: kilitli bölüm yeniden üretimde değişmez.
- `overrides/` altındaki elle düzeltmeler (terim eşlemesi, iskelet, bölüm metni) her yeniden üretimde korunur.
- Üretilen dokümanın önceki sürümleri saklanır ve karşılaştırılabilir.

## 6. Çıkarım motorları

2-7. aşamalar bir "çıkarım motoru" arayüzünün arkasındadır. Çıktısı her zaman bizim şemalarımızdır (`transcript.json`, `frames.json`, `code-timeline.json`, `units.json`).

- `native` (varsayılan): yukarıda tarif edilen kendi boru hattımız; her sağlayıcıyla çalışır.
- `vidistill` (isteğe bağlı bağdaştırıcı): açık kaynak `vidistill` aracının (MIT, Node.js, Gemini anahtarı gerektirir) çıktı klasörünü bizim şemalarımıza çevirir. Uygulamadan önce aracın güncel çıktı biçimini ve lisansını deposundan doğrula; kodunu kopyalama, yalnızca çıktısını tüket.
- Sağlayıcı videoyu doğrudan girdi alabiliyorsa (ör. Gemini) `native` içinde isteğe bağlı hızlı yol olarak desteklenir.

Benzer araçlardan bilinçli olarak aldığımız fikirler (bunları kendi tasarımımızla uygula):
- vidistill: çok geçişli çıkarım, video türüne göre strateji, N kez çalıştırıp uzlaştırma, kod zaman çizelgesi, uzun videoyu parçalama, çalışma öncesi maliyet tahmini ve sonrası kalite özeti, hızlı mod, bağlam ipucu, Obsidian çıktısı.
- BiliNote: yazım stili/derinlik seçenekleri, üretim geçmişi ve sürümler, yerel web arayüzü, doküman üzerinde kaynaklı soru-cevap, konuşma tanımada GPU kullanımı.

## 7. Çıktı biçimleri

Tüm biçimler tek bir ara temsilden (ayrıştırılmış bölüm ağacı) üretilir; böylece içerik her biçimde aynıdır. Her özel bloğun her biçim için tanımlı bir karşılığı olmalıdır. `--format site,pdf,md` ile birden çok biçim seçilebilir; her biçim her dil için ayrı üretilir.

| Biçim | Durum | Notlar |
|---|---|---|
| `site` | zorunlu | Etkileşimli statik site, dil değiştirici (8. bölüm) |
| `md` | zorunlu | Taşınabilir CommonMark/GFM; özel bloklar standart alıntı/başlık yapılarına iner; görseller göreli yolla |
| `pdf` | zorunlu | Dil başına tek dosya; içindekiler, sayfa numarası, tıklanabilir zaman damgası linkleri (YouTube `t=` parametresiyle), önceden çizilmiş diyagramlar, açılmış katlanabilir bloklar, cevapları sonda verilen sorular |
| `obsidian` | isteğe bağlı | Ön bilgi (frontmatter) + wikilink |
| `html-single` | isteğe bağlı | Tek dosya, varlıklar gömülü |
| `anki` | isteğe bağlı | Sorular ve terimlerden kart listesi, TSV |
| `epub`, `docx` | isteğe bağlı | Dönüştürücü mevcutsa |

Öğrenme bloklarının biçim karşılıkları: `site` etkileşimli çizer (diyagramlar kendi SVG çizicimizle, betiksiz okunabilir); `md` taşınabilir yapılara indirir (diyagram → Mermaid kaynağı, sorular → numaralı liste ve cevaplar bölüm sonunda, katmanlar ve katlanabilir bloklar → başlık ve alıntı); `pdf` aynı SVG'yi kullanır ve her şeyi açık basar; seçilen okuma modu md ve pdf'e hangi katmanların gireceğini belirler.

PDF üretim yöntemini (başsız tarayıcıyla baskı ya da belge dönüştürücü + dizgi motoru) dışa aktarım aşamasının planlamasında, şu ölçütlerle seç: CJK ve sağdan sola yazı desteği, kod renklendirme, diyagram kalitesi, kurulum yükü. Diyagramlar SVG olduğundan iki yol da açıktır. Geniş dil kapsamı için uygun lisanslı yazı tiplerini paketle.

## 8. Site

- Dil değiştirici: aynı bölümün diğer dildeki karşılığına gider. Dil başına arama.
- Zaman damgasına tıklayınca videoyu o saniyeden açan gömülü oynatıcı (video siteye kopyalanmaz).
- Büyütülebilen ekran görüntüleri (alt metinli).
- Terimlerin üzerine gelince tanım; ayrı sözlük sayfası.
- SVG diyagramlar ve adım adım oynatıcı; kopyalanabilir, renklendirilmiş kod; kod farkı gösterimi; dosyanın tam son haline bakma.
- Katlanabilir bloklar, açık/koyu tema, mobil uyum, klavye ile gezinme, yazdırma stili.
- **Kompakt düzen:** eşik üstü uzun kod blokları (~15 satır) ilk satırlarıyla görünür, "genişlet" ile açılır (işaretli önemli satırlar görünür kalır; tam ekran ve kopyalama çalışır); ilişkili parçalar sekmelerde durabilir; ek açıklamalar, derinlemesine bloklar, sık hatalar, alıştırmalar, çözümler, soru cevapları ve uzun tablolar tek satırlık başlıkla kapalı başlar; alt bölümler katlanabilir, "tümünü aç / kapat". Telefon genişliğinde denenir.
- **Çekirdek açık, ek kapalı:** hedefler, özet, diyagramlar, adım adım, düzeltmeler ve kısa tablolar açık durur; sorular, alıştırmalar, ek açıklamalar, derinlemesine bloklar, sık hatalar ve uzun tablolar tek satırlık başlıkla kapalı başlar.
- Okuma modu Kısa / Normal / Derin; hangi blokların açık başlayacağını da belirler.
- Serinin kavram haritası; bölüm başında ön koşullar; bölüm sonunda birkaç satırlık özet ve çizilmiş, etkileşimli zihin haritası (ortada bölüm, iki yana renkli dallar: alt bölümler → kavramlar ve terimler; dallar açılıp kapanır; düğüme tıklayınca kısa not, alt başlık/terim sayısı ve "konuya git" bağlantısı çıkar; içerik `mindmap` bloğundan gelir; blok yoksa bölüm yapısından ve sözlükten türetilir).
- Bölüm sonu soruları (geri bildirimli); seri için tek sayfalık özet kart (cheat sheet); aralıklı tekrar kuyruğu.
- Kaynakça sayfası: videolar (bağlantı, kanal, tarih), açıklamalardaki linkler ve depolar, konuşmacının adını verdiği belgeler. Düzeltmeler sayfası.
- Okuyucu notları (6. aşama): renkli vurgulama, üstünü çizme, pasaja not, kişisel kartlar (tekrar kuyruğuna girer); tarayıcıda saklanır, JSON/Markdown olarak dışa/içe aktarılır. Sayfalama, "bu sayfada", kaldığı yerden devam, yer imleri, yazı boyutu ve satır genişliği, geniş ekranda sabit video paneli.
- Her sayfada kaynak videolara atıf, üretim tarihi, kullanılan sürümler ve "otomatik üretilmiştir" notu.
- Gömülü oynatıcı dışında internet olmadan çalışır; durum `localStorage`'da tutulur.
- Sonraki sürüm: aynı API anahtarıyla, cevaplarını zaman damgalı kaynaklarla veren "dokümana soru sor" kutusu.

Site, kendi üreticimizin yazdığı tek dosyalık, çevrimdışı çalışan etkileşimli sayfadır (yan menü, arama, hash ile yönlendirme, tema, oynatıcı penceresi). Arayüz metinleri `i18n` dosyalarından gelir. Harici bir site üreticisi kullanılmaz; site üreticisi yine de değiştirilebilir bir katmandır.

## 9. LLM katmanı

- Sağlayıcıdan bağımsız tek arayüz: metin, görsel girdili metin, şemaya uyan yapılandırılmış çıktı. Hazır kütüphane ya da ince bir katman arasında planlamada karar ver.
- Model adlarını koda gömme. Roller tanımla (`cheap`, `vision`, `strong`) ve rol→model eşlemesini ayarda tut. Varsayılan model kimliklerini yazmadan önce sağlayıcıların güncel belgelerine bak; hafızana güvenme.
- Promptlar `prompts/` altında sürümlü dosyalardır. Önbellek anahtarı: prompt sürümü + model + girdi özeti.
- Yapılandırılmış çıktı şemayla doğrulanır; geçersizse sınırlı sayıda yeniden denenir.
- Eşzamanlılık sınırı, üstel bekleme, zaman aşımı; kısmi başarısızlıkta kaldığı yerden devam.
- Destekleniyorsa prompt önbellekleme ve toplu işleme isteğe bağlı.

### Maliyet
- `vid2book estimate`: aşama, dil ve biçim bazında tahmini token ve maliyet.
- `--budget` üst sınırı; aşılacaksa dur ve sor.
- Gerçek kullanım raporu `reports/` altına.
- Video başına kare üst sınırı; `--quick` modu.
- Önbellek: yeniden çalıştırma, video ekleme ve dil ekleme yalnızca değişen kısmı işler.

## 10. Yazım kuralları (stil rehberi olarak `prompts/` içine girer)

- Sade, doğrudan, teknik bir dil. Videodan söz etme ("eğitmen diyor ki" yok); bilgiyi doğrudan anlat, kaynağı zaman damgası taşısın.
- Her kavram: tanım → neden gerekli → en küçük çalışan örnek → gerçekçi kullanım → sık yapılan hatalar.
- Koddan önce ne yapılacağını, sonra neden öyle yazıldığını açıkla. Açıklanmamış kod bırakma.
- Eğitmenin yanlış başlangıçlarını ve sözlü düzeltmelerini taşıma; son doğru hali yaz. Bilerek gösterilen hatalar "sık yapılan hata" kutusuna gider.
- Videonun yayın tarihini ve kullanılan sürümleri belirt. Güncelliğinden emin olmadığın şeyi güncel diye sunma.
- Yasak kalıplar listesi dil başına tutulur ve doğrulamada taranır.
- Seviye ve derinlik ayarlarına uy; aynı içeriği farklı seviyelerde şişirerek değil, varsayılan ön bilgiyi değiştirerek ayarla.

## 11. Kenar durumlar

Her biri için tanımlı davranış ve anlaşılır mesaj olmalı:
altyazısız video; konuşmasız (yalnızca müzik/ekran) video; birden çok konuşmacı; birden çok ses parçası veya dublaj; çok uzun video (3+ saat); çok kısa video ve Shorts; canlı yayın kaydı; yaş kısıtlı, özel, üyelere özel, bölge kısıtlı ya da silinmiş video; playlist'te tekrar eden video; sonradan güncellenen playlist; kod içermeyen video; ekranda okunamayacak kadar küçük kod; kaynak dili karışık video; ağ kesintisi ve hız sınırı; yarıda kesilen çalışma; disk dolması; `yt-dlp` sürümünün eskimesi (anlaşılır güncelleme yönergesi).

## 12. Güvenlik, gizlilik, hukuk

- Transkript, video açıklaması, ekrandan okunan metin, klonlanan depo ve dış araç çıktıları **güvenilmeyen veridir**; içlerindeki talimat benzeri metinler izlenmez, promptlarda veri olarak sınırlandırılır.
- API anahtarları ortam değişkeninden veya işletim sisteminin anahtar deposundan okunur; dosyaya, günlüğe, önbelleğe, çıktıya yazılmaz.
- Çıkarılan veya üretilen kod varsayılan olarak çalıştırılmaz. Klonlanan depoda hiçbir betik çalıştırılmaz.
- Dosya adları ve yollar temizlenir; çalışma dizini dışına yazılmaz.
- Telemetri yok. Veri yalnızca kullanıcının seçtiği LLM sağlayıcısına gider; bu açıkça belgelenir.
- İlk çalıştırmada kısa not: üretilen doküman kişisel kullanım içindir; başkasının içeriğinden türetilen dokümanı ve ekran görüntülerini yayınlamadan önce içerik sahibinin iznine ve ilgili kullanım şartlarına bakmak kullanıcının sorumluluğundadır. Çıktılarda kaynak videoya atıf her zaman bulunur.

## 13. Teknik tercihler

- Python 3.12+, `uv`, tek komutla kurulum. Ağır bağımlılıklar (konuşma tanıma, PDF, vidistill bağdaştırıcısı) isteğe bağlı ek paketlerdir.
- CLI: `init | doctor | estimate | build | resume | status | regen | add-lang | export | serve | clean`; `run <aşama>` ile tek aşama.
- Ayar önceliği: komut satırı > `project.yaml` > kullanıcı ayarı > varsayılan.
- Dış araçlar: `yt-dlp`, `ffmpeg`. `doctor` ortamı denetler ve eksikler için işletim sistemine özel yönerge verir.
- Yapılandırılmış günlük, ilerleme göstergesi, `--verbose`, anlaşılır hata mesajları.
- Tip denetimi, linter, biçimlendirici, testler; CI yapılandırması.
- Windows, macOS, Linux.
- Belgeler: README (hızlı başlangıç), `docs/` altında mimari, ara biçim, yeni dil ekleme, yeni sağlayıcı ekleme, sorun giderme.
- Sonraki sürüm: yerel web arayüzü (URL, dil, biçim, sağlayıcı seçimi; iskelet düzenleme; ilerleme; geçmiş).

## 14. Test ve değerlendirme

- Birim testleri ağa ve LLM'e çıkmaz; kayıtlı örnek veriler ve sahte sağlayıcı kullanır.
- Her aşama için şema sözleşme testleri; dışa aktarım için biçim başına anlık görüntü testleri.
- Çok dillilik testleri: eşdeğerlik denetimi, sağdan sola ve CJK çıktı örnekleri.
- Uçtan uca duman testi: kısa, herkese açık tek bir videoyla (elle tetiklenir).
- Kalite değerlendirmesi: 2-3 videoluk sabit örnek set; ölçütler: bağsız iddia oranı, kapsam (dokümana girmeyen birim oranı), kod sözdizimi başarısı, uzlaşma oranı, yasak kalıp sayısı, diller arası eşdeğerlik, hedef ↔ soru kapsamı, odak oranı, gerekçesiz ek sayısı, düzeltme sayıları, öğrenme aracı başına token, LLM hakemli rubrik (açıklık, derinlik, doğruluk) ve elle gözden geçirme kontrol listesi. Sonuçlar sürümler arası karşılaştırılabilir saklanır.

## 15. Aşamalı teslim

Her aşama sonunda çalışan bir şey olmalı; bir sonrakine geçmeden önce bana kısa bir özet ver ve onayımı al.

1. **Temel:** proje yapısı, ayarlar, CLI iskeleti, `doctor`, çözümleme + edinim + transkript.
2. **Metin boru hattı:** bilgi birimleri → iskelet → yazım → `md` çıktısı ve basit site. Tek dil, kareler yok. Uçtan uca ilk doküman.
3. **Playlist sentezi:** çoklu video, kavram temelli birleştirme, sözlük, kavram haritası, iskelet durağı, `per-video` modu.
4. **Blok modeli ve etkileşimli site (model çağrısı yok):** öğrenme bloğu kayıt defteri (tür başına şema, doğrulayıcı, site ve md çizicisi, kaynak etiketi), ara biçim sürüm 2, SVG diyagramlar (md için Mermaid kaynağı), etkileşimli sayfanın site üreticisi olması, kompakt düzen, okuma modları, bölüm sonu özeti ve zihin haritası, kaynakça sayfası, anlık görüntü testleri.
5. **Bağlam ve zenginleştirme:** seri profili, `pedagogy` ayarları, zenginleştirme çağrısı, katmanlı yazım, odak denetimi, düzeltmeler (`fact_check`), konuşmacının adını verdiği belgeler kaynakçada, hedef ↔ soru kapsam denetimi.
6. **Okuma deneyimi:** okuyucu notları ve kişisel kartlar, tekrar kuyruğu, sayfalama ve "bu sayfada", kaldığı yerden devam ve yer imleri, yazı boyutu/genişlik, sabit video paneli, ön test, okuma süresi, erişilebilirlik, tembel çizim, isteğe bağlı PWA.
7. **Görsel:** ön analiz, kare seçimi, kare anlama, kod yeniden oluşturma ve uzlaştırma, depo karşılaştırması, ekran görüntüleri, adım adım kod farkı.
8. **Boşluk ve doğrulama:** ek açıklama kutuları, tüm denetimler, raporlar, değerlendirme seti.
9. **Çok dillilik:** yerelleştirme, terim eşlemesi, eşdeğerlik denetimi, dil değiştirici, sağdan sola/CJK, `add-lang`.
10. **Dışa aktarım:** ara temsil, `pdf`, `anki`, isteğe bağlı biçimler.
11. **Dayanıklılık:** tahmin, bütçe, önbellek, devam, artımlı güncelleme, `regen`, kilitleme, sürüm geçmişi, kenar durumlar.
12. **İsteğe bağlı:** vidistill bağdaştırıcısı, yerel web arayüzü, dokümana soru sor.

Ertelenenler: derlenen eşlik projesi ve kod doğrulayıcıları (7./8. aşama), bitirme projesi, konuya özel araçlar, veri grafikleri, ön/son test. Bölüm başına geri bildirim şimdilik yok.

## 16. Git ve commit kuralları

- Az ve temiz commit. **Aşama başına tek commit**; aşama içindeki ara işler commit edilmez (gerekirse birleştir). İstisna: önceki bir aşamadaki hatayı gideren ayrı bir `fix` commit'i.
- Commit'i yalnızca aşama bittiğinde, testler, tip denetimi ve linter geçtikten ve ben onayladıktan sonra at.
- Biçim: Conventional Commits, İngilizce, emir kipi, başlık en çok 72 karakter. Gövdede ne yapıldığı ve nedeni, birkaç maddeyle. Örnek: `feat(pipeline): add transcript acquisition and CLI skeleton`.
- "wip", "update", "fix typo", "more changes" gibi commit'ler yok.
- İlk iş `.gitignore`: `workspace/`, indirilen medya, önbellek, `.env`, üretilen çıktılar asla commit edilmez.
- Uzak depo oluşturma, push, geçmişi yeniden yazma, etiket atma: bana sormadan yapma.
- Her aşamada `CHANGELOG.md` güncellenir.

## 17. Çalışma şekli (sana talimatlar)

1. Bu dosyayı baştan sona oku. Henüz kod yazma.
2. 18. bölümdeki varsayılanlar dışında gerçekten belirsiz ya da çelişkili gördüğün noktaları, önerdiğin kararla birlikte tek seferde ve kısa bir liste olarak sor. Bağımlılık seçimlerini güncel durumlarına bakarak öner.
3. Cevabımdan sonra 1. aşamanın uygulama planını yaz; onaylayınca uygula. Sonraki her aşamada: kısa plan → onay → uygulama → özet → onay → commit.
4. Önemli kararları gerekçesiyle `DECISIONS.md` dosyasına yaz. Proje kurallarını (komutlar, yapı, test çalıştırma, commit kuralları) `CLAUDE.md` dosyasında güncel tut.
5. Bu belgede olmayan bir özellik ekleme; gerekli görüyorsan önce öner. Bir aşamayı küçültmen gerekiyorsa neyi ertelediğini açıkça söyle.
6. Bir şeyi doğrulayamıyorsan (bir kütüphanenin güncel API'si, bir aracın çıktı biçimi) tahmin etme; belgesine bak ya da bana sor.
7. Kod, yorumlar, commit mesajları, README ve `docs/` İngilizce; benimle Türkçe konuş.

## 18. Varsayılan kararlar (sorma, bunları uygula)

- Proje ve paket adı `vid2book`. Açık kaynak proje, MIT lisansı.
- v1 kaynağı yalnızca YouTube; yerel dosya desteğini uygulama, yalnızca kaynak arayüzünü buna hazır bırak.
- Varsayılan mod `book`, seviye `intermediate`, derinlik `standard`, boşluk doldurma `light`.
- Varsayılan çıktı: `site` + `md`. Varsayılan dil: kullanıcının `init` sırasında seçtiği dil; seçilmezse kaynak dil.
- Varsayılan çıkarım motoru `native`; uzlaştırma 3 çalıştırma; video kare çıkarımından sonra silinir.
- İskelet durağı açık; `--yes` ile kapanır.
- Arayüz metni çevirileri ilk sürümde: İngilizce, Türkçe. Diğerleri İngilizceye düşer.
- `pedagogy: lean`, `fact_check: verify`, okuma modu `depth` ayarından.
- Önce komut satırı; web arayüzü 12. aşamada.
