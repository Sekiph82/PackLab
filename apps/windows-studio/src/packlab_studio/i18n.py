"""Small dict-based English/Turkish UI translation (PL-0464).

English source text is the key. Technical audit identifiers (status codes such as
DEFERRED_OWNER_VALIDATION, units such as mm_unverified) stay verbatim inside the Turkish
strings, followed by a plain-language explanation. Language is chosen once at startup.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QDockWidget,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMenu,
    QWidget,
)

LANGUAGES = {"en": "English", "tr": "Türkçe"}
SETTINGS_KEY = "ui/language"
_current = "en"


def set_language(code: object) -> str:
    global _current
    _current = str(code) if str(code) in LANGUAGES else "en"
    return _current


def language() -> str:
    return _current


def tr(text: str) -> str:
    """Translate an English UI string; unknown strings stay as they are."""
    if _current == "tr":
        return TURKISH.get(text, text)
    return text


def translate_widget_tree(root: QWidget) -> None:
    """Translate static texts of an already-built widget tree in place (Turkish only)."""
    if _current == "en":
        return
    for button in root.findChildren(QAbstractButton):
        button.setText(tr(button.text()))
    for label in root.findChildren(QLabel):
        label.setText(tr(label.text()))
    for group in root.findChildren(QGroupBox):
        group.setTitle(tr(group.title()))
    for line in root.findChildren(QLineEdit):
        line.setPlaceholderText(tr(line.placeholderText()))
    for combo in root.findChildren(QComboBox):
        combo.setPlaceholderText(tr(combo.placeholderText()))
        for index in range(combo.count()):  # item data (the logic key) is unchanged
            combo.setItemText(index, tr(combo.itemText(index)))
    for dock in root.findChildren(QDockWidget):
        dock.setWindowTitle(tr(dock.windowTitle()))
    for menu in root.findChildren(QMenu):
        menu.setTitle(tr(menu.title()))
        for action in menu.actions():
            action.setText(tr(action.text()))


_SCALE_NOTE = "mm_unverified = milimetre, henüz fiziksel olarak doğrulanmadı"
_DEFERRED = "DEFERRED_OWNER_VALIDATION = sahip doğrulaması bekleniyor"

TURKISH: dict[str, str] = {
    # Navigation and page headers
    "Packaging Library": "Ambalaj Kütüphanesi",
    "Browse, search and manage your saved packaging designs (SKUs).": (
        "Kayıtlı ambalaj tasarımlarınıza (SKU = stok kodu) göz atın, arayın ve yönetin."
    ),
    "Capture Inbox": "Tarama Gelen Kutusu",
    "Receive scans from the iPhone or import a .packscan file.": (
        "iPhone'dan gelen taramaları alın veya bir .packscan dosyası içe aktarın."
    ),
    "Build 3D Model": "3B Model Oluştur",
    "Turn the photos of an imported scan into a 3D model (COLMAP / OpenMVS).": (
        "İçe aktarılan taramanın fotoğraflarından 3B model oluşturun (COLMAP / OpenMVS)."
    ),
    "Promote a cleaned scan to Scan Master, the measured reference copy of the real object.": (
        "Temizlenmiş taramayı Scan Master'a yükseltin: gerçek nesnenin ölçülmüş referans kopyası."
    ),
    "Mask Correction": "Maske Düzeltme",
    "Fix the object outline in a photo by painting or erasing pixels.": (
        "Fotoğraftaki nesne sınırını pikselleri boyayarak veya silerek düzeltin."
    ),
    "Exports": "Dışa Aktarım",
    "Save the Scan Master or Design Model as engineering files.": (
        "Scan Master'ı veya Tasarım Modelini (Design Model) mühendislik dosyası olarak kaydedin."
    ),
    "Settings": "Ayarlar",
    "Language, automatic model building, reconstruction engines and version details.": (
        "Dil, otomatik model oluşturma, 3B yeniden yapılandırma motorları ve sürüm bilgisi."
    ),
    "Model Viewer": "Model Görüntüleyici",
    "Look at a built 3D model: drag to rotate, right-drag to pan, wheel to zoom.": (
        "Oluşturulan 3B modeli inceleyin: döndürmek için sürükleyin, kaydırmak için sağ "
        "tuşla sürükleyin, yakınlaştırmak için tekerleği kullanın."
    ),
    "Measure & Design": "Ölç ve Tasarla",
    "Isolate the object, set real-world scale, measure it and create a Design Model.": (
        "Nesneyi ayırın, gerçek ölçeği ayarlayın, ölçün ve Tasarım Modeli (Design Model) oluşturun."
    ),
    "Labels": "Etiketler",
    "Place label zones and artwork on the Design Model and render mockups.": (
        "Tasarım Modeli üzerine etiket alanları ve baskı görselleri yerleştirin, "
        "önizleme oluşturun."
    ),
    "Package Families": "Ambalaj Aileleri",
    "Create size and closure variants from parametric package family templates.": (
        "Parametrik ambalaj ailesi şablonlarından boyut ve kapak varyantları oluşturun."
    ),
    # Menus, docks, window
    "&File": "&Dosya",
    "&Edit": "Dü&zen",
    "&View": "&Görünüm",
    "&Help": "&Yardım",
    "&New Project…": "&Yeni Proje…",
    "&Open Project…": "Proje &Aç…",
    "Open &Recent": "&Son Açılanlar",
    "&Close Project": "Projeyi &Kapat",
    "&Portability report…": "&Taşınabilirlik raporu…",
    "E&xit": "Çı&kış",
    "&Undo selection": "Seçimi &geri al",
    "&Redo selection": "Seçimi &yinele",
    "Create &diagnostic bundle": "&Tanılama paketi oluştur",
    "&About PackLab": "PackLab &hakkında",
    "&Language": "&Dil",
    "&Appearance": "Gö&rünüm teması",
    "Appearance": "Görünüm teması",
    "Follow Windows": "Windows'u izle",
    "Light": "Açık tema",
    "Dark": "Koyu tema",
    "Scene / Objects": "Sahne / Nesneler",
    "Design": "Tasarım",
    "Production": "Üretim",
    "App": "Uygulama",
    "{count} job running": "{count} iş çalışıyor",
    "{count} jobs running": "{count} iş çalışıyor",
    "Show or hide the Jobs panel.": "İşler panelini göster veya gizle.",
    "Jobs / Activity": "İşler / Etkinlik",
    "Jobs (idle)": "İşler (boşta)",
    "Jobs ({count} running)": "İşler ({count} çalışıyor)",
    "Language": "Dil",
    "Language changes apply after restarting PackLab Studio.": (
        "Dil değişikliği PackLab Studio yeniden başlatıldığında uygulanır."
    ),
    # Capture Inbox
    "Receive scans": "Tarama al",
    "Receiving…": "Alınıyor…",
    "Receiving on {address} — scan the QR code in the iPhone app.": (
        "{address} üzerinden alınıyor — iPhone uygulamasında QR kodunu okutun."
    ),
    "If Windows asks, allow PackLab on private networks.": (
        "Windows sorarsa PackLab'e özel ağlarda izin verin."
    ),
    "Not receiving.": "Alım kapalı.",
    "Receiver stopped.": "Alıcı durduruldu.",
    "Pairing code: {code}": "Eşleştirme kodu: {code}",
    "Address: {address}": "Adres: {address}",
    "The code refreshes automatically.": "Kod otomatik olarak yenilenir.",
    "paired {when}": "eşleşme {when}",
    "last seen {when}": "son görülme {when}",
    "never": "hiç",
    "Scan from {model}": "{model} taraması",
    "Scan": "Tarama",
    "Photos: {count}": "Fotoğraf: {count}",
    "iPhone Wi-Fi": "iPhone Wi-Fi",
    "File": "Dosya",
    "Start receiving and select a paired phone to control its capture.": (
        "Telefonun çekimini yönetmek için alımı başlatın ve eşleşmiş bir telefon seçin."
    ),
    "Phone not connected. On the iPhone start a scan and turn on Allow PackLab to trigger "
    "captures.": (
        "Telefon bağlı değil. iPhone'da bir tarama başlatın ve \"Allow PackLab to trigger "
        'captures" seçeneğini açın.'
    ),
    "Phone connected, no active scan.": "Telefon bağlı, etkin tarama yok.",
    # Page-level fixes (F7-F16)
    "{label}: working, this can take up to a minute…": (
        "{label}: çalışıyor, bu işlem bir dakika kadar sürebilir…"
    ),
    "No photo mask is waiting for correction. A correction session opens here when the "
    "automatic object mask of a photo needs fixing. To keep only the object of a built 3D "
    "model, use Measure & Design > 1. Isolate object.": (
        "Düzeltme bekleyen fotoğraf maskesi yok. Bir fotoğrafın otomatik nesne maskesinin "
        "düzeltilmesi gerektiğinde düzeltme oturumu burada açılır. Oluşturulan 3B modelde "
        "yalnızca nesneyi bırakmak için Ölç ve Tasarla > 1. Nesneyi ayır adımını kullanın."
    ),
    "Open Measure && Design": "Ölç ve Tasarla'yı aç",
    # ---- PL-0524 neck finish / closure (Measure & Design) - keep this block contiguous ----
    "Neck finish / closure…": "Boyun bitişi / kapak dişi…",
    "Neck finish / closure": "Boyun bitişi / kapak dişi",
    "Neck finish / closure attached": "Boyun bitişi / kapak dişi eklendi",
    "Attach STEP reference…": "STEP referansı ekle…",
    "Attach STEP reference": "STEP referansı ekle",
    "reading the STEP file": "STEP dosyası okunuyor",
    "open a project first": "önce bir proje açın",
    "save a Design Model revision first": "önce bir Design Model revizyonu kaydedin",
    # PL-0488 interior from weighing
    "Interior from weighing…": "Tartımdan iç hacim…",
    "Interior from weighing": "Tartımdan iç hacim",
    "computing the interior": "iç hacim hesaplanıyor",
    "Interior from weighing: the stored result is unreadable.": (
        "Tartımdan iç hacim: kayıtlı sonuç okunamıyor."
    ),
    # PL-0488 (b) neck finish against the owner's own catalogue
    "Match neck to catalogue…": "Boynu kataloğumla eşleştir…",
    "Neck finish": "Ağız ölçüsü (boyun)",
    "matching the neck": "boyun eşleştiriliyor",
    "Neck finish: the stored result is unreadable.": ("Ağız ölçüsü: kayıtlı sonuç okunamıyor."),
    "T (mm)": "T (mm)",
    "H (mm)": "H (mm)",
    "Source (datasheet)": "Kaynak (teknik föy)",
    "Add row": "Satır ekle",
    "Enter the neck finishes you use, copied from their datasheets: T is the thread "
    "outside diameter, H the height from the top of the neck down to the support "
    "ring or shoulder, both in mm. The saved Design Model's neck is matched against "
    "them; the result is derived from the fit, never measured.": (
        "Kullandığınız ağız ölçülerini teknik föylerinden girin: T diş dış çapı, H boyun "
        "üstünden destek halkasına ya da omuza kadar olan yükseklik, ikisi de mm. Kayıtlı "
        "Design Model'in boynu bunlarla eşleştirilir; sonuç fitten türetilir, ölçülmez."
    ),
    "Neck finish (DERIVED from the fitted Design Model, not measured): T {t:.1f} mm, "
    "H {h:.1f} mm": (
        "Ağız ölçüsü (fit edilmiş Design Model'den TÜRETİLMİŞ, ölçülmedi): T {t:.1f} mm, "
        "H {h:.1f} mm"
    ),
    "matches {name} (T {dt:+.1f} mm, H {dh:+.1f} mm)": (
        "{name} ile eşleşiyor (T {dt:+.1f} mm, H {dh:+.1f} mm)"
    ),
    "ambiguous: {first} or {second}; check the neck with a caliper": (
        "belirsiz: {first} ya da {second}; boynu kumpasla kontrol edin"
    ),
    "no finish in your catalogue within ±{tt:.1f} mm T / ±{th:.1f} mm H; nearest {name}": (
        "kataloğunuzda ±{tt:.1f} mm T / ±{th:.1f} mm H içinde ağız yok; en yakını {name}"
    ),
    "Own density": "Kendi yoğunluğum",
    "Density": "Yoğunluk",
    "Empty mass": "Boş ağırlık",
    "Mass filled with water to the brim": "Ağzına kadar suyla dolu ağırlık",
    "Weigh the part empty, clean and dry, without cap or label; then fill it with "
    "water to the brim and weigh again. The interior is derived from these "
    "weighings and the saved Design Model, never measured.": (
        "Parçayı boş, temiz ve kuru, kapaksız ve etiketsiz tartın; sonra ağzına kadar suyla "
        "doldurup yeniden tartın. İç hacim bu tartımlardan ve kayıtlı Design Model'den "
        "türetilir, ölçülmez."
    ),
    "Interior from weighing (DERIVED, not measured): {inner:.1f} ml inside; mean wall "
    "{wall:.2f} mm ({material}, {density:g} g/cm³); the outer model holds {cavity:.1f} ml "
    "besides the wall ({mismatch:+.1%})": (
        "Tartımdan iç hacim (TÜRETİLMİŞ, ölçülmedi): içi {inner:.1f} ml; ortalama et "
        "kalınlığı {wall:.2f} mm ({material}, {density:g} g/cm³); dış model, et dışında "
        "{cavity:.1f} ml alıyor ({mismatch:+.1%})"
    ),
    "{name} kept with the Design Model; {size} mm as declared by the file "
    "(not measured by PackLab)": (
        "{name} Design Model ile birlikte saklandı; {size} mm dosyanın bildirdiği ölçü "
        "(PackLab ölçmedi)"
    ),
    "The project's saved Design Model is not open in this editor. "
    "4. Fit Design Model makes a new automatic fit from the Scan Master and saves "
    "it as a new revision; edits of the saved one are not carried over.": (
        "Projenin kayıtlı Tasarım Modeli bu düzenleyicide açık değil. "
        "4. Tasarım Modelini oturt, Scan Master'dan yeni bir otomatik oturtma yapar ve "
        "yeni bir revizyon olarak kaydeder; kayıtlı modeldeki düzenlemeler aktarılmaz."
    ),
    "The project's saved Design Model is a standalone design (no Scan Master): "
    "edit it on Package Families.": (
        "Projenin kayıtlı Tasarım Modeli bağımsız bir tasarım (Scan Master yok): "
        "Ambalaj Aileleri sayfasında düzenleyin."
    ),
    "The project's saved Design Model cannot be read (see above).": (
        "Projenin kayıtlı Tasarım Modeli okunamıyor (yukarıya bakın)."
    ),
    "Diameter / width (long side)": "Çap / genişlik (uzun kenar)",
    "Depth (short side, non-round only)": (
        "Derinlik (kısa kenar; yalnızca yuvarlak olmayanlar için)"
    ),
    "No Design Model yet: fit one first (4. Fit Design Model).": (
        "Henüz Tasarım Modeli yok: önce bir tane oturtun (4. Tasarım Modelini oturt)."
    ),
    "Only available for round (revolved) bodies; this Design Model is non-round "
    "(lofted). Fit a round Design Model first.": (
        "Yalnızca yuvarlak (dönel) gövdelerde kullanılabilir; bu Tasarım Modeli yuvarlak "
        "değil (loft). Önce yuvarlak bir Tasarım Modeli oturtun."
    ),
    "T - thread crest diameter": "T - diş tepe çapı",
    "E - thread root diameter": "E - diş dip çapı",
    "I - bore diameter": "I - ağız iç çapı",
    "H - finish height": "H - boyun bitişi yüksekliği",
    "S - top to thread start": "S - üstten diş başlangıcına",
    "Pitch": "Hatve",
    "Turns": "Tur sayısı",
    "Flank angle": "Diş yanak açısı",
    "Seal land width": "Sızdırmazlık yüzeyi genişliği",
    "Seal diameter": "Sızdırmazlık çapı",
    "Thread starts": "Diş ağzı sayısı",
    "Cap thread (optional)": "Kapak dişi (isteğe bağlı)",
    "Cap major diameter": "Kapak diş dış çapı",
    "Cap minor diameter": "Kapak diş iç çapı",
    "Cap pitch": "Kapak hatvesi",
    "mm_unverified, not for mould use": (
        "mm_unverified (milimetre, henüz doğrulanmadı), kalıp için kullanılamaz"
    ),
    "Attach to Design Model": "Design Model'e ekle",
    "Export thread geometry (STEP + GLB)…": "Diş geometrisini dışa aktar (STEP + GLB)…",
    "Export closure thread to folder": "Kapak dişini klasöre aktar",
    "No closure thread on this Design Model yet.": "Bu Design Model'de henüz kapak dişi yok.",
    "Stale codes: ": "Eskime kodları: ",
    "none": "yok",
    "Refused: ": "Reddedildi: ",
    "Fit status: ": "Oturma durumu: ",
    "Fit codes: ": "Oturma kodları: ",
    "Review codes: ": "İnceleme kodları: ",
    "Exported: ": "Dışa aktarıldı: ",
    "not saved yet (Save Design Model revision)": (
        "henüz kaydedilmedi (Design Model revizyonunu kaydet)"
    ),
    # ---- end PL-0524 block ----
    "In plain words: these files have not been checked against the real object yet. Do not "
    "use them for moulds or production.": (
        "Kısacası: bu dosyalar henüz gerçek nesneyle karşılaştırılmadı. Kalıp veya üretim "
        "için kullanmayın."
    ),
    "No format: nothing to export yet": "Biçim yok: henüz dışa aktarılacak bir şey yok",
    "Nothing to export yet: build a 3D model, then promote it to Scan Master in Measure & "
    "Design.": (
        "Henüz dışa aktarılacak bir şey yok: 3B model oluşturun, ardından Ölç ve Tasarla'da "
        "Scan Master'a yükseltin."
    ),
    "Nothing to export yet: open a Design Model on the Labels page, or create one in Measure "
    "& Design or Package Families.": (
        "Henüz dışa aktarılacak bir şey yok: Etiketler sayfasında bir Tasarım Modeli açın veya "
        "Ölç ve Tasarla ya da Ambalaj Aileleri'nde oluşturun."
    ),
    "Open a Design Model (Labels page) or promote a Scan Master in the project first.": (
        "Önce bir Tasarım Modeli açın (Etiketler sayfası) veya projede bir Scan Master yükseltin."
    ),
    "Select a packaging asset in the list first.": "Önce listeden bir ambalaj varlığı seçin.",
    "The library is empty: add an asset first.": "Kütüphane boş: önce bir varlık ekleyin.",
    "Scan Master is the official measured copy of the real object that later designs refer "
    "to. Promote the cleaned object you selected in Measure & Design. Your name and reason "
    "are stored in the audit history.": (
        "Scan Master, sonraki tasarımların dayandığı, gerçek nesnenin resmi ölçülmüş "
        "kopyasıdır. Ölç ve Tasarla'da seçtiğiniz temizlenmiş nesneyi yükseltin. Adınız ve "
        "gerekçeniz denetim geçmişine kaydedilir."
    ),
    "In plain words: the dimensions are not yet confirmed on the physical object and the "
    "model must not be used to make moulds.": (
        "Kısacası: ölçüler henüz fiziksel nesne üzerinde doğrulanmadı ve model kalıp yapımında "
        "kullanılmamalıdır."
    ),
    "Your name": "Adınız",
    "e.g. your name": "ör. adınız",
    "e.g. Cleaned jar scan, scale checked on the mat": (
        "ör. Temizlenmiş kavanoz taraması, ölçek matta kontrol edildi"
    ),
    "Build selected scan": "Seçili taramadan model oluştur",
    "Delete scan": "Taramayı sil",
    # PL-0532: capture station faults
    "Stop station": "İstasyonu durdur",
    "Emergency stop of the capture station (Pause key on any page).": "Çekim istasyonunun acil durdurması (her sayfada Pause tuşu).",
    "The audit log cannot be written ({error}); the run goes on.": "Denetim günlüğü yazılamıyor ({error}); çekim sürüyor.",
    "A unit's Bluetooth link was lost or the unit is off. Check its power and distance; Recover connects it again.": "Bir ünitenin Bluetooth bağlantısı koptu ya da ünite kapalı. Gücünü ve uzaklığını kontrol edin; Kurtar yeniden bağlar.",
    "The edelkrone link reported an error. Check the units' power and distance, then Recover.": "edelkrone bağlantısı bir hata bildirdi. Ünitelerin gücünü ve uzaklığını kontrol edin, sonra Kurtar'a basın.",
    "A unit no longer trusts its position (moved by hand or restarted). Home it in the edelkrone app, close the app, then Recover.": "Bir ünite konumundan artık emin değil (elle oynatıldı ya da yeniden başladı). edelkrone uygulamasında sıfır konumuna getirin, uygulamayı kapatın, sonra Kurtar'a basın.",
    "The arm's position cannot be read. Check the jib and head are on and connected, then Recover.": "Kolun konumu okunamıyor. Jib ve kafanın açık ve bağlı olduğunu kontrol edin, sonra Kurtar'a basın.",
    "A unit was not found. Check that it is on and near the PC; Recover connects it again.": "Bir ünite bulunamadı. Açık ve bilgisayara yakın olduğunu kontrol edin; Kurtar yeniden bağlar.",
    "A unit did not answer in time. Check its power and distance; Recover connects it again.": "Bir ünite zamanında yanıt vermedi. Gücünü ve uzaklığını kontrol edin; Kurtar yeniden bağlar.",
    "Another program (the edelkrone app) holds a unit. Close it, then Recover.": "Bir üniteyi başka bir program (edelkrone uygulaması) tutuyor. Onu kapatın, sonra Kurtar'a basın.",
    "A unit did not finish its move in time. Check that nothing blocks it.": "Bir ünite hareketini zamanında bitirmedi. Önünde engel olmadığını kontrol edin.",
    "A unit stopped away from its target (blocked or slipping). Check the station.": "Bir ünite hedefinden uzakta durdu (engellendi ya da kaydı). İstasyonu kontrol edin.",
    "The units no longer form the expected set. Recover connects them again.": "Üniteler artık beklenen seti oluşturmuyor. Kurtar onları yeniden bağlar.",
    "A unit's battery is low. Change or charge it, or use the mains adapter, then Recover.": "Bir ünitenin pili zayıf. Değiştirin ya da şarj edin veya şebeke adaptörünü kullanın, sonra Kurtar'a basın.",
    "The turntable stopped with a fault. Check the platter and the load, then Recover.": "Döner tabla bir arızayla durdu. Tablayı ve yükü kontrol edin, sonra Kurtar'a basın.",
    "The arm is too far from its planned position to move back safely. Move it by hand near the planned position (or park), then Recover.": "Kol, güvenle geri dönemeyecek kadar planlanan konumundan uzakta. Elle planlanan konuma (ya da park konumuna) yaklaştırın, sonra Kurtar'a basın.",
    # PL-0531: Capture Station page
    "Emergency stop requested: waiting for the current step to end.": "Acil durdurma istendi: geçerli adımın bitmesi bekleniyor.",
    "The station is stopped: Recover first, then connect.": "İstasyon durduruldu: önce Kurtar'a basın, sonra bağlanın.",
    "(dry run, no photos)": "(kuru çalışma, fotoğraf yok)",
    "All moves done": "Tüm hareketler bitti",
    "All {count} shots are reachable; the closest pass is {mm} mm from the product.": "{count} çekimin hepsine ulaşılabiliyor; en yakın geçiş üründen {mm} mm uzakta.",
    "Camera make": "Kamera markası",
    "Camera model": "Kamera modeli",
    "Camera through digiCamControl (photo folder)": "digiCamControl ile kamera (fotoğraf klasörü)",
    "CameraControlRemoteCmd.exe (optional)": "CameraControlRemoteCmd.exe (isteğe bağlı)",
    "Capture Station": "Çekim İstasyonu",
    "Check reachability": "Ulaşılabilirliği denetle",
    "Choose the camera's photo folder first.": "Önce kameranın fotoğraf klasörünü seçin.",
    "Choose...": "Seç...",
    "Connect": "Bağlan",
    "Connected: simulated arm and turntable, {camera}.": "Bağlandı: simüle kol ve döner tabla, {camera}.",
    "Devices": "Cihazlar",
    "Dry run": "Kuru çalışma",
    "EMERGENCY STOP": "ACİL DURDUR",
    "Emergency stop: the units are stopped. Check the station, then Recover.": "Acil durdurma: üniteler durdu. İstasyonu kontrol edin, sonra Kurtar'a basın.",
    "Failed: {error}": "Başarısız: {error}",
    "Fault: the units are stopped ({code}). Fix the cause, then Recover.": "Arıza: üniteler durdu ({code}). Nedeni giderin, sonra Kurtar'a basın.",
    "Finish to Capture Inbox": "Bitir, Inbox'a gönder",
    "Finish with missing shots": "Eksik çekimlerle bitir",
    "Finished: the scan is in Capture Inbox.": "Bitti: tarama Capture Inbox'ta.",
    "Home": "Başlangıca al",
    "Not reachable: {code} {shot}": "Ulaşılamıyor: {code} {shot}",
    "Pause": "Duraklat",
    "Paused": "Duraklatıldı",
    "Photo folder": "Fotoğraf klasörü",
    "Photo folder of the camera": "Kameranın fotoğraf klasörü",
    "Product height (approximate)": "Ürün yüksekliği (yaklaşık)",
    "Product radius (approximate)": "Ürün yarıçapı (yaklaşık)",
    "Ready: connect, check the setup, then Home.": "Hazır: bağlanın, kurulumu denetleyin, sonra Başlangıca al'a basın.",
    "Real devices are off. They are switched on with PACKLAB_CAPTURE_STATION_ENABLED=true once the station is bought.": "Gerçek cihazlar kapalı. İstasyon alındığında PACKLAB_CAPTURE_STATION_ENABLED=true ile açılır.",
    "Recipe": "Reçete",
    "Recover": "Kurtar",
    "Refused: {code}": "Reddedildi: {code}",
    "Resume": "Devam et",
    "Retry failed shot": "Çekimi yinele",
    "Rig": "Rig",
    "Run": "Çalıştır",
    "Run the automatic photo station: connect, check, take the 81 photos, send to Capture Inbox.": "Otomatik fotoğraf istasyonunu çalıştırın: bağlanın, denetleyin, 81 fotoğrafı çekin, Capture Inbox'a gönderin.",
    "Running": "Çalışıyor",
    "Simulated camera (SYNTHETIC pictures)": "Simüle kamera (SENTETİK resimler)",
    "Simulated station (SYNTHETIC, no device moves)": "Simüle istasyon (SENTETİK, hiçbir cihaz hareket etmez)",
    "Start": "Başlat",
    "Station profile": "İstasyon profili",
    "Stop": "Durdur",
    "Stopped": "Durduruldu",
    "The Emergency stop button (or Esc / Space on this page, Pause on any page) is a software stop: the units stop within about 1.3 s. The power switch of the rig is the real emergency stop; keep it within reach.": "Acil durdur düğmesi (ya da bu sayfada Esc / Boşluk, her sayfada Pause) yazılımsal bir durdurmadır: üniteler yaklaşık 1,3 sn içinde durur. Asıl acil durdurma rig'in güç anahtarıdır; elinizin altında tutun.",
    "The camera cannot be used: {code}": "Kamera kullanılamıyor: {code}",
    "The real rig needs its measured station profile (jib and head geometry, platter centre), made on the rig in PL-0533. Until then only the simulated station runs.": "Gerçek rig için ölçülmüş istasyon profili (jib ve kafa geometrisi, tabla merkezi) gerekir; PL-0533'te rig üzerinde yapılır. O zamana kadar yalnızca simüle istasyon çalışır.",
    "Top": "Üst",
    "digiCamControl": "digiCamControl",
    "edelkrone rig (JibPLUS v2, HeadPLUS v3, HeadONE)": "edelkrone rig (JibPLUS v2, HeadPLUS v3, HeadONE)",
    "not measured yet (PL-0533)": "henüz ölçülmedi (PL-0533)",
    "shots": "çekim",
    "{done} of {total} shots": "{total} çekimden {done} tanesi",
    "{missing} of {total} shots are missing or failed. Finish anyway? The build will ask again before building a partial set.": "{total} çekimden {missing} tanesi eksik ya da başarısız. Yine de bitirilsin mi? Model oluşturma, eksik seti oluşturmadan önce yeniden soracak.",
    "{source}: a made-up rig, not the real one": "{source}: uydurma bir rig, gerçeği değil",
    # PL-0530: capture-station builds
    "Build a partial station run": "Eksik istasyon çekimini oluştur",
    "This capture-station run has missing, failed or skipped shots ({detail}). Build it only if the partial set is acceptable; the acceptance is recorded.": "Bu çekim istasyonu koşusunda eksik, başarısız ya da atlanan çekimler var ({detail}). Yalnızca eksik set kabul edilebilirse oluşturun; kabul kayda geçer.",
    "No object mask could be made for {detail}: a fixed camera and a turning object make the background match itself. Put a plain backdrop round the product, or add masks to the package.": "{detail} için nesne maskesi yapılamadı: sabit kamera ve dönen nesne arka planı kendisiyle eşleştirir. Ürünün çevresine düz bir fon koyun ya da pakete maske ekleyin.",
    "{count} photo(s)": "{count} fotoğraf",
    "the photo cannot be read": "fotoğraf okunamıyor",
    "the photo is too small or not a colour picture": "fotoğraf çok küçük ya da renkli değil",
    "no plain backdrop found round the picture edge": "resmin kenarında düz bir fon bulunamadı",
    "no object found in front of the backdrop": "fonun önünde nesne bulunamadı",
    "the object fills the picture; the backdrop was not found": "nesne resmi dolduruyor; fon bulunamadı",
    "the mask cannot be encoded": "maske kaydedilemiyor",
    "the mask cannot be read": "maske okunamıyor",
    "the mask is not the size of its photo": "maske fotoğrafıyla aynı boyutta değil",
    "the masks need one shared camera": "maskeler için tek bir ortak kamera gerekir",
    "the camera model cannot be read": "kamera modeli okunamıyor",
    "The station masks cannot be prepared for the dense stage ({error}); the build stops.": "İstasyon maskeleri yoğun aşama için hazırlanamıyor ({error}); oluşturma durduruldu.",
    "the object runs along most of the picture edge": "nesne resmin kenarının çoğu boyunca uzanıyor",
    "the mask is not the size of the photo": "maske fotoğrafla aynı boyutta değil",
    "HEIC photos need a mask in the package": "HEIC fotoğrafların maskesi pakette olmalı",
    "the corrected masks ({error})": "düzeltilmiş maskeler ({error})",
    "the corrected mask changed since it was saved": "düzeltilmiş maske kaydedildikten sonra değişmiş",
    "the corrected mask is missing": "düzeltilmiş maske eksik",
    "the corrected mask has no object left": "düzeltilmiş maskede nesne kalmamış",
    "the photo path is not a package photo": "fotoğraf yolu bir paket fotoğrafı değil",
    "this scan is not a capture-station run": "bu tarama bir çekim istasyonu çalışması değil",
    "Correct station masks": "İstasyon maskelerini düzelt",
    "Open the project before correcting station masks.": "İstasyon maskelerini düzeltmeden önce projeyi açın.",
    "The station masks cannot be opened: {error}": "İstasyon maskeleri açılamıyor: {error}",
    "Station masks of scan {scan}: red is ignored by the build.": "{scan} taramasının istasyon maskeleri: kırmızı alanlar oluşturmada yok sayılır.",
    "corrected": "düzeltildi",
    "package mask": "paket maskesi",
    "no mask could be made": "maske yapılamadı",
    "made in the build": "oluşturmada yapılır",
    "Unsaved mask": "Kaydedilmemiş maske",
    "Drop the unsaved changes to this photo's mask?": "Bu fotoğrafın maskesindeki kaydedilmemiş değişiklikler atılsın mı?",
    "No mask could be made ({error}); paint the object.": "Maske yapılamadı ({error}); nesneyi boyayın.",
    "This photo cannot be opened: {error}": "Bu fotoğraf açılamıyor: {error}",
    "your saved correction": "kaydettiğiniz düzeltme",
    "the package's mask": "paketin maskesi",
    "the mask the build makes by keying out the backdrop": "oluşturmanın fonu ayıklayarak yaptığı maske",
    "an empty mask": "boş bir maske",
    "Showing {origin}. Paint the object, erase the rest, then Save mask.": "Gösterilen: {origin}. Nesneyi boyayın, gerisini silin, sonra Maskeyi kaydet'e basın.",
    "The mask was not saved: {error}": "Maske kaydedilmedi: {error}",
    "Saved. The next build of this scan uses this mask for {photo}.": "Kaydedildi. Bu taramanın sonraki oluşturması {photo} için bu maskeyi kullanır.",
    "The correction was not removed: {error}": "Düzeltme kaldırılmadı: {error}",
    "The build goes back to the automatic mask for this photo.": "Oluşturma bu fotoğraf için otomatik maskeye döner.",
    "Paint object": "Nesneyi boya",
    "Size": "Boyut",
    "Save mask": "Maskeyi kaydet",
    "Use automatic mask": "Otomatik maskeyi kullan",
    "Build again": "Yeniden oluştur",
    "Remove every saved mask correction of this scan?": "Bu taramanın kayıtlı tüm maske düzeltmeleri kaldırılsın mı?",
    "HEIC photos cannot be corrected here yet; the package must bring their masks": "HEIC fotoğraflar burada henüz düzeltilemiyor; maskeleri pakette gelmeli",
    "Your saved correction cannot be used ({error}); save a new one or use the automatic mask.": "Kaydettiğiniz düzeltme kullanılamıyor ({error}); yenisini kaydedin veya otomatik maskeyi kullanın.",
    "The saved mask corrections of this scan cannot be read ({error}). Use automatic mask clears them all; then save the masks again.": "Bu taramanın kayıtlı maske düzeltmeleri okunamıyor ({error}). Otomatik maskeyi kullan hepsini temizler; sonra maskeleri yeniden kaydedin.",
    "Build without the unsaved changes to this photo's mask?": "Bu fotoğrafın maskesindeki kaydedilmemiş değişiklikler olmadan oluşturulsun mu?",
    "The capture-station record in this scan cannot be read ({detail}); it is not built with guessed rings.": "Bu taramadaki çekim istasyonu kaydı okunamıyor ({detail}); tahmini halkalarla oluşturulmaz.",
    "Delete scan: wait until the running builds and Combine steps finish.": (
        "Taramayı sil: çalışan model oluşturma ve birleştirme işleri bitene kadar bekleyin."
    ),
    "Delete scan: the last deletion is still running.": (
        "Taramayı sil: önceki silme işlemi hâlâ sürüyor."
    ),
    "Delete scan {scan}? This removes the received scan and its report from the Capture Inbox, this project's copy, its {count} build(s) and every Combine result made from it. Scan Masters promoted from it are archived (Edit > Undo restores the archive state, not the files). Deleted files cannot be restored; other projects keep their own copy.": (
        "{scan} taraması silinsin mi? Alınan tarama ve raporu Tarama Gelen Kutusu'ndan, bu "
        "projedeki kopyası, {count} model oluşturma çıktısı ve ondan yapılan her birleştirme "
        "sonucu silinir. Ondan oluşturulan Scan Master'lar arşivlenir (Düzen > Geri al arşivi "
        "geri alır, dosyaları değil). Silinen dosyalar geri getirilemez; diğer projeler kendi "
        "kopyalarını korur."
    ),
    "Deleting scan {scan}…": "{scan} taraması siliniyor…",
    "Delete scan failed: {error}": "Tarama silinemedi: {error}",
    "a scan is still being deleted": "bir tarama hâlâ siliniyor",
    "Deleted scan {scan}.": "{scan} taraması silindi.",
    "{count} Scan Master revision(s) made from it archived (Edit > Undo restores).": (
        "Ondan yapılan {count} Scan Master revizyonu arşivlendi (Düzen > Geri al geri getirir)."
    ),
    "Could not delete: {files}": "Silinemedi: {files}",
    "Delete scan: nothing deleted - the project changed meanwhile. Press again.": (
        "Taramayı sil: hiçbir şey silinmedi - bu sırada proje değişti. Yeniden basın."
    ),
    "Delete scan: nothing deleted - a build or Combine started meanwhile.": (
        "Taramayı sil: hiçbir şey silinmedi - bu sırada bir model oluşturma veya birleştirme "
        "başladı."
    ),
    "Delete scan stopped: {error}. No files were deleted; press Delete scan again.": (
        "Tarama silme durdu: {error}. Hiçbir dosya silinmedi; Taramayı sil'e yeniden basın."
    ),
    "Open selected model": "Seçili modeli aç",
    "Scans and builds": "Taramalar ve modeller",
    "not built yet": "henüz model yok",
    "built": "oluşturuldu",
    # PL-0490: live build states, the running/queued header and plain failure reasons.
    "built {time}": "oluşturuldu {time}",
    "building {percent}% - step {step}": "oluşturuluyor %{percent} - adım {step}",
    "building {percent}%": "oluşturuluyor %{percent}",
    "queued #{position}": "sırada #{position}",
    "cancelling": "iptal ediliyor",
    "cancelled": "iptal edildi",
    "interrupted": "yarıda kaldı",
    "failed: {reason}": "başarısız: {reason}",
    "Building 3D model of {captures}": "3B model oluşturuluyor: {captures}",
    "Waiting to build {captures}": "Oluşturma sırası bekleniyor: {captures}",
    "Queued: preparing photos…": "Sırada: fotoğraflar hazırlanıyor…",
    "{capture}: {state}": "{capture}: {state}",
    "Queued: {captures}": "Sırada: {captures}",
    "Last finished: {message}": "Son biten: {message}",
    "Build failed: {reason}": "Oluşturma başarısız: {reason}",
    "{step} crashed": "{step} çöktü",
    "{step} stopped with error code {code}": "{step} {code} hata koduyla durdu",
    "{step} took too long and was stopped": "{step} çok uzun sürdü ve durduruldu",
    "unknown reason": "bilinmeyen neden",
    "a build step": "bir oluşturma adımı",
    "photo decoding step": "fotoğraf çözme adımı",
    "photo matching step": "fotoğraf eşleştirme adımı",
    "camera solving step": "kamera konumu çözme adımı",
    "dense scene preparation step": "yoğun sahne hazırlama adımı",
    "dense point cloud step": "yoğun nokta bulutu adımı",
    "mesh step": "ağ (mesh) adımı",
    "mesh refinement step": "ağ iyileştirme adımı",
    "texture step": "doku adımı",
    "(from phone)": "(telefondan)",
    "No imported scans yet: use Capture Inbox first.": (
        "Henüz içe aktarılmış tarama yok: önce Tarama Gelen Kutusu'nu kullanın."
    ),
    "Label zone": "Etiket alanı",
    "Curvature-checked on the exact CAD surface.": "CAD yüzeyinde eğrilik denetimli.",
    "Placement (0..1)": "Yerleşim (0..1)",
    "Material and mockup": "Malzeme ve önizleme",
    "Visual reference only.": "Yalnızca görsel referans.",
    "Adds the open Design Model and the project's Scan Master as a library asset.": (
        "Açık Tasarım Modelini ve projenin Scan Master'ını kütüphaneye varlık olarak ekler."
    ),
    # Shell status messages
    "Created project {path}": "Proje oluşturuldu: {path}",
    "New project failed: {error}": "Yeni proje oluşturulamadı: {error}",
    "Opened project {path}": "Proje açıldı: {path}",
    "Open project failed: {error}": "Proje açılamadı: {error}",
    "Project closed": "Proje kapatıldı",
    "Close project failed: {error}": "Proje kapatılamadı: {error}",
    "Diagnostic bundle written: {path}": "Tanılama paketi yazıldı: {path}",
    "Diagnostic bundle failed: {error}": "Tanılama paketi oluşturulamadı: {error}",
    "All changes saved": "Tüm değişiklikler kaydedildi",
    "Design Model: unsaved edits (autosave pending)": (
        "Tasarım Modeli: kaydedilmemiş değişiklikler (otomatik kayıt bekliyor)"
    ),
    # Buttons
    "1. Isolate object": "1. Nesneyi ayır",
    "2. Scale from mat markers": "2. Mat işaretlerinden ölçekle",
    "3. Measure (mm)": "3. Ölç (mm)",
    "4. Fit Design Model": "4. Tasarım Modelini oturt",
    "Add label zone": "Etiket alanı ekle",
    "Add to library (Design Model / Scan Master)": "Kütüphaneye ekle (Design Model / Scan Master)",
    "Add to library": "Kütüphaneye ekle",
    "Apply dimensions": "Ölçüleri uygula",
    "Apply dimensions (new revision)": "Ölçüleri uygula (yeni revizyon)",
    "Back up library…": "Kütüphaneyi yedekle…",
    "Build model": "Model oluştur",
    "Build model automatically after import": "İçe aktarmadan sonra modeli otomatik oluştur",
    "Model builds at the same time": "Aynı anda oluşturulan model sayısı",
    "Build quality": "Model kalitesi",
    "Fast (default)": "Hızlı (varsayılan)",
    "High quality": "Yüksek kalite",
    "Cancel": "İptal",
    "Cancel render": "Görüntülemeyi iptal et",
    "Capture now": "Şimdi çek",
    "Clear filters": "Filtreleri temizle",
    "Create Design Model": "Tasarım Modeli oluştur",
    "Create SKU from selected geometry": "Seçili geometriden SKU (stok kodu) oluştur",
    "Export": "Dışa aktar",
    "Export contact sheet…": "Özet sayfası dışa aktar…",
    "Export dieline SVG (mm)…": "Kesim çizgisi SVG dışa aktar (mm)…",
    "Export dimension report…": "Ölçü raporu dışa aktar…",
    "Export selected part…": "Seçili parçayı dışa aktar…",
    "Export selected source": "Seçili kaynağı dışa aktar",
    "Finish scan": "Taramayı bitir",
    "Fit": "Oturt",
    "Import .packscan file…": ".packscan dosyası içe aktar…",
    "Import artwork (SVG/PNG)…": "Baskı görseli içe aktar (SVG/PNG)…",
    "New code": "Yeni kod",
    "Object-only, scale and measure": "Yalnız nesne, ölçekle ve ölç",
    "Open Design Model…": "Tasarım Modeli aç…",
    "Open built model…": "Oluşturulan modeli aç…",
    "Open model in viewer": "Modeli görüntüleyicide aç",
    "Open model…": "Model aç…",
    "Open the project's current Design Model": "Projenin güncel Tasarım Modelini aç",
    "Owner review: accept partial scan / straight jar": (
        "Sahip incelemesi: kısmi taramayı / düz kavanozu kabul et"
    ),
    "Place artwork on the front…": "Baskı görselini ön yüze yerleştir…",
    "Promote Scan Master": "Scan Master'a yükselt",
    "Promote to Scan Master": "Scan Master'a yükselt",
    "Re-check engines": "Motorları yeniden denetle",
    "Checking engines…": "Motorlar denetleniyor…",
    "Receive from iPhone": "iPhone'dan al",
    "Redo closure replacement": "Kapak değişimini yinele",
    "Refresh": "Yenile",
    "Render mockup (Blender)…": "Önizleme oluştur (Blender)…",
    "Replace closure with the dimensions above": "Kapağı yukarıdaki ölçülerle değiştir",
    "Restore backup into folder…": "Yedeği klasöre geri yükle…",
    "Revoke": "İptal et (yetkiyi kaldır)",
    "Copy": "Kopyala",
    "Recover draft: waiting for the step in progress; the draft is restored as soon as it is done.": "Taslak kurtarma: süren adım bekleniyor; taslak o biter bitmez geri yüklenecek.",
    "Still working on the last press.": "Önceki işlem hâlâ sürüyor.",
    "{doing}… the window stays usable; this takes a few seconds.": "{doing}… pencere kullanılabilir; birkaç saniye sürer.",
    "Looking for a label region": "Etiket bölgesi aranıyor",
    "Adding the label zone": "Etiket bölgesi ekleniyor",
    "Opening the Design Model": "Tasarım Modeli açılıyor",
    "Placing the saved labels": "Kayıtlı etiketler yerleştiriliyor",
    "Placing the artwork": "Görsel yerleştiriliyor",
    "Putting Body and Closure together": "Gövde ve Kapak bir araya getiriliyor",
    "Select All": "Tümünü seç",
    "Save Design Model revision": "Tasarım Modeli revizyonunu kaydet",
    "Save revision to project": "Revizyonu projeye kaydet",
    "Show closure / head": "Kapağı / başlığı göster",
    "Stop receiving": "Almayı durdur",
    "Submit correction": "Düzeltmeyi gönder",
    "Suggest zone": "Alan öner",
    "Undo": "Geri al",
    "Undo closure replacement": "Kapak değişimini geri al",
    "Use latest project build": "Projedeki son modeli kullan",
    "Reload last model": "Son modeli yeniden yükle",
    "A newer build is available — Load it": "Daha yeni bir model var — Yükle",
    "A newer build is available: {name}. Your open model is kept.": (
        "Daha yeni bir model var: {name}. Açık model korundu."
    ),
    "No model loaded yet in this project.": "Bu projede henüz model açılmadı.",
    "Use manual reference": "Elle referansı kullan",
    "Use project Design Model": "Projenin Tasarım Modelini kullan",
    # Combo items (display only; item data stays the logic key)
    "Any closure": "Tüm kapaklar",
    "Any material": "Tüm malzemeler",
    "Any status": "Tüm durumlar",
    "Any volume": "Tüm hacimler",
    "Back": "Arka",
    "Front": "Ön",
    "Wrap": "Sarmal",
    "Grid": "Izgara",
    "List": "Liste",
    "Contain": "Sığdır",
    "Cover": "Kapla",
    "Stretch": "Uzat",
    "Unknown": "Bilinmiyor",
    "Unknown volume": "Bilinmeyen hacim",
    "Paint foreground": "Ön planı boya",
    "Erase to background": "Arka plana sil",
    "Editable Design Model / CAD": "Düzenlenebilir Tasarım Modeli / CAD",
    "Scan Mesh / Scan Master": "Tarama ağı / Scan Master",
    "Selected Scan Master / Design Model (captured)": "Seçili Scan Master / Tasarım Modeli",
    "Clear PET visual reference": "Şeffaf PET görsel referansı",
    "Colored PET visual reference": "Renkli PET görsel referansı",
    "Natural HDPE visual reference": "Doğal HDPE görsel referansı",
    "White HDPE visual reference": "Beyaz HDPE görsel referansı",
    "PP cap visual reference": "PP kapak görsel referansı",
    # Group boxes and form labels
    "Closure workflow": "Kapak iş akışı",
    "Design Model": "Tasarım Modeli (Design Model)",
    "Design Model (editable)": "Tasarım Modeli (düzenlenebilir)",
    "Key dimensions (mm_unverified)": f"Temel ölçüler (mm_unverified; {_SCALE_NOTE})",
    "Label zone (curvature-checked on the exact CAD surface)": (
        "Etiket alanı (CAD yüzeyinde eğrilik denetimli)"
    ),
    "Labels and artwork": "Etiketler ve baskı görselleri",
    "Material and mockup (visual reference only)": (
        "Malzeme ve önizleme (yalnızca görsel referans)"
    ),
    "Package family": "Ambalaj ailesi",
    "Save and export": "Kaydet ve dışa aktar",
    "Scale and upright": "Ölçek ve dikey hizalama",
    "Actor": "Kişi",
    "Reason": "Gerekçe",
    "Promotion reason": "Yükseltme gerekçesi",
    "Available formats": "Kullanılabilir biçimler",
    "Format": "Biçim",
    "Source type": "Kaynak türü",
    "Selected authority": "Seçili yetkili kaynak",
    "Family": "Aile",
    "Start from": "Başlangıç",
    "Preset": "Hazır ayar",
    "Part": "Parça",
    "Kind": "Tür",
    "Variant": "Varyant",
    "Material": "Malzeme",
    "Height": "Yükseklik",
    "Diameter": "Çap",
    "Placement (0..1 of the host face)": "Yerleşim (yüzeyin 0..1 oranı)",
    "Known A-B length": "Bilinen A-B uzunluğu",
    "Manual point A (model units x, y, z)": "Elle A noktası (model birimi x, y, z)",
    "Manual point B": "Elle B noktası",
    "Mat print check: 100 mm bar measures": "Mat baskı kontrolü: 100 mm çubuğun ölçüsü",
    "Brush": "Fırça",
    "e.g. jar-500ml-a1b2c3d4": "ör. jar-500ml-a1b2c3d4",
    "e.g. Jar 500 ml": "ör. Kavanoz 500 ml",
    "Asset ID": "Varlık kimliği (ID)",
    "Display name": "Görünen ad",
    "SKU ID": "SKU (stok kodu) ID",
    "Name": "Ad",
    "Status": "Durum",
    "Received scans": "Gelen taramalar",
    "Paired devices": "Eşleşmiş cihazlar",
    "Remote capture": "Uzaktan çekim",
    "Related Packaging Assets": "İlgili ambalaj varlıkları",
    "Reconstruction engines (COLMAP / OpenMVS)": (
        "3B yeniden yapılandırma motorları (COLMAP / OpenMVS)"
    ),
    "Build 3D model": "3B model oluştur",
    "Texture made with seam leveling off after the texturing engine crashed.": (
        "Doku motoru çöktüğü için doku, dikiş dengeleme kapalı olarak oluşturuldu."
    ),
    "Texture unavailable: the texturing engine crashed, so the model has no colour texture. "
    "The shape is not affected.": (
        "Doku yok: doku motoru çöktüğü için modelin renk dokusu yok. Şekil etkilenmedi."
    ),
    "Build revision": "Derleme revizyonu",
    "Local update manifest": "Yerel güncelleme bildirimi",
    "PackScan schema": "PackScan şeması",
    # Static status texts
    "No 3D preview selected.": "3B önizleme seçilmedi.",
    "No Design Model open.": "Açık Tasarım Modeli yok.",
    "No artwork.": "Baskı görseli yok.",
    "No asset selected.": "Varlık seçilmedi.",
    "No export requested.": "Dışa aktarma istenmedi.",
    "No mockup rendered.": "Önizleme oluşturulmadı.",
    "No model loaded. Drag to orbit, right-drag to pan, wheel to zoom.": (
        "Model yüklenmedi. Döndürmek için sürükleyin, kaydırmak için sağ tuşla sürükleyin, "
        "yakınlaştırmak için tekerleği kullanın."
    ),
    "No packaging assets in this library.": "Bu kütüphanede ambalaj varlığı yok.",
    "No promotion requested.": "Yükseltme istenmedi.",
    "No selected persisted Scan Master revision is available.": (
        "Seçili, kaydedilmiş bir Scan Master revizyonu yok."
    ),
    "Open a Design Model to place labels.": "Etiket yerleştirmek için bir Tasarım Modeli açın.",
    "Open a mask correction session to begin.": "Başlamak için bir maske düzeltme oturumu açın.",
    "Open the built model (dense PLY or textured OBJ).": (
        "Oluşturulan modeli açın (yoğun PLY veya dokulu OBJ)."
    ),
    "Project Design Model: no project open.": "Projenin Tasarım Modeli: açık proje yok.",
    "Choose a package family.": "Bir ambalaj ailesi seçin.",
    "Closure: open a project first (File > New/Open project)": (
        "Kapak: önce bir proje açın (Dosya > Yeni/Proje Aç)"
    ),
    "Create SKU uses the selected asset; artwork comes from the Labels tab.": (
        "SKU oluşturma seçili varlığı kullanır; baskı görseli Etiketler sayfasından gelir."
    ),
    "Press Receive from iPhone, then in the iPhone app choose Send to PackLab > Scan QR "
    "offer. The phone and this PC must be on the same Wi-Fi.": (
        '"iPhone\'dan al" düğmesine basın, ardından iPhone uygulamasında Send to PackLab > '
        "Scan QR offer seçin. Telefon ve bu bilgisayar aynı Wi-Fi ağında olmalıdır."
    ),
    "Select a scan in Capture Inbox and press Build model, or import one with automatic "
    "building switched on in Settings.": (
        "Tarama Gelen Kutusu'nda bir tarama seçip \"Model oluştur\"a basın veya Ayarlar'da "
        "otomatik oluşturma açıkken bir tarama içe aktarın."
    ),
    "Search ID, name, supplier, or family": "ID, ad, tedarikçi veya aile ara",
    "variant name, e.g. front, back, wrap-v2": "varyant adı, ör. front, back, wrap-v2",
    # Audit wording: identifiers kept verbatim, plain Turkish explanation added.
    "Before physical validation: DEFERRED_OWNER_VALIDATION; inherited scale state; "
    "mold_use_authorized=false.": (
        "Fiziksel doğrulamadan önce: DEFERRED_OWNER_VALIDATION; inherited scale state; "
        "mold_use_authorized=false. (Açıklama: ölçüler henüz gerçek nesneyle doğrulanmadı, "
        "ölçek önceki adımdan devralındı ve kalıp üretiminde kullanılamaz.)"
    ),
    "Dimensions are mm_unverified design geometry; print fit, colour and physical accuracy "
    "are DEFERRED_OWNER_VALIDATION.": (
        "Ölçüler mm_unverified tasarım geometrisidir; baskı uyumu, renk ve fiziksel "
        f"doğruluk DEFERRED_OWNER_VALIDATION. ({_SCALE_NOTE}; {_DEFERRED}.)"
    ),
    "Exports are derived files. DEFERRED_OWNER_VALIDATION; physical accuracy, mold use, and "
    "manufacturing suitability are not established.": (
        "Dışa aktarılan dosyalar türetilmiş dosyalardır. DEFERRED_OWNER_VALIDATION. "
        "(Açıklama: fiziksel doğruluk, kalıp kullanımı ve üretime uygunluk henüz "
        "kanıtlanmadı.)"
    ),
    "Next: object-only cleanup (Mask Correction), scale and measure, Design Model (Editor), "
    "labels, export (Exports). The model is RECONSTRUCTION_OBSERVATION in relative units "
    "until scale is verified; it is not Scan Master.": (
        "Sonraki adımlar: yalnız nesne temizliği (Maske Düzeltme), ölçekleme ve ölçme, "
        "Tasarım Modeli, etiketler, dışa aktarım. Ölçek doğrulanana kadar model "
        "RECONSTRUCTION_OBSERVATION durumundadır (göreli birimde gözlem; gerçek mm değil); "
        "Scan Master değildir."
    ),
    # PL-0482 scan part roles
    "Closure": "Kapak",
    "Closure (upside down)": "Kapak (ters)",
    "Body": "Gövde",
    "Body (upside down)": "Gövde (ters)",
    "Assembled": "Kapaklı ambalaj",
    "Assembled (upside down)": "Kapaklı ambalaj (ters)",
    "Body interior": "Gövde içi",
    "Scan role:": "Tarama rolü:",
    "Parts in this project:": "Bu projedeki parçalar:",
    "upright": "düz",
    "upside down": "ters",
    "interior": "iç",
    "present": "var",
    "missing": "eksik",
    "Scan role not saved: {error}": "Tarama rolü kaydedilmedi: {error}",
    "Scan roles unreadable: {error}": "Tarama rolleri okunamadı: {error}",
    "Project file has {count} invalid scan role entries; they are ignored.": (
        "Proje dosyasında {count} geçersiz tarama rolü kaydı var; yok sayıldı."
    ),
    # PL-0485 project parts
    "single scan": "tek tarama",
    "both scans, not combined": "iki tarama var, birleştirilmedi",
    "combined": "birleştirildi",
    "refused": "reddedildi",
    "combining…": "birleştiriliyor…",
    "refused: {reason}": "reddedildi: {reason}",
    "bottom missing: no upside-down scan": "alt taraf eksik: ters tarama yok",
    "top missing: no upright scan": "üst taraf eksik: düz tarama yok",
    "merged cloud missing or changed on disk; combine again": "birleşik nokta bulutu eksik veya diskte değişmiş; yeniden birleştirin",
    "shown on Assembled": "Kapaklı ambalajda gösterilir",
    "Combine part": "Parçayı birleştir",
    "Upright build": "Düz tarama modeli",
    "Upside-down build": "Ters tarama modeli",
    "Fast": "Hızlı",
    "build": "model",
    "latest: {build}": "en yeni: {build}",
    "Build choice not saved: {error}": "Model seçimi kaydedilmedi: {error}",
    "Selected build {revision} is missing; using the latest build.": "Seçilen model {revision} bulunamadı; en yeni model kullanılıyor.",
    "Cancel combine": "Birleştirmeyi iptal et",
    "The scans disagree: they may be different parts. Check the physical part.": "Taramalar uyuşmuyor: farklı parçalar olabilirler. Fiziksel parçayı kontrol edin.",
    "Combine anyway": "Yine de birleştir",
    "I have checked the physical part; these differences are scan errors": "Fiziksel parçayı kontrol ettim; bu farklar tarama hatalarıdır",
    "combined on the scan roles, UNVERIFIED ({n} differences)": "tarama rollerine göre birleştirildi, UNVERIFIED (doğrulanmadı) ({n} fark)",
    "OWNER_CONFIRMED_UNVERIFIED ({n} differences): combined because the owner gave both scans to this part ({time}); not verified, the scans disagree:": "OWNER_CONFIRMED_UNVERIFIED ({n} fark): sahip iki taramayı da bu parçaya verdiği için birleştirildi ({time}); doğrulanmadı, taramalar uyuşmuyor:",
    "Combine anyway is not offered: {reason}.": "Yine de birleştir sunulmuyor: {reason}.",
    "OWNER_CONFIRMED_UNVERIFIED Body: the interior sits on an unverified Body.": "OWNER_CONFIRMED_UNVERIFIED Gövde: iç yüzey doğrulanmamış bir Gövde üzerinde.",
    "Combine anyway - I confirm both scans are the same part": "Yine de birleştir - iki taramanın aynı parça olduğunu onaylıyorum",
    "Combine anyway?": "Yine de birleştirilsin mi?",
    "The two scans disagree, measured:": "İki tarama ölçülen şekilde uyuşmuyor:",
    "Only if both scans are certainly the same part: use Combine anyway.": "Yalnızca iki tarama kesinlikle aynı parçaysa Yine de birleştir düğmesini kullanın.",
    "The automatic check refused this pair. The two scans disagree, measured:": "Otomatik kontrol bu çifti reddetti. İki tarama ölçülen şekilde uyuşmuyor:",
    "Combine anyway takes the upper part from the upright scan and the base from the upside-down scan, blended where their walls agree best. The result is marked OWNER_CONFIRMED_UNVERIFIED and METRIC_UNVERIFIED; it is never treated as verified.": "Yine de birleştir, üst kısmı dik taramadan, tabanı ters taramadan alır ve duvarların en iyi uyuştuğu bantta harmanlar. Sonuç OWNER_CONFIRMED_UNVERIFIED ve METRIC_UNVERIFIED olarak işaretlenir; asla doğrulanmış sayılmaz.",
    "Confirm that both scans show the same part?": "İki taramanın aynı parçayı gösterdiğini onaylıyor musunuz?",
    "OWNER_CONFIRMED_UNVERIFIED parts in this placement: {parts}": "Bu yerleştirmedeki OWNER_CONFIRMED_UNVERIFIED parçalar: {parts}",
    "Combine {part}": "{part} birleştir",
    "Loading {view} scan": "{view} tarama yükleniyor",
    "Aligning upright and upside-down scans": "Düz ve ters taramalar hizalanıyor",
    "Writing the merged part cloud": "Birleşik parça bulutu yazılıyor",
    "Laying the photos on the part surface": "Fotoğraflar parça yüzeyine yerleştiriliyor",
    "Parts unavailable: {error}": "Parçalar okunamadı: {error}",
    "Part selection not saved: {error}": "Parça seçimi kaydedilmedi: {error}",
    "Select a part to show it in Model Viewer.": "Model Görüntüleyicide göstermek için bir parça seçin.",
    "coverage {coverage:.0%}, RMSE {rmse:.2f} mm, {points:,} points": "kapsama {coverage:.0%}, RMSE {rmse:.2f} mm, {points:,} nokta",
    "Units: mm in the mat frame, METRIC_UNVERIFIED.": "Birim: mat çerçevesinde mm, METRIC_UNVERIFIED (gerçek ölçüyle henüz doğrulanmadı).",
    "Body and closure are shown where their own scans put them; use Place closure on body to seat the closure using the assembled scan.": "Gövde ve kapak kendi taramalarındaki konumlarında gösterilir; kapağı kapaklı taramaya göre oturtmak için Kapağı gövdeye yerleştir'i kullanın.",
    "Place closure on body": "Kapağı gövdeye yerleştir",
    "Placing the closure on the body…": "Kapak gövdeye yerleştiriliyor…",
    "Closure placed on body (assembled scan as reference).": "Kapak gövdeye yerleştirildi (kapaklı tarama referans alındı).",
    "body: coverage {coverage:.0%}, RMSE {rmse:.2f} mm": "gövde: kapsama {coverage:.0%}, RMSE {rmse:.2f} mm",
    "closure: coverage {coverage:.0%}, RMSE {rmse:.2f} mm": "kapak: kapsama {coverage:.0%}, RMSE {rmse:.2f} mm",
    "engaged depth {depth:.1f} mm, clearance {status}": "geçme derinliği {depth:.1f} mm, boşluk {status}",
    "Assembly graph {revision}": "Montaj grafiği {revision}",
    "Closure placement refused: {reason}": "Kapak yerleştirme reddedildi: {reason}",
    "Parts changed since the closure was placed; place it again.": "Kapak yerleştirildikten sonra parçalar değişti; yeniden yerleştirin.",
    "{part}: only the upside-down scan exists; scan it upright": "{part}: yalnızca ters tarama var; düz de tarayın",
    "Loading {part}": "{part} yükleniyor",
    "Registering body and closure": "Gövde ve kapak hizalanıyor",
    "Writing the placed parts": "Yerleştirilen parçalar yazılıyor",
    "placed": "yerleştirildi",
    "Use selected part: {part}": "Seçili parçayı kullan: {part}",
    "Part selection": "Parça seçimi",
    "{part}: no scan yet": "{part}: henüz tarama yok",
    # PL-0489 body interior merge
    "merged": "birleştirildi",
    "Merge interior": "İç yüzeyi birleştir",
    "Merging the body interior…": "Gövde içi birleştiriliyor…",
    "Interior merged (rim alignment, overlap {overlap:.0%}).": "İç yüzey birleştirildi (ağız kenarına göre hizalama, örtüşme {overlap:.0%}).",
    "Interior scanned to {depth:.0f} mm below the rim (rim {rim:.0f} mm above the mat), wall about {wall:.1f} mm.": "İç yüzey ağız kenarının {depth:.0f} mm altına kadar tarandı (ağız kenarı matın {rim:.0f} mm üstünde), duvar yaklaşık {wall:.1f} mm.",
    "Inner floor at {floor:.0f} mm below the rim; below it is the base.": "İç taban ağız kenarının {floor:.0f} mm altında; altı taban kalınlığıdır.",
    "Not scanned (not filled): {ranges} mm depth.": "Taranmadı (doldurulmadı): {ranges} mm derinlik.",
    "Interior merge refused: {reason}": "İç yüzey birleştirme reddedildi: {reason}",
    "Body or interior scan changed since the merge; merge again.": "Birleştirmeden sonra gövde veya iç tarama değişti; yeniden birleştirin.",
    "Body interior scan present: use Merge interior.": "Gövde içi taraması var: İç yüzeyi birleştir'i kullanın.",
    "Loading the interior scan": "İç tarama yükleniyor",
    "Aligning the interior by the rim": "İç tarama ağız kenarına göre hizalanıyor",
    "Writing the body with its interior": "Gövde iç yüzeyiyle birlikte yazılıyor",
    # PL-0487: labels per part
    "Project Design Model": "Proje Tasarım Modeli",
    "Wrap (side wall)": "Sarmal (yan duvar)",
    "Wrap (skirt)": "Sarmal (kapak eteği)",
    "Top disc": "Üst disk",
    "Re-apply labels to the new Design Model": "Etiketleri yeni Tasarım Modeline yeniden uygula",
    "The Blender mockup renders one Design Model at a time: select Body or Closure to render each part. Assembled shows both parts with their labels below.": "Blender maketi aynı anda tek bir Tasarım Modeli işler: her parçayı işlemek için Gövde veya Kapak seçin. Kapaklı ambalaj, iki parçayı etiketleriyle birlikte aşağıda gösterir.",
    "Assembled preview: Body + Closure Design Models, mm_unverified; visual only.": "Kapaklı önizleme: Gövde + Kapak Tasarım Modelleri, mm_unverified (ölçü henüz doğrulanmadı); yalnızca görsel.",
    "Preview: Design Model, {count} of {zones} label(s) drawn (a label shows once it has artwork); mm_unverified, visual only.": "Önizleme: Tasarım Modeli, {zones} etiketten {count} tanesi çizildi (etiket, görseli eklenince görünür); mm_unverified (ölçü henüz doğrulanmadı), yalnızca görsel.",
    "Its saved labels are STALE (placed on Design Model {old}): Re-apply labels places them on this model.": "Kayıtlı etiketler ESKİ (Tasarım Modeli {old} üzerine yerleştirilmişti): Etiketleri yeniden uygula, onları bu modele yerleştirir.",
    "{count} label(s) restored.": "{count} etiket geri yüklendi.",
    "Not saved in the project: the open Design Model is not the project's current Design Model.": "Projeye kaydedilmedi: açık Tasarım Modeli projenin güncel Tasarım Modeli değil.",
    "Saved in the project (labels, Design Model {revision}).": "Projeye kaydedildi (etiketler, Tasarım Modeli {revision}).",
    "Open a project with Body and Closure parts first.": "Önce Gövde ve Kapak parçaları olan bir proje açın.",
    "{part}: {count} label(s) restored on Design Model {revision}.": "{part}: {count} etiket Tasarım Modeli {revision} üzerine geri yüklendi.",
    "Saved in the project ({part} labels, Design Model {revision}).": "Projeye kaydedildi ({part} etiketleri, Tasarım Modeli {revision}).",
    "{count} label(s) re-applied.": "{count} etiket yeniden uygulandı.",
    "No Design Model for {part} yet: select {part} in Scene, then Measure & Design > Use selected part, fit and Save.": "{part} için henüz Tasarım Modeli yok: Sahne'de {part} seçin, ardından Ölçü ve Tasarım > Seçili parçayı kullan, uydur ve Kaydet.",
    "{part} Design Model {revision} opened; no labels yet.": "{part} Tasarım Modeli {revision} açıldı; henüz etiket yok.",
    "Labels on {part} are STALE: placed on Design Model {old}, the part's Design Model is now {new}. Re-apply labels to place them on the new model.": "{part} etiketleri ESKİ (STALE): Tasarım Modeli {old} üzerine yerleştirildi, parçanın Tasarım Modeli artık {new}. Yeni modele yerleştirmek için etiketleri yeniden uygulayın.",
    "{part} has no Design Model yet": "{part} için henüz Tasarım Modeli yok",
    "{part} labels are stale (re-apply them on {part})": "{part} etiketleri eski ({part} üzerinde yeniden uygulayın)",
    "Assembled labels need the closure placed on the body: select Assembled in Scene and use Place closure on body.": "Kapaklı etiketler için kapağın gövdeye yerleştirilmesi gerekir: Sahne'de Kapaklı ambalajı seçin ve Kapağı gövdeye yerleştir'i kullanın.",
    "Assembled: Body and Closure with {count} label(s), closure seated by assembly {revision}.": "Kapaklı ambalaj: Gövde ve Kapak, {count} etiketle; kapak {revision} montajıyla oturtuldu.",
    " and the {part} Design Model": " ve {part} Tasarım Modeli",
    "Not saved in the project: the open Design Model is not the {part} Design Model.": "Projeye kaydedilmedi: açık Tasarım Modeli {part} Tasarım Modeli değil.",
    "Rotation": "Döndürme",
    "0 = whole top face": "0 = tüm üst yüzey",
    "0 = no hole": "0 = delik yok",
    "Outer radius": "Dış yarıçap",
    "Inner radius": "İç yarıçap",
    "the {part} Design Model has no recorded scan frame: fit it in Measure & Design with Use selected part (promote, fit, save)": "{part} Tasarım Modelinin kayıtlı tarama çerçevesi yok: Ölçü ve Tasarım'da Seçili parçayı kullan ile uydurun (yükselt, uydur, kaydet)",
    "the {part} Design Model was fitted to another cloud than the placed one: place the closure again or refit {part}": "{part} Tasarım Modeli yerleştirilenden farklı bir buluta uydurulmuş: kapağı yeniden yerleştirin veya {part} yeniden uydurun",
    # PL-0492: oval / flat bottle Design Model
    "Oval / flat bottle (fitted to the Scan Master)": "Oval / yassı şişe (Scan Master'a uydurulur)",
    "Fit to the selected Scan Master": "Seçili Scan Master'a uydur",
    "Body width (long side)": "Gövde genişliği (uzun kenar)",
    "Body depth (short side)": "Gövde derinliği (kısa kenar)",
    "Overall height": "Toplam yükseklik",
    "Neck diameter": "Boyun çapı",
    "Owner confirms the detected section shape": "Sahip, algılanan kesit şeklini onaylıyor",
    "Create: the section fit is still running.": "Oluştur: kesit uydurma hâlâ çalışıyor.",
    "Create: fitting the oval sections in the background…": (
        "Oluştur: oval kesitler arka planda uyduruluyor…"
    ),
    "Create: the section fit was cancelled.": "Oluştur: kesit uydurma iptal edildi.",
    "Create: the selection changed during the fit; press Create.": (
        "Oluştur: uydurma sırasında seçim değişti; Oluştur'a yeniden basın."
    ),
    "Create: cancelling the section fit…": "Oluştur: kesit uydurma iptal ediliyor…",
    "Shipping Case": "Koli",
    "Warehouse": "Depo",
    "Design Library": "Tasarım Kütüphanesi",
    "Server drafts: check out, edit, save without overwriting others, and release.": "Sunucu taslakları: kullanıma al, düzenle, başkalarının üzerine yazmadan kaydet ve yayınla.",
    "Refresh list": "Listeyi yenile",
    "Version": "Sürüm",
    "Draft revision": "Taslak revizyon",
    "Checked out by": "Kullanımda olan",
    "Kind (e.g. bottle)": "Tür (ör. şişe)",
    "New draft": "Yeni taslak",
    "Design note for this draft": "Bu taslak için tasarım notu",
    "Check out": "Kullanıma al",
    "Check in": "Kullanımı bırak",
    "Save draft": "Taslağı kaydet",
    "Reload latest": "En yenisini yükle",
    "Design nominal": "Tasarım nominal",
    "Metric unverified": "Ölçü doğrulanmamış",
    "Release": "Yayınla",
    "Enter the server address and the company sign-in.": "Sunucu adresini ve şirket girişini girin.",
    "Connected as {who}.": "{who} olarak bağlandı.",
    "Connected.": "Bağlandı.",
    "Not changed: {who} has this item checked out.": "Değiştirilmedi: bu öğe {who} kullanımında.",
    "The server did not answer ({reason}). Press the same button again: a retry is applied only once.": "Sunucu yanıt vermedi ({reason}). Aynı düğmeye yeniden basın: yeniden deneme yalnızca bir kez uygulanır.",
    "Enter a kind and a name.": "Bir tür ve ad girin.",
    "Choose an item first.": "Önce bir öğe seçin.",
    "Your role can only read released items.": "Rolünüz yalnızca yayınlanmış öğeleri okuyabilir.",
    "The server refused: {reason}": "Sunucu reddetti: {reason}",
    "Loaded version {version}. Your unsaved note was: {note}": "Sürüm {version} yüklendi. Kaydedilmemiş notunuz: {note}",
    "Released revision {revision}; it can no longer change.": "Revizyon {revision} yayınlandı; artık değiştirilemez.",
    "Saved as version {version}.": "Sürüm {version} olarak kaydedildi.",
    "Checked out to you.": "Kullanımınıza alındı.",
    "Checked in.": "Kullanım bırakıldı.",
    "Not saved: {who} has this item checked out.": "Kaydedilmedi: bu öğe {who} kullanımında.",
    "Not saved: someone saved version {version} first. Press Reload latest, then apply your change again.": "Kaydedilmedi: başka biri önce sürüm {version} kaydetti. En yenisini yükle'ye basın, sonra değişikliğinizi yeniden uygulayın.",
    "Released packaging from the PackLab Server and warehouse observations.": "PackLab Sunucusundaki yayınlanmış ambalajlar ve depo gözlemleri.",
    "Sign in": "Giriş yap",
    "Sync now": "Şimdi eşitle",
    "Not connected.": "Bağlı değil.",
    "PackLab Server": "PackLab Sunucusu",
    "Server address": "Sunucu adresi",
    "Company sign-in (issuer)": "Şirket girişi (issuer)",
    "Desktop app id": "Masaüstü uygulama kimliği",
    "Server audience": "Sunucu hedef kitlesi (audience)",
    "only if your company sign-in needs one": "yalnızca şirket girişiniz istiyorsa",
    "Released revision": "Yayınlanan revizyon",
    "Observations": "Gözlemler",
    "Inspection": "Muayene",
    "Damage": "Hasar",
    "Fit check": "Uyum kontrolü",
    "Handling": "Taşıma",
    "Note": "Not",
    "What was seen (e.g. 3 cases crushed on layer 4)": "Ne görüldü (ör. 4. katta 3 koli ezik)",
    "Record observation": "Gözlemi kaydet",
    "Released packaging (read-only)": "Yayınlanmış ambalajlar (salt okunur)",
    "Enter the server address, the company sign-in and the app id.": "Sunucu adresini, şirket girişini ve uygulama kimliğini girin.",
    "Signing in: finish in your browser.": "Giriş yapılıyor: tarayıcıda tamamlayın.",
    "Connected: syncing.": "Bağlandı: eşitleniyor.",
    "Warehouse sync: {state}": "Depo eşitleme: {state}",
    "Syncing.": "Eşitleniyor.",
    "Choose a released item first.": "Önce yayınlanmış bir ambalaj seçin.",
    "Write what was seen.": "Ne görüldüğünü yazın.",
    "Observation saved; it is sent with the next sync.": "Gözlem kaydedildi; bir sonraki eşitlemede gönderilir.",
    "Online.": "Çevrimiçi.",
    "Another sync is running.": "Başka bir eşitleme çalışıyor.",
    "Offline: changes wait and are sent when the server is back.": "Çevrimdışı: değişiklikler bekliyor, sunucu dönünce gönderilir.",
    "{count} waiting.": "{count} bekliyor.",
    "{count} refused by the server.": "{count} sunucu tarafından reddedildi.",
    "Not connected: {reason}": "Bağlı değil: {reason}",
    "Sign-in expired or refused: sign in again.": "Oturum sona erdi veya reddedildi: yeniden giriş yapın.",
    "Sign out": "Çıkış yap",
    "Signed out.": "Çıkış yapıldı.",
    "Resuming your sign-in...": "Oturumunuz sürdürülüyor...",
    "saved sign-in expired: sign in again ({e})": "kayıtlı oturum sona erdi: yeniden giriş yapın ({e})",
    "ERP: register this PC and plan loads": "ERP: bu bilgisayarı kaydet ve yük planla",
    "Register this PC with ERP": "Bu bilgisayarı ERP'ye kaydet",
    "Keep upright": "Dik kalsın",
    "No rotation": "Döndürme yok",
    "Any": "Serbest",
    "Plan load (ERP optimizer)": "Yük planla (ERP optimizasyonu)",
    "ERP address": "ERP adresi",
    "Case L x W x H": "Koli U x G x Y",
    "Case weight, count": "Koli brüt ağırlığı, sayısı",
    "Orientation": "Yön",
    "Pallet/space L x W x H": "Palet/alan U x G x Y",
    "Pallet max weight, count": "Palet azami ağırlığı, sayısı",
    "Enter the ERP address and the company sign-in first.": "Önce ERP adresini ve şirket girişini yazın.",
    "Sign in with your second factor in the browser...": "Tarayıcıda ikinci doğrulamayla giriş yapın...",
    "Register this PC with ERP first.": "Önce bu bilgisayarı ERP'ye kaydedin.",
    "Asking the ERP optimizer...": "ERP optimizasyonuna soruluyor...",
    "This PC is registered with ERP.": "Bu bilgisayar ERP'ye kaydedildi.",
    "{state}: {spaces} pallet/space(s) used, {placed} placed, {unplaced} not placed.": "{state}: {spaces} palet/alan kullanıldı, {placed} yerleşti, {unplaced} yerleşmedi.",
    "Feasible": "Uygulanabilir",
    "Not feasible": "Uygulanamaz",
    "Proposal only: ERP keeps the load decision; axle loads are not checked.": "Yalnızca öneri: yükleme kararı ERP'de kalır; dingil yükleri kontrol edilmez.",
    "ERP needs a fresh second factor: register again and confirm it.": "ERP yeni bir ikinci doğrulama istiyor: yeniden kaydedin ve onaylayın.",
    "ERP: {reason}": "ERP: {reason}",
    "Registered: {id}": "Kayıtlı: {id}",
    "Not registered.": "Kayıtlı değil.",
    "Design a corrugated shipping case around the product and export its dieline.": "Ürünün etrafına oluklu mukavva koli tasarlayın ve kesim/bigi çizimini (dieline) dışa aktarın.",
    "not declared": "beyan edilmedi",
    "Packed unit (one product)": "Paketlenen birim (tek ürün)",
    "Length": "Uzunluk",
    "Width": "Genişlik",
    "Units in the case": "Kolideki adet",
    "Along the length": "Uzunluk boyunca",
    "Along the width": "Genişlik boyunca",
    "Layers": "Kat",
    "Total clearance": "Toplam boşluk payı",
    "Board (declared by the supplier)": "Mukavva (tedarikçinin beyanı)",
    "Caliper": "Kalınlık",
    "Glue tab": "Yapıştırma kulağı",
    "Grammage": "Gramaj",
    "Edge crush (ECT)": "Kenar ezilme direnci (ECT)",
    "Export dieline (SVG)…": "Dieline'ı dışa aktar (SVG)…",
    "Export dieline (DXF)…": "Dieline'ı dışa aktar (DXF)…",
    "Regular slotted case (FEFCO 0201). Sizes are nominal design values from the inputs; only the board caliper is allowed for (flute direction, print side and scoring allowances are not modelled). The board supplier must confirm the die before manufacturing.": "Amerikan koli (FEFCO 0201). Ölçüler girilen değerlerden hesaplanan nominal tasarım değerleridir; yalnızca mukavva kalınlığı hesaba katılır (oluk yönü, baskı yüzü ve bigi payları modellenmez). Üretimden önce bıçak kalıbını mukavva tedarikçisi onaylamalıdır.",
    "Cannot design this case: ": "Bu koli tasarlanamıyor: ",
    "Units per case: ": "Koli başına adet: ",
    "Inside (L x W x D): ": "İç ölçü (U x G x D): ",
    "Outside (L x W x D): ": "Dış ölçü (U x G x D): ",
    "Flat blank: ": "Açınım (düz kesim): ",
    "Blank mass (declared grammage): ": "Kesim ağırlığı (beyan edilen gramajla): ",
    "Compression estimate (McKee, not a test): ": "Basma dayanımı tahmini (McKee, test değil): ",
    "Revision: ": "Revizyon: ",
    "Export failed: ": "Dışa aktarma başarısız: ",
    "Dieline saved: ": "Dieline kaydedildi: ",
    "Save dieline": "Dieline'ı kaydet",
    "the product sizes must be greater than zero.": "ürün ölçüleri sıfırdan büyük olmalı.",
    "the unit counts must be whole numbers of at least 1.": "adetler en az 1 olan tam sayılar olmalı.",
    "the clearance cannot be negative.": "boşluk payı negatif olamaz.",
    "the board caliper must be between 0.5 and 20 mm.": "mukavva kalınlığı 0,5 ile 20 mm arasında olmalı.",
    "the glue tab must be at least three board calipers wide and at most 100 mm.": "yapıştırma kulağı en az üç mukavva kalınlığı, en fazla 100 mm genişliğinde olmalı.",
    "the glue tab is wider than the case's narrow side panel.": "yapıştırma kulağı kolinin dar yan panelinden geniş.",
    "declared board values must be positive.": "beyan edilen mukavva değerleri pozitif olmalı.",
    "Recover draft: not restored - it was discarded or saved, or a newer design was made meanwhile.": (
        "Taslak kurtarma: geri yüklenmedi - taslak silinmiş ya da kaydedilmiş, veya bu arada daha yeni bir tasarım yapılmış."
    ),
    "Recover draft: not restored - the recovery record cannot be read: ": (
        "Taslak kurtarma: geri yüklenmedi - kurtarma kaydı okunamıyor: "
    ),
    "Compare suppliers…": "Tedarikçileri karşılaştır…",
    "Select two or more assets (Ctrl+click) to compare them.": "Karşılaştırmak için iki veya daha fazla varlık seçin (Ctrl+tık).",
    "Shelf lineup…": "Raf dizilimi…",
    "Select two or more assets (Ctrl+click) to compare suppliers.": "Tedarikçileri karşılaştırmak için iki veya daha fazla varlık seçin (Ctrl+tık).",
    "Unable to compare: ": "Karşılaştırılamıyor: ",
    "Supplier comparison": "Tedarikçi karşılaştırması",
    "Unable to build the shelf lineup: ": "Raf dizilimi oluşturulamıyor: ",
    "Shelf lineup": "Raf dizilimi",
    "DESCRIPTIVE COMPARISON · NON-AUTHORITATIVE · NO RANKING OR RECOMMENDATION": (
        "TANIMLAYICI KARŞILAŞTIRMA · BAĞLAYICI DEĞİL · SIRALAMA VEYA ÖNERİ YOK"
    ),
    "Does not establish supplier eligibility, compliance, quality, price, availability, "
    "or suitability.": (
        "Tedarikçinin uygunluğunu, mevzuata uyumunu, kalitesini, fiyatını, bulunabilirliğini "
        "veya elverişliliğini belirlemez."
    ),
    "Field": "Alan",
    "Supplier name": "Tedarikçi adı",
    "Supplier ID": "Tedarikçi kimliği",
    "Nominal volume": "Nominal hacim",
    "Body diameter": "Gövde çapı",
    "Empty package weight": "Boş ambalaj ağırlığı",
    "Base material": "Ana malzeme",
    "Closure type": "Kapak tipi",
    "Asset status": "Varlık durumu",
    "Provenance:": "Kaynak:",
    "Values retain their source units and are not normalized or ranked.": (
        "Değerler kaynak birimlerini korur; normalleştirilmez ve sıralanmaz."
    ),
    "SCHEMATIC PREVIEW · NOT PRODUCT GEOMETRY · NOT SHELF-FIT CERTIFICATION": (
        "ŞEMATİK ÖNİZLEME · ÜRÜN GEOMETRİSİ DEĞİL · RAFA SIĞMA ONAYI DEĞİL"
    ),
    "Schematic dimension-scaled silhouettes; not product geometry or shelf-fit certification.": (
        "Ölçülere göre ölçeklenmiş şematik silüetler; ürün geometrisi veya rafa sığma onayı "
        "değildir."
    ),
    "asset": "varlık",
    "Close": "Kapat",
    "Select assets whose active SKUs (2 to 12 in total) should stand side by side.": "Aktif SKU'ları (toplam 2 ile 12 arası) yan yana dizilecek varlıkları seçin.",
    "{count} assets selected.": "{count} varlık seçildi.",
    "Select exactly one packaging asset before creating a SKU.": "SKU oluşturmadan önce tam olarak bir ambalaj varlığı seçin.",
    "Select the assets whose active SKUs (2 to 12) should stand side by side.": "Aktif SKU'ları (2 ile 12 arası) yan yana dizilecek varlıkları seçin.",
    "a shelf lineup needs 2 to 12 active SKUs.": "raf dizilimi için 2 ile 12 arası aktif SKU gerekir.",
    "this asset revision has no active SKU": "bu varlık revizyonunun aktif SKU'su yok",
    "the library changed; press Refresh and select again.": "kütüphane değişti; Yenile'ye basıp yeniden seçin.",
    "Open a Design Model first.": "Önce bir Design Model açın.",
    "Cannot design a sleeve for this model: ": "Bu model için sleeve tasarlanamıyor: ",
    "Sleeve bottom (from base)": "Sleeve alt kenarı (tabandan)",
    "Sleeve top (from base)": "Sleeve üst kenarı (tabandan)",
    "Film TD shrink (declared by the film supplier)": "Film enine çekme oranı (film tedarikçisinin beyanı)",
    "Seam overlap": "Dikiş bindirmesi",
    "Slide-on clearance": "Geçirme boşluğu",
    "Cannot design this sleeve: ": "Bu sleeve tasarlanamıyor: ",
    "Sleeve height: ": "Sleeve yüksekliği: ",
    "Circumference: ": "Çevre: ",
    "lay-flat width: ": "lay-flat (yassı) genişlik: ",
    "Print width incl. seam: ": "Dikiş dahil baskı genişliği: ",
    "Sleeve label…": "Sleeve etiket (ısıyla daralan / esneyen)…",
    "Sleeve label": "Sleeve etiket",
    "Shrink sleeve (heat-shrink film)": "Shrink sleeve (ısıyla daralan film)",
    "Stretch sleeve (elastic film)": "Stretch sleeve (esneyen film)",
    "Sleeve type": "Sleeve türü",
    "Film maximum stretch (declared by the film supplier)": "Filmin en fazla esnemesi (film tedarikçisinin beyanı)",
    "Minimum hold stretch": "Tutma için en az esneme",
    "Reserve kept from the film capacity": "Film kapasitesinden ayrılan pay",
    "Export sleeve dieline (SVG + JSON)…": "Sleeve dieline'ını dışa aktar (SVG + JSON)…",
    "Nominal design values from the Design Model (mm_unverified). The sleeve converter must confirm lay-flat, shrink or stretch and artwork pre-distortion.": "Design Model'den nominal tasarım değerleri (mm_unverified). Lay-flat, daralma ya da esneme ve baskı ön-bozulmasını sleeve üreticisi onaylamalıdır.",
    "shrink": "daralma",
    "stretch": "esneme",
    "Largest {word} needed: ": "Gereken en büyük {word}: ",
    "film with reserve: ": "pay düşülmüş film: ",
    "The film can do it.": "Film bunu karşılar.",
    "NOT feasible: the film cannot cover the largest change.": "YAPILAMAZ: film en büyük değişimi karşılayamıyor.",
    "NOT usable: the tube cannot pass the wider part above the sleeve at ": "KULLANILAMAZ: tüp, sleeve'in üstündeki daha geniş bölümden geçemiyor: ",
    "Artwork distorts strongly (over 30 %) at: ": "Baskı güçlü bozulur (%30 üzeri) şu bölgelerde: ",
    "Export sleeve dieline to folder": "Sleeve dieline'ını klasöre aktar",
    "the model is too small to be in millimetres.": "model milimetre cinsinden olamayacak kadar küçük.",
    "no horizontal sections were found in the model.": "modelde yatay kesit bulunamadı.",
    "the sleeve top must be above its bottom.": "sleeve'in üst kenarı alt kenarından yukarıda olmalı.",
    "the sleeve range is outside the model.": "sleeve aralığı modelin dışında.",
    "a value is out of its allowed range.": "bir değer izin verilen aralığın dışında.",
    "a stretch sleeve needs at least 1 % hold stretch.": "stretch sleeve en az %1 tutma esnemesi ister.",
    "the model's mesh cannot be read.": "modelin ağı okunamıyor.",
    "← Back": "← Geri",
    "Choose a part on the left: it is shown on the right. Combine, place and merge work here; Back returns to the pages.": "Soldan bir parça seçin: sağda gösterilir. Birleştirme, yerleştirme ve iç yüzey ekleme burada yapılır; Geri ile sayfalara dönersiniz.",
    "The project's parts (Closure, Body, Assembled) on their own screen.": "Projenin parçaları (Kapak, Gövde, Birleşik) kendi ekranında.",
    "Batch render SKUs (Blender)…": "Toplu SKU görüntüsü…",
    "Batch render SKUs": "SKU'ları toplu görüntüle",
    "Scene folder": "Sahne klasörü",
    "SKU revision": "SKU revizyonu",
    "Add scene folder…": "Sahne klasörü ekle…",
    "Remove selected": "Seçileni kaldır",
    "Scene presets": "Sahne hazır ayarları",
    "Choose empty export folder…": "Boş dışa aktarma klasörü seç…",
    "No export folder chosen.": "Dışa aktarma klasörü seçilmedi.",
    "Also write a .zip (only when every render succeeds)": "Ayrıca .zip yaz (yalnızca tüm görüntülemeler başarılıysa)",
    "Add one prepared scene folder per SKU.": "Her SKU için hazırlanmış bir sahne klasörü ekleyin.",
    "Render batch": "Toplu görüntüle",
    "Cancel batch": "Toplu işi iptal et",
    "A scene folder is what Labels > Render mockup writes (it holds blender_scene_manifest.json). Renders are visual only, not dimensional truth; nothing is uploaded.": "Sahne klasörü, Etiketler > Önizleme oluştur'un yazdığı klasördür (blender_scene_manifest.json içerir). Görüntüler yalnızca görseldir, ölçüsel doğruluk taşımaz; hiçbir şey yüklenmez.",
    "Choose a prepared scene folder (one SKU)": "Hazırlanmış bir sahne klasörü seçin (bir SKU)",
    "Not a scene folder: it has no blender_scene_manifest.json. Use the folder ": "Sahne klasörü değil: blender_scene_manifest.json yok. ",
    "Render mockup wrote.": "Önizleme oluştur'un yazdığı klasörü kullanın.",
    "Type the packaging-library SKU ID and SKU revision of each row.": "Her satıra ambalaj kütüphanesindeki SKU kimliğini ve SKU revizyonunu yazın.",
    "Choose an empty export folder": "Boş bir dışa aktarma klasörü seçin",
    "Add at least one scene folder, tick a preset and choose an export folder.": "En az bir sahne klasörü ekleyin, bir hazır ayar işaretleyin ve dışa aktarma klasörü seçin.",
    "Every row needs a SKU ID and a SKU revision.": "Her satırda SKU kimliği ve SKU revizyonu gerekir.",
    "Rendering {total} image(s)…": "{total} görüntü oluşturuluyor…",
    "Rendering {what} ({number} of {total})…": "{what} görüntüleniyor ({number}/{total})…",
    "Cancelling the batch (Blender is stopped)…": "Toplu iş iptal ediliyor (Blender durduruluyor)…",
    "Not done: ": "Yapılmadı: ",
    "Batch {status}: {rendered} of {total} rendered into {folder}.": "Toplu iş {status}: {total} görüntüden {rendered} tanesi {folder} klasörüne yazıldı.",
    "Failures by error code: ": "Hata koduna göre başarısızlar: ",
    "Zip: ": "Zip: ",
    "Finished renders were kept.": "Biten görüntüler korundu.",
    "High-key even studio light, straight-on; transparent background for white packshots.": "Düz karşıdan, eşit ve parlak stüdyo ışığı; beyaz ürün çekimleri için saydam arka plan.",
    "Eye-level retail-shelf angle under overhead store lighting (no shelf geometry).": "Mağaza tavan ışığı altında göz hizasında raf açısı (raf geometrisi yok).",
    "Close three-quarter view from above, as if held in hand; warm side-window key.": "Elde tutuluyormuş gibi yukarıdan yakın üç çeyrek görünüm; sıcak yan pencere ışığı.",
    "Blender 5.x was not found. Install Blender from blender.org (or put blender on PATH) to render mockups; labels and dielines work without it.": "Blender 5.x bulunamadı. Önizleme oluşturmak için Blender'ı blender.org'dan kurun (veya blender'ı PATH'e ekleyin); etiketler ve dieline'lar onsuz da çalışır.",
    "Pack Sustainability": "Sürdürülebilirlik",
    "Declare pack components, masses, recycled content and recyclability class.": "Ambalaj parçalarını, kütlelerini, geri dönüştürülmüş içeriği ve geri dönüşüm sınıfını beyan edin.",
    "Component": "Parça",
    "Mass per unit (g)": "Birim kütle (g)",
    "Units per pack": "Ambalajdaki adet",
    "Mass source": "Kütle kaynağı",
    "Touches product": "Ürüne temas eder",
    "Recycled content (%)": "Geri dönüştürülmüş içerik (%)",
    "Grade": "Kalite",
    "Colour": "Renk",
    "e.g. blow moulding": "ör. şişirme kalitesi",
    "e.g. natural": "ör. natürel",
    "Weighed": "Tartıldı",
    "Supplier declared": "Tedarikçi beyanı",
    "Estimated": "Tahmini",
    "Recyclability class (declared)": "Geri dönüşüm sınıfı (beyan)",
    "Product net mass per pack": "Ambalajdaki ürünün net kütlesi",
    "Add component": "Parça ekle",
    "Save declaration (JSON)…": "Beyanı kaydet (JSON)…",
    "Open declaration…": "Beyanı aç…",
    "Declare what one sales pack is made of. The figures are arithmetic on these declarations: not a life-cycle assessment, EPR filing or certified claim. The recyclability class is what you declare; PackLab never infers it.": "Bir satış ambalajının nelerden oluştuğunu beyan edin. Değerler bu beyanlar üzerinden yapılan hesaplardır: yaşam döngüsü analizi, EPR (genişletilmiş üretici sorumluluğu) bildirimi veya sertifikalı bir iddia değildir. Geri dönüşüm sınıfı sizin beyan ettiğiniz değerdir; PackLab onu asla tahmin etmez.",
    "e.g. bottle, cap, label": "ör. şişe, kapak, etiket",
    "Cannot compute: ": "Hesaplanamıyor: ",
    "Pack mass: ": "Ambalaj kütlesi: ",
    "Pack-to-product ratio: ": "Ambalaj/ürün oranı: ",
    "Material split: ": "Malzeme dağılımı: ",
    "Recycled content (of declared mass): ": "Geri dönüştürülmüş içerik (beyan edilen kütlede): ",
    "declared for {pct} % of the pack mass": "beyan kapsamı: ambalaj kütlesinin %{pct}",
    "Recyclability class: ": "Geri dönüşüm sınıfı: ",
    "Status: ": "Durum: ",
    "DECLARED": "BEYAN",
    "ESTIMATE": "TAHMİN",
    "Not releasable: ": "Yayınlanamaz: ",
    "Spec release sustainability block: ": "Spesifikasyon yayını sürdürülebilirlik bloğu: ",
    "Save failed: ": "Kaydetme başarısız: ",
    "Declaration saved: ": "Beyan kaydedildi: ",
    "Declaration opened: ": "Beyan açıldı: ",
    "Cannot open: ": "Açılamıyor: ",
    "not a PackLab pack sustainability declaration": "PackLab ambalaj sürdürülebilirlik beyanı değil",
    "Save declaration": "Beyanı kaydet",
    "Open declaration": "Beyanı aç",
    "add at least one component.": "en az bir parça ekleyin.",
    "every component needs a name.": "her parçanın bir adı olmalı.",
    "every component mass must be greater than zero.": "her parçanın kütlesi sıfırdan büyük olmalı.",
    "the product net mass must be greater than zero.": "ürünün net kütlesi sıfırdan büyük olmalı.",
    "the recyclability class must be printable text.": "geri dönüşüm sınıfı yazdırılabilir metin olmalı.",
    "the recyclability class must be 1 to 40 characters.": "geri dönüşüm sınıfı 1 ile 40 karakter arasında olmalı.",
    "the file was changed after it was saved": "dosya kaydedildikten sonra değiştirilmiş",
    "the file holds values this page cannot show exactly (component ids, material code/grade/colour, or more decimals than the page keeps).": "dosyada bu sayfanın tam olarak gösteremediği değerler var (parça kimlikleri, malzeme kodu/sınıfı/rengi veya sayfanın tuttuğundan fazla ondalık).",
    "Components of one sales pack": "Bir satış ambalajının parçaları",
    "Remove": "Kaldır",
    "Remove component": "Parçayı kaldır",
    "the recyclability class must be text.": "geri dönüşüm sınıfı metin olmalı.",
    "the material is not one PackLab knows.": "malzeme PackLab'ın bildiği bir malzeme değil.",
    "the mass source is not one PackLab knows.": "kütle kaynağı PackLab'ın bildiği bir kaynak değil.",
    "'touches product' must be true or false.": "'ürüne temas eder' doğru ya da yanlış olmalı.",
    "recycled content must be between 0 and 100 %.": "geri dönüştürülmüş içerik %0 ile %100 arasında olmalı.",
    "units per pack must be a whole number of at least 1.": "ambalajdaki adet en az 1 olan bir tam sayı olmalı.",
    "two components have the same id.": "iki parçanın kimliği aynı.",
    "a component mass is estimated; a release needs weighed or supplier-declared masses.": "bir parçanın kütlesi tahmini; yayın için tartılmış veya tedarikçinin beyan ettiği kütleler gerekir.",
    # PL-0537 Automated Studio Setup
    "Studio Setup": "Foto Stüdyosu",
    "Learn where each unit's stop button is: a move keeps going if the Bluetooth link drops.": "Her ünitenin durdurma düğmesinin yerini öğrenin: Bluetooth bağlantısı koparsa hareket sürer.",
    "Note each unit's Bluetooth address: several units of one model can be in range.": "Her ünitenin Bluetooth adresini not edin: aynı modelden birkaç ünite menzilde olabilir.",
    "Bluetooth LE, its own connection.": "Bluetooth LE, kendi bağlantısı.",
    "Bluetooth LE, its own connection (not paired with the head).": "Bluetooth LE, kendi bağlantısı (kafayla eşleştirilmez).",
    "Bluetooth LE (edelkrone SDK), its own connection.": "Bluetooth LE (edelkrone SDK), kendi bağlantısı.",
    "Jib": "Jib",
    "What to buy, how it connects and how to set up the automatic photo station.": "Otomatik fotoğraf istasyonu için ne alınacağı, neyin neye bağlanacağı ve nasıl kurulacağı.",
    "Guide only: this page does not control any device. The station is not bought yet; the vendor answered the technical questions in writing (2026-12-14), but nothing has been tried on a real unit.": "Yalnızca rehber: bu sayfa hiçbir cihazı kontrol etmez. İstasyon henüz alınmadı; satıcı teknik soruları yazılı cevapladı (14.12.2026), ama gerçek bir ünitede hiçbir şey denenmedi.",
    "Take the photos with": "Fotoğrafları çeken cihaz",
    "iPhone": "iPhone",
    "Camera": "Fotoğraf makinesi",
    "Shopping": "Alışveriş",
    "Connections": "Bağlantılar",
    "Setup": "Kurulum",
    "Recipe and format": "Çekim formatı",
    "Cameras": "Makineler",
    "edelkrone JibPLUS v2": "edelkrone JibPLUS v2",
    "Moves the camera up and down for the five rings and over the product for the top-down shot.": "Kamerayı beş halka için yukarı aşağı ve tepeden çekim için ürünün üstüne taşır.",
    "Vendor: SDK-controllable on its own (not as one set with the head).": "Satıcı: SDK ile tek başına kontrol edilir (kafayla tek set olarak değil).",
    "edelkrone HeadPLUS v3": "edelkrone HeadPLUS v3",
    "Pan/tilt head on the jib; holds and aims the camera.": "Jibin üstündeki yatay/dikey dönen kafa; kamerayı tutar ve yönlendirir.",
    "Part of the PackShot MASTER set.": "PackShot MASTER setinin parçası.",
    "edelkrone HeadONE + Turntable Module": "edelkrone HeadONE + Döner Tabla Modülü",
    "Turns the product in 16 steps of 22.5 degrees.": "Ürünü 22,5 derecelik 16 adımda döndürür.",
    "Vendor: the Medium platter is enough for 3.5 kg (rated 9 kg); keep heavy products centred.": "Satıcı: 3,5 kg için Orta tabla yeterli (9 kg'a kadar); ağır ürünleri ortalayın.",
    "edelkrone AC/DC Adapter PLUS (9 V 6 A) or a Power Module": "edelkrone AC/DC Adapter PLUS (9 V 6 A) veya bir Power Module",
    "Powers the units; a Power Module feeds up to 4 devices from one adapter.": "Üniteleri besler; bir Power Module tek adaptörle 4 cihaza kadar besler.",
    "Vendor's suggestion; HeadONE v2 runs from a Power Module through an LP-E6 dummy battery.": "Satıcının önerisi; HeadONE v2, Power Module'den LP-E6 sahte pil ile beslenir.",
    "Tripod X PRO or Tripod X Rapid for the jib": "Jib için Tripod X PRO veya Tripod X Rapid",
    "Holds the jib beside the table.": "Jibi masanın yanında tutar.",
    "Vendor's suggestion.": "Satıcının önerisi.",
    "Windows PC with Bluetooth LE": "Bluetooth LE'li Windows bilgisayar",
    "Runs PackLab Studio and the edelkrone SDK.": "PackLab Studio'yu ve edelkrone SDK'sını çalıştırır.",
    "Vendor: one Bluetooth connection per unit (three) from one PC.": "Satıcı: tek PC'den her ünite için ayrı Bluetooth bağlantısı (üç adet).",
    "Two soft continuous lights and a plain matte background": "İki yumuşak sürekli ışık ve düz mat fon",
    "Even light without hard shadows; a plain background makes the object outline easy to cut.": "Sert gölgesiz eşit ışık; düz fon nesnenin dış hattının kolay ayrılmasını sağlar.",
    "Buy locally; no PackLab requirement on brand.": "Yerelden alınır; PackLab'in marka şartı yok.",
    "iPhone with the PackLab Capture app": "PackLab Capture uygulamalı iPhone",
    "Takes the photos; Studio presses the shutter over Wi-Fi.": "Fotoğrafları çeker; deklanşöre Studio Wi-Fi üzerinden basar.",
    "Already available.": "Zaten var.",
    "Phone holder for the head": "Kafa için telefon tutucu",
    "Fixes the iPhone on the head so it cannot slip.": "iPhone'u kafaya kaymayacak şekilde sabitler.",
    "Buy locally.": "Yerelden alınır.",
    "A camera from the supported list, with a fixed lens": "Desteklenen listeden bir fotoğraf makinesi ve sabit objektif",
    "Takes the photos; Canon and Nikon over USB, Sony over Wi-Fi only.": "Fotoğrafları çeker; Canon ve Nikon USB ile, Sony yalnızca Wi-Fi ile.",
    "Choose from the Cameras tab when the time comes.": "Zamanı gelince Makineler sekmesinden seçin.",
    "USB cable for the camera and the free digiCamControl program": "Makine için USB kablo ve ücretsiz digiCamControl programı",
    "Lets the PC fire the camera and receive each photo in a folder.": "Bilgisayarın makineyi çektirmesini ve her fotoğrafı bir klasöre almasını sağlar.",
    "Listed by digiCamControl, not tested by PackLab.": "digiCamControl listesinde var, PackLab tarafından test edilmedi.",
    "edelkrone shutter cable for your camera brand": "Makinenizin markasına uygun edelkrone deklanşör kablosu",
    "Backup trigger from the head (about $23 on sale, $29 regular; vendor's site 2026-12-14).": "Kafadan yedek tetik (indirimde yaklaşık 23 $, normalde 29 $; satıcı sitesi 14.12.2026).",
    "Choose the brand on the vendor's product page.": "Markayı satıcının ürün sayfasında seçin.",
    "PC": "Bilgisayar",
    "HeadONE turntable": "HeadONE döner tabla",
    "Same Wi-Fi network; pair in Capture Inbox (PackLab Capture app).": "Aynı Wi-Fi ağı; Tarama Gelen Kutusu'nda eşleştirin (PackLab Capture uygulaması).",
    "USB cable (Sony: Wi-Fi); digiCamControl saves each photo to a watch folder.": "USB kablo (Sony'de Wi-Fi); digiCamControl her fotoğrafı izlenen klasöre kaydeder.",
    "Head": "Kafa",
    "edelkrone shutter cable (backup trigger).": "edelkrone deklanşör kablosu (yedek tetik).",
    "Lights": "Işıklar",
    "Mains power": "Şebeke elektriği",
    "Not connected to the PC.": "Bilgisayara bağlanmaz.",
    "Put the turntable on a steady table with the plain background behind it.": "Döner tablayı sağlam bir masaya koyun, düz fonu arkasına yerleştirin.",
    "Set the jib on its stand beside the table and mount the head on the jib.": "Jibi ayağıyla masanın yanına kurun ve kafayı jibe takın.",
    "Fix the iPhone on the head with the phone holder, main (1x) lens free.": "iPhone'u telefon tutucuyla kafaya sabitleyin, ana (1x) lens açıkta kalsın.",
    "Mount the camera; plug in the USB cable (Sony: Wi-Fi) and the shutter cable.": "Makineyi takın; USB kabloyu (Sony'de Wi-Fi) ve deklanşör kablosunu bağlayın.",
    "Switch the units on and close the edelkrone phone app (it blocks the PC).": "Üniteleri açın ve edelkrone telefon uygulamasını kapatın (bilgisayarı engeller).",
    "Open PackLab Capture on the iPhone and pair it with Studio in Capture Inbox.": "iPhone'da PackLab Capture'ı açın ve Tarama Gelen Kutusu'nda Studio ile eşleştirin.",
    "Start digiCamControl and set its download folder (the watch folder).": "digiCamControl'ü başlatın ve indirme klasörünü (izlenen klasör) ayarlayın.",
    "Set the camera by hand to the format on the 'Recipe and format' tab (manual, fixed focus).": "Makineyi elle 'Çekim formatı' sekmesindeki formata ayarlayın (manuel, sabit odak).",
    "Measure the rig (pivot height, arm length, distance to the platter) once.": "Düzeneği bir kez ölçün (mafsal yüksekliği, kol uzunluğu, tablaya uzaklık).",
    "Put the A4 scale mat on the turntable for scale.": "Ölçek için A4 matını tablaya koyun.",
    "Take a test shot and check focus, exposure and background.": "Deneme çekimi yapın; odağı, pozlamayı ve fonu kontrol edin.",
    "Start the 81-shot run on the Capture Station page.": "81 çekimlik turu Çekim İstasyonu sayfasından başlatın.",
    "Rig units": "Rig üniteleri",
    "One switched power strip": "Anahtarlı tek bir grup priz",
    "Within the operator's reach; switching it off is the emergency stop.": "Operatörün elinin altında; kapatmak acil durdurmadır.",
    "Feed every unit through one switched power strip (adapters or Power Module, no batteries) within the operator's reach.": "Bütün üniteleri, operatörün elinin altındaki anahtarlı tek bir grup prizden besleyin (adaptör ya da Power Module, pil değil).",
    "Test the power cut before the first real run: start a move, switch the strip off; every unit must stop. No unattended run before this test.": "İlk gerçek çekimden önce güç kesmeyi deneyin: bir hareket başlatın, grup prizi kapatın; her ünite durmalı. Bu deneme yapılmadan gözetimsiz çekim yok.",
    "Lens: {value}": "Lens: {value}",
    "Focus: {value}": "Odak: {value}",
    "Exposure: {value}": "Pozlama: {value}",
    "White balance: {value}": "Beyaz dengesi: {value}",
    "File format: {value}": "Dosya biçimi: {value}",
    "Wait after each move: {value} s": "Her hareketten sonra bekleme: {value} sn",
    "ISO: {value}": "ISO: {value}",
    "Shutter: 1/{value} s": "Enstantane: 1/{value} sn",
    "Aperture: f/{value}": "Diyafram: f/{value}",
    "White balance: {value} K": "Beyaz dengesi: {value} K",
    "Shutter cable signal: {value} s": "Deklanşör kablosu sinyali: {value} sn",
    "Starting values for a first test shot, not measured settings.": "İlk deneme çekimi için başlangıç değerleri; ölçülmüş ayarlar değil.",
    "main_1x": "ana kamera (1x)",
    "locked_after_first_shot": "ilk çekimden sonra kilitli",
    "jpeg": "JPEG",
    "fixed_prime_or_fixed_zoom_position": "sabit objektif veya sabit zoom konumu",
    "manual_set_once": "manuel, bir kez ayarlanır",
    "manual": "manuel",
    "fixed_kelvin": "sabit Kelvin",
    "jpeg_plus_raw": "JPEG + RAW",
    "{rings} rings at {angles} degrees x {stops} turntable stops of {step} degrees, plus 1 top-down shot = {total} photos.": "{angles} derecede {rings} halka x {step} derecelik {stops} tabla durağı, artı 1 tepeden çekim = {total} fotoğraf.",
    "Shooting recipe": "Çekim planı",
    "Capture format": "Çekim formatı",
    "Source: {url} (retrieved {date}). Listed by digiCamControl, not tested by PackLab.": "Kaynak: {url} ({date} tarihinde alındı). digiCamControl listesinde var, PackLab tarafından test edilmedi.",
    "Search model, e.g. EOS R6": "Model arayın, ör. EOS R6",
    "Make": "Marka",
    "Model": "Model",
    "Connection": "Bağlantı",
    "Control": "Kontrol",
    "Live view": "Canlı görüntü",
    "Bulb": "Bulb",
    "Record video": "Video kaydı",
    "Yes": "Evet",
    "No": "Hayır",
    "USB": "USB",
    "Wi-Fi only": "Yalnızca Wi-Fi",
    "Check the source": "Kaynağa bakın",
}
