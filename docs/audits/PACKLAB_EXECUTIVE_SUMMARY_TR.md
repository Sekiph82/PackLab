# PackLab – POVU 590 yetenek denetimi: yönetici özeti

Denetim tarihi: 30 Kasım 2026. Bu çalışma yalnızca denetimdir. Uygulama kodu ve `TASKS.md` değiştirilmedi.

## Tek cümleyle sonuç

PackLab, ambalajı tarayan, ölçen ve tasarlayan bağımsız bir araç olarak çalışıyor; ama ERP, FormuLab ve Brand Vault ile hiçbir bağlantısı yok ve ürettiği hiçbir ölçü henüz fiziksel olarak doğrulanmış değil.

## Denetlenen sürümler

| Depo | Commit |
|---|---|
| PackLab | `f8cf9ae1` |
| fmcg-erp-system | `9fd3abd6` |
| FormuLab | `dbe64bbe` |
| POVU-Brand-Vault | `2e910f6e` |

Yetenek listesi PackLab içindeki `docs/POVU_SOFTWARE_CAPABILITIES_590.md` dosyasından okundu. Dosyada tam 590 yetenek ve 28 alan var. ERP ve FormuLab içindeki kopyalar aynı metni taşıyor.

## Sayılar

590 yeteneğin her biri matriste tam bir kez yer alıyor ve toplam 590 ediyor.

| Durum | Adet |
|---|---:|
| IMPLEMENTED_VERIFIED (tamam ve doğrulanmış) | 0 |
| IMPLEMENTED_UNVERIFIED (kod tamam, doğrulama açık) | 2 |
| PARTIAL (kısmen var) | 14 |
| PLANNED_ONLY (yalnızca planlı) | 2 |
| MISSING (eksik) | 20 |
| EXTERNAL_ONLY | 0 |
| NOT_APPLICABLE (ambalaj mühendisliği değil) | 552 |
| UNKNOWN | 0 |
| **Toplam** | **590** |

### Kurumsal katkı

- PackLab 590 yeteneğin 38'inde rol alıyor (%6,4).
- Bunların 16'sında çalışan kod var (%2,7).
- Bu oran düşük görünür ama beklenen budur: 590 yeteneğin 570'i başka alanlara ait.

### Uzmanlık alanı kapsamı

- Ambalaj alanındaki 20 yeteneğin (076–095) 12'sinde kod var: 2'si kod olarak tamam, 10'u kısmi. 8'i eksik.
- PackLab'ın sahip olması veya paylaşması gereken 20 yeteneğin 16'sında kod var (%80). Olgunluk ortalaması 5 üzerinden 2,05.
- Hiçbir yetenek "tamam ve doğrulanmış" değil. En yüksek olgunluk puanı 4; bu puanı yalnızca tarama (077) ve fotogrametri (078) aldı, çünkü gerçek bir iPhone 16 çekiminin Studio'ya aktarılıp modele dönüştüğü kayıtlı.

## Ne çalışıyor

- iPhone ile çekim, Wi-Fi üzerinden Studio'ya aktarım, COLMAP ve OpenMVS ile 3D model.
- Scan Master, düzenlenebilir parametrik Design Model, milimetre cinsinden ölçüm ve belirsizlik hesabı.
- STEP, STL, OBJ, GLB, PLY dışa aktarımı; SVG, DXF ve PDF teknik çizim.
- Etiket bölgesi, görsel yerleştirme, etiket dieline'ı (SVG), Blender ile mockup.
- Yerel ambalaj kütüphanesi, SKU kaydı, yedekleme ve geri yükleme.

## Ne eksik

- **Entegrasyon**: ERP, FormuLab ve Brand Vault için hiçbir adaptör, ortak kimlik veya veri sözleşmesi yok. ERP tarafında da PackLab'a ait tek satır kod yok.
- **Yeni işlevler**: karton tasarımı, palet dizilimi ve konteyner yükleme hiç yok; görevi de yok.
- **Onay**: mühendislik onayı bir iş akışı olarak yok. Kullanıcı ve rol kavramı yok.
- **Kasıtlı olarak yok**: maliyet, fiyat ve para birimi. Bunlar ERP'de kalmalı.
- **Barkod, etiket uygunluğu, baskı kalitesi**: PackLab'da yok; sahibi ERP ve FormuLab olmalı.

