# Caliper-free owner procedure: measure a bottle with a ruler or tape

Owner decision 2026-12-04: no caliper is available, so ruler/tape ground truth is allowed.
A ruler or tape record is **coarse verification only**. It is never reported as
caliper-grade, and it can never make a measurement eligible for mould use (PL-0224 reason
`ground_truth_not_caliper_grade`). No values in this document are measurements.

## English

You need: a steel or rigid plastic ruler (1 mm divisions), or a tape measure; two flat
books or boxes with straight sides; the printed PackLab mat with its 100 mm bar.

**Do NOT lay a flexible ruler or tape over the curved surface of the bottle.** That gives
an arc length (the distance around the curve), not the width or depth. Every reading must
be a straight distance between two parallel flat blocks (books/boxes), as in steps 2 and 3.

1. **Check the ruler against the mat's 100 mm bar.** Lay the ruler along the bar. Read it
   with your eye straight above the mark. Write the reading down (for example "100.0").
   If it is more than 1 mm away from 100, stop: the print or the ruler is wrong. Keep this
   note; its safe reference (`ref:...`) goes into `calibration_record_reference`.
2. **Height.** Stand the bottle on a flat table. Put a book flat on top of the cap, level.
   Stand the ruler upright next to the bottle, zero end on the table. Read where the
   underside of the book meets the ruler. Eye level with the mark.
3. **Max width and max depth.** Place two books on the table, one on each side of the
   bottle, touching its widest part, sides parallel. Remove the bottle and measure the gap
   between the books with the ruler. Turn the bottle 90 degrees and repeat for depth.
   For a round bottle, width and depth are both the diameter.
4. **Repeat.** Take each measurement 2 or 3 times, lifting and re-placing the books each
   time. Write every reading down in mm. Do not round them to look the same.
5. **Record.** One `ground_truth` per dimension in the existing record format
   (`physical-benchmark-record.schema.json`):
   - `instrument_type`: `"ruler"` or `"tape"`;
   - `resolution_mm`: the smallest division (usually `1.0`);
   - `repeated_readings_mm`: all readings (at least 2 are needed for a complete record);
   - `value_mm`: the mean of the readings;
   - `uncertainty_mm`: at least `resolution_mm / 2 + allowance + (max reading - min reading) / 2`,
     where allowance is 0.25 mm for a ruler (parallax) and 0.5 mm for a tape (parallax,
     hook play, sag). Software refuses a smaller value. Worked arithmetic for a 1 mm ruler
     whose readings span 1 mm (max - min): 0.5 + 0.25 + 0.5 = 1.25 mm.
   - `caliper_reference`: safe reference of the ruler/tape you used (the field name is
     historical; it holds the instrument reference);
   - `calibration_record_reference`: safe reference of the step 1 note.

## Türkçe

Gerekenler: çelik ya da sert plastik cetvel (1 mm çizgili) veya şerit metre; düz kenarlı
iki kitap ya da kutu; 100 mm çubuğu olan basılı PackLab matı.

**Esnek cetveli ya da şerit metreyi şişenin kavisli yüzeyine sarmayın.** Bu, eğri boyunca
ölçülen yay uzunluğunu verir; en veya derinliği vermez. Her okuma, 2. ve 3. adımlardaki
gibi iki paralel düz blok (kitap/kutu) arasındaki düz mesafe olmalıdır.

1. **Cetveli matın 100 mm çubuğuyla kontrol edin.** Cetveli çubuğun yanına koyun. Gözünüz
   tam çizginin üstünde olsun. Okuduğunuz değeri yazın (örnek "100.0"). 100'den 1 mm'den
   fazla farklıysa durun: baskı ya da cetvel hatalı. Bu notu saklayın; güvenli referansı
   (`ref:...`) `calibration_record_reference` alanına girer.
2. **Yükseklik.** Şişeyi düz masaya dik koyun. Kapağın üstüne bir kitabı düz yatırın.
   Cetveli şişenin yanına dik tutun, sıfır ucu masada. Kitabın alt yüzünün cetvele
   değdiği yeri okuyun. Göz çizgiyle aynı hizada olsun.
3. **En geniş en ve derinlik.** Şişenin iki yanına birer kitap koyun, en geniş yerine
   değsin, kitaplar birbirine paralel olsun. Şişeyi çekin, iki kitap arasını cetvelle
   ölçün. Şişeyi 90 derece çevirip derinlik için tekrarlayın. Yuvarlak şişede ikisi de
   çaptır.
4. **Tekrar.** Her ölçümü 2 ya da 3 kez yapın; her seferinde kitapları kaldırıp yeniden
   yerleştirin. Her okumayı mm olarak yazın. Aynı görünsün diye yuvarlamayın.
5. **Kayıt.** Her ölçü için mevcut kayıt formatında bir `ground_truth` (yukarıdaki
   English adım 5 ile aynı alanlar): `instrument_type` `"ruler"` veya `"tape"`,
   `resolution_mm` en küçük çizgi (genelde `1.0`), tüm okumalar, ortalama `value_mm`,
   ve en az `resolution_mm / 2 + pay + (en büyük - en küçük okuma) / 2` kadar
   `uncertainty_mm` (pay: cetvel 0.25 mm, şerit metre 0.5 mm). Daha küçüğünü yazılım
   reddeder.

## What this evidence can and cannot do

- Can: a coarse physical check of PackLab overall dimensions at the ruler's own
  uncertainty (typically about +/-0.75 to 1.5 mm). PL-0221 groups built from it are
  labelled `ground_truth_grade: COARSE_RULER_TAPE`, and their tolerance floor is
  `2 * uncertainty_mm`, so they are never tighter than the ruler can verify.
- Cannot: caliper-grade claims, neck-finish or wall-thickness verification (sub-millimetre
  features), the reconstruction backend benchmark (`PHYSICAL_CALIPER` authority refuses
  ruler/tape truth with `physical_ground_truth_not_caliper_grade`), or mould-use eligibility.
