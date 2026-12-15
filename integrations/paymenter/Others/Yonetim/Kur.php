<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Models\Currency;
use App\Models\Price;
use App\Models\Setting;
use App\Providers\SettingsProvider;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Http;

/**
 * Döviz kurları: TCMB'nin günlük kurlarıyla (today.xml, döviz satış) USD ve EUR fiyatları TL fiyatlardan üretilir.
 * Her gün 15:45'te ve Yönetim > Döviz kurları sayfasından elle güncellenir. Ana sayfada kur şeridi gösterilir;
 * müşteri para birimini değiştirince ürün fiyatları o para biriminde görünür.
 */
class Kur
{
    public const PARALAR = [
        'USD' => ['ad' => 'ABD Doları', 'on' => '$', 'son' => null, 'bicim' => '1,000.00'],
        'EUR' => ['ad' => 'Euro', 'on' => '€', 'son' => null, 'bicim' => '1.000,00'],
    ];

    public const TCMB = 'https://www.tcmb.gov.tr/kurlar/today.xml';

    /** Ayarlar: aktif mi, kâr payı (%), kurlar ve tarih */
    public static function durum(): array
    {
        $k = fn ($a, $d = null) => config('settings.' . $a, $d);

        return [
            'aktif' => (string) $k('kur_aktif', '1') === '1',
            'marj' => (float) $k('kur_marj', 0),
            'serit' => (string) $k('kur_serit', '1') === '1',
            'kurlar' => ['USD' => (float) $k('kur_usd', 0), 'EUR' => (float) $k('kur_eur', 0)],
            'tarih' => (string) $k('kur_tarih', ''),
            'hata' => (string) $k('kur_hata', ''),
        ];
    }

    private static function yaz(string $key, $value): void
    {
        Setting::updateOrCreate(['key' => $key, 'settingable_type' => null, 'settingable_id' => null],
            ['value' => (string) $value, 'type' => 'string']);
    }

    /** TCMB'den kurları çeker: ['USD' => 34.1234, 'EUR' => ..., 'tarih' => '14.12.2026'] */
    public static function cek(): array
    {
        $r = Http::timeout(20)->retry(2, 2000)->accept('application/xml')->get(self::TCMB);
        if (!$r->successful()) {
            throw new \RuntimeException('TCMB yanıt vermedi (HTTP ' . $r->status() . ')');
        }
        $xml = @simplexml_load_string($r->body());
        if (!$xml) {
            throw new \RuntimeException('TCMB kur dosyası okunamadı');
        }
        $out = ['tarih' => (string) ($xml['Tarih'] ?? date('d.m.Y'))];
        foreach ($xml->Currency as $c) {
            $kod = (string) $c['CurrencyCode'];
            if (isset(self::PARALAR[$kod])) {
                $v = (float) str_replace(',', '.', (string) ($c->ForexSelling ?: $c->BanknoteSelling));
                $birim = max(1, (int) $c->Unit);
                if ($v > 0) {
                    $out[$kod] = $v / $birim;
                }
            }
        }
        foreach (array_keys(self::PARALAR) as $kod) {
            if (empty($out[$kod])) {
                throw new \RuntimeException("TCMB kur dosyasında $kod yok");
            }
        }

        return $out;
    }

    /** Kurları günceller ve USD/EUR fiyatlarını TL fiyatlardan yeniden hesaplar. Hata olursa son kurlar kalır. */
    public static function guncelle(bool $kurCek = true): array
    {
        $d = self::durum();
        if ($kurCek) {
            try {
                $k = self::cek();
                self::yaz('kur_usd', round($k['USD'], 4));
                self::yaz('kur_eur', round($k['EUR'], 4));
                self::yaz('kur_tarih', $k['tarih']);
                self::yaz('kur_hata', '');
                $d['kurlar'] = ['USD' => $k['USD'], 'EUR' => $k['EUR']];
            } catch (\Throwable $e) {
                self::yaz('kur_hata', mb_substr(now()->format('d.m.Y H:i') . ': ' . $e->getMessage(), 0, 250));
                SettingsProvider::flushCache();
                if (!$d['kurlar']['USD']) {
                    throw $e;
                }
            }
        }
        $n = $d['aktif'] ? self::fiyatlariUret($d['kurlar'], $d['marj']) : 0;
        SettingsProvider::flushCache();

        return ['kurlar' => $d['kurlar'], 'fiyat' => $n];
    }

    /** Para birimlerini oluşturur, her TL fiyatı için USD/EUR fiyatını yazar (elle girilenler de güncellenir). */
    public static function fiyatlariUret(array $kurlar, float $marj = 0): int
    {
        $ana = config('settings.default_currency', 'TRY');
        if ($ana !== 'TRY') {
            return 0; // kurlar TL'ye göre; ana para birimi TL değilse dokunulmaz
        }
        $n = 0;
        DB::transaction(function () use ($kurlar, $marj, &$n) {
            foreach (self::PARALAR as $kod => $p) {
                if (!Currency::where('code', $kod)->exists()) {
                    Currency::create(['code' => $kod, 'name' => $p['ad'], 'prefix' => $p['on'], 'suffix' => $p['son'], 'format' => $p['bicim']]);
                }
                $kur = (float) ($kurlar[$kod] ?? 0);
                if ($kur <= 0) {
                    continue;
                }
                $carpan = (1 + $marj / 100) / $kur;
                foreach (Price::where('currency_code', 'TRY')->get() as $tl) {
                    $v = ['price' => round((float) $tl->price * $carpan, 2), 'setup_fee' => $tl->setup_fee === null ? null : round((float) $tl->setup_fee * $carpan, 2)];
                    $mevcut = Price::where('plan_id', $tl->plan_id)->where('currency_code', $kod)->first();
                    if ($mevcut) {
                        if ((float) $mevcut->price !== $v['price'] || $mevcut->setup_fee != $v['setup_fee']) {
                            $mevcut->update($v);
                            $n++;
                        }
                    } else {
                        Price::create($v + ['plan_id' => $tl->plan_id, 'currency_code' => $kod]);
                        $n++;
                    }
                }
            }
        });

        return $n;
    }

    /** Tutarı başka para birimine çevirir (TL üzerinden). Kur yoksa null. */
    public static function cevir(float $tutar, string $kaynak, string $hedef): ?float
    {
        if ($kaynak === $hedef) {
            return $tutar;
        }
        $k = self::durum()['kurlar'];
        $tl = $kaynak === 'TRY' ? $tutar : (($k[$kaynak] ?? 0) > 0 ? $tutar * $k[$kaynak] : null);
        if ($tl === null) {
            return null;
        }

        return $hedef === 'TRY' ? $tl : (($k[$hedef] ?? 0) > 0 ? $tl / $k[$hedef] : null);
    }

    /** Hizmet ücretini sayfada seçili para biriminde yaklaşık olarak gösterir: "≈ $12.34" (aynıysa null). */
    public static function yaklasik(float $tutar, string $kaynak): ?string
    {
        $hedef = session('currency', config('settings.default_currency'));
        if (!$hedef || $hedef === $kaynak) {
            return null;
        }
        $v = self::cevir($tutar, $kaynak, $hedef);
        $para = $v === null ? null : Currency::find($hedef);

        return $para ? '≈ ' . (new \App\Classes\Price(['price' => round($v, 2), 'currency' => $para])) : null;
    }
}