## Entegrasyon hazırlığı

Durum: **başlanmamış**.

İyi tarafı şu: PackLab kayıtları değiştirilemez revizyonlar ve SHA-256 özetleriyle tutuyor; her ölçünün yanında ölçek yetkisi yazıyor. ERP tarafında ürün, malzeme, tedarikçi, ambalaj BOM'u, GS1 ve webhook altyapısı mevcut. Yani iki uç hazır, aradaki köprü yok.

Uyulması gereken kural: doğrulanmamış bir tarama veya mesh, ERP'de kendiliğinden onaylı üretim şartnamesi olamaz. Şu an hiçbir veri geçemediği için kural çiğnenmiyor. Köprü kurulurken yalnızca onaylı Design Model revizyonu gönderilmeli ve ERP, ölçek yetkisi doğrulanmamış ölçüyü reddetmeli.

## Yinelenen işlevler

Aynı kavram üç yerde ayrı kimlikle tutuluyor: ambalaj SKU'su, ambalaj malzemesi ve etiket görseli (PackLab, ERP, FormuLab). Ambalaj BOM'u ve ambalaj maliyeti de hem ERP'de hem FormuLab'da var. Önce sahiplik kararı verilmeli.

## Brand Vault

- Vault hazır: 27 dosyanın tamamı manifestteki SHA-256 değerleriyle eşleşti.
- ERP vault'u kullanmaya başlamış. PackLab henüz kullanmıyor; üç görev açık (`PL-POVU-VAULT-001..003`).
- PackLab'ın kendi logosu ve simgesine dokunulmadı.
- Vault deposunda README ve görev listesi "dosyalar henüz yok" diyor, oysa dosyalar yerinde. Bu çelişki düzeltilmeli.

## Fiziksel engeller

Yazılımla kapatılamazlar:

- Fabrika çalışmıyor; gerçek üretim verisi ve hat kısıtları yok.
- Kumpasla ölçülmüş referans yok; bu yüzden tüm ölçüler "doğrulanmamış".
- Kalibrasyon matının ilk baskısı yaklaşık %2 küçük çıktı; 4 Ekim 2026 kaydı reddedilmiş durumda.
- Döner tabla donanımı yok; sürücü yalnızca simülatörle çalışıyor.
- macOS ve Xcode yerelde yok; Apple imzalama kimlik bilgileri sahibine bağlı.
- Lisans ve yayın onayı açık (OpenMVS AGPL, Blender GPL dağıtımdan önce incelenmeli).

## Öneriler

1. Açık M20 görevlerini kapatın; mevcut zinciri güvenilir kılar.
2. Beş sahiplik kararını verin: ortak SKU anahtarı, görsel ana kaynağı, palet ve konteyner hesabının sahibi, onay yetkisi, fiziksel ambalaj verisinin sahibi.
3. PackLab kayıtlarına ERP kimliklerini ekleyin ve "onaylı ambalaj şartnamesi" veri sözleşmesini tanımlayın. Küçük iş, geri kalan her şey buna bağlı.
4. Brand Vault içe aktarımını yapın (`PL-POVU-VAULT-001`).
5. Donanım geldiğinde fiziksel doğruluk testini çalıştırın. Bundan önce hiçbir PackLab ölçüsünü ERP'ye "onaylı" diye göndermeyin.
6. Karton, palet ve konteyner işlevlerini iş ihtiyacına göre sıraya alın; karton önce gelir.

Ayrıntılı liste `PACKLAB_PROPOSED_BACKLOG.md` dosyasında.

## Bu denetimde yapılmayanlar

- Gerçek PackLab penceresi açılmadı. Arayüz kanıtı, pencerenin ekransız (offscreen) kurulup tüm sayfa ve düğmelerinin listelenmesinden geliyor.
- 552 kapsam dışı yeteneğin ERP veya FormuLab'da yapılıp yapılmadığı incelenmedi.
- Swift testleri ve GitHub Actions çalıştırılmadı.
- Lisansların hukuki yorumu yapılmadı.

## Çalıştırılan testler

| Paket | Sonuç |
|---|---|
| `tests/core` | 2464 geçti, 15 atlandı, 0 hata (20 dk 45 sn) |
| `tests/studio` | 611 geçti, 3 atlandı, 0 hata (9 dk 38 sn) |
