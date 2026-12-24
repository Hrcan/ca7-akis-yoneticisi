# CA-7 İş Akışı Yöneticisi

IBM CA-7 `LJOB` çıktıları (`.txt`) için **sıfır donma (Not Responding yok)** ve **60 FPS HTML5 Canvas** görsel akış motoruyla geliştirilmiş bağımsız analiz ve görselleştirme uygulamasıdır.

> **Sürüm:** `v0.1.0` · **Mimari:** Python (FastAPI + SQLite + openpyxl) + Offline 60 FPS Canvas Web Arayüzü · **Paket:** Windows Kurulum `.exe` & Portable `.zip`

---

## Öne Çıkan Özellikler
- **Sıfır Donma Mimarisi:** Arayüz (Edge/Chrome uygulama penceresi) ile veri işleme (FastAPI + SQLite bellek içi graf önbelleği) ayrı süreçlerde çalışır — 12.000+ iş ve 2.500+ düğümlü dev akışlarda dahi arayüz kilitlenmez.
- **60 FPS Viewport-Culled Canvas Graf:**
  - İmleç merkezli fare tekerleği zoom, sürükleyerek gezinme
  - **Tek tık:** Seçili kartın gelen/giden oklarını parlak vurgula, arka planı soluklaştır
  - **Çift tık:** Herhangi bir kartı (veya `/JCL` beraber çalışmaz kartının asıl işini) merkez iş yap
  - **`Derinlik: Oto / ±2 / ±3 / ±5 / ±10 / Tümü`** akıllı derinlik penceresi
  - **`/ Göster`** anahtarı ile beraber çalışmaz (`/JCL`) kartlarını tek tıkla gizle/göster
  - **İlk İş / Seçili / Son İş / Sığdır / PNG Kaydet** kısayolları
- **Sanal Kaydırmalı Sol İş Listesi:** 12.000+ işi anlık 200 ms debounce arama, `Sadece Aktif`, `Sadece Bağımlı` ve varsayılan kapalı `/ Göster` filtreleriyle 60 FPS listeler.
- **Tam CA-7 Analiz Araçları:** Çoklu `SCHID` filtresi, `SCHEDULES` tablosu, *Ağaç Listesi*, 12 sütunlu *İş Künyesi* (Jülyen tarih dönüşümlü), *Akış Şablonu* (`.txt` / 4 sekmeli `.xlsx`) ve **Sabit Dosya Delta Senkronizasyon** (*Silinen Akışlar* arşivi).
- **%100 Çevrimdışı (Offline):** Hiçbir harici CDN bağlantısı kullanmaz; kurumsal kapalı ağlarda sorunsuz çalışır.
- **4 Tema:** *Açık*, *Koyu*, *Arctic Ice* ve *Cyber Lime*.

## Kurulum & Çalıştırma
### Hazır Windows Paketleri (Önerilen)
[GitHub Releases](https://github.com/Hrcan/ca7-akis-yoneticisi/releases) sayfasından:
- **`CA7_Akis_Yoneticisi_Kurulum_v0.1.0.exe`** — Türkçe kurulum sihirbazı
- **`CA7_Akis_Yoneticisi_Portable_v0.1.0.zip`** — Kurulumsuz taşınabilir sürüm

### Kaynaktan Çalıştırma
```bash
git clone https://github.com/Hrcan/ca7-akis-yoneticisi.git
cd ca7-akis-yoneticisi
pip install -r requirements.txt
python -m app.main
```

### Testleri Çalıştırma
```bash
python -m unittest discover -s tests -v
```
