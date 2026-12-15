<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Models\InvoiceItem;
use App\Models\Plan;
use App\Models\Price;
use App\Models\Product;
use App\Models\Service;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\DB;
use Illuminate\Support\Facades\Storage;

/**
 * Toplu zam: seçilen hizmetlerin kayıtlı (yenileme) fiyatını topluca günceller.
 * Paymenter yenileme faturasını ürün fiyatından değil hizmete kayıtlı fiyattan keser; ürün fiyatını değiştirmek
 * mevcut müşterileri etkilemez. Burada üç yöntem var: güncel ürün fiyatına eşitle, yüzde, sabit tutar.
 * İsteğe bağlı olarak ürün plan fiyatları (yeni satışlar) ve ödenmemiş yenileme faturaları da güncellenir.
 * Her işlem storage/app/yonetim-zam/ altına kaydedilir ve geri alınabilir.
 */
class Zam
{
    public const DURUMLAR = ['active' => 'Aktif', 'suspended' => 'Askıda', 'pending' => 'Beklemede'];

    private const KLASOR = 'yonetim-zam';

    private const BIRIM = ['day' => 'Gün', 'week' => 'Hafta', 'month' => 'Ay', 'year' => 'Yıl'];

    /** Hizmetlerin kullandığı fatura dönemleri: ['1_month' => '1 Ay', ...] */
    public static function donemler(): array
    {
        return Plan::where('priceable_type', Product::class)->where('type', 'recurring')
            ->select('billing_period', 'billing_unit')->distinct()->get()
            ->sortBy(fn ($p) => [array_search($p->billing_unit, array_keys(self::BIRIM)), $p->billing_period])
            ->mapWithKeys(fn ($p) => [$p->billing_period . '_' . $p->billing_unit => $p->billing_period . ' ' . (self::BIRIM[$p->billing_unit] ?? $p->billing_unit)])
            ->all();
    }

    private static function donemFiltresi($q, array $donemler): void
    {
        $q->where(function ($q) use ($donemler) {
            foreach ($donemler as $d) {
                [$sure, $birim] = array_pad(explode('_', $d, 2), 2, '');
                $q->orWhere(fn ($q) => $q->where('billing_period', (int) $sure)->where('billing_unit', $birim));
            }
        });
    }

    /** Seçime uyan ürün kimlikleri (null = tüm ürünler). */
    private static function urunler(array $a): ?array
    {
        if (!empty($a['urunler'])) {
            return array_map('intval', $a['urunler']);
        }
        if (!empty($a['kategoriler'])) {
            return Product::whereIn('category_id', $a['kategoriler'])->pluck('id')->all();
        }

        return null;
    }

    private static function yeniTutar(float $eski, array $a): float
    {
        $d = (float) $a['deger'];

        return round($a['yontem'] === 'yuzde' ? $eski * (1 + $d / 100) : $eski + $d, 2);
    }

    /**
     * Seçime göre yapılacak değişiklikleri hesaplar (veritabanına yazmaz).
     *
     * @return array{hizmetler: array, fiyatlar: array}
     */
    public static function hesapla(array $a): array
    {
        $urunler = self::urunler($a);
        $donemler = array_values(array_filter($a['donemler'] ?? []));
        $q = Service::with(['user', 'product', 'plan.prices', 'configs.configValue', 'coupon', 'currency'])
            ->whereIn('status', $a['durumlar'] ?: ['active'])
            ->when($urunler !== null, fn ($q) => $q->whereIn('product_id', $urunler))
            ->when(!empty($a['para']), fn ($q) => $q->where('currency_code', $a['para']))
            ->when($donemler, fn ($q) => $q->whereHas('plan', fn ($p) => self::donemFiltresi($p, $donemler)))
            ->orderBy('id');

        $faturalar = InvoiceItem::where('reference_type', Service::class)
            ->whereHas('invoice', fn ($i) => $i->where('status', 'pending'))
            ->get(['id', 'invoice_id', 'reference_id', 'price'])->groupBy('reference_id');

        $hizmetler = [];
        foreach ($q->get() as $s) {
            $eski = round((float) $s->price, 2);
            $not = null;
            if ($a['yontem'] === 'guncel') {
                if ($s->plan?->type !== 'free' && $s->plan?->price($s->currency_code)->price === null) {
                    $not = 'Planın ' . $s->currency_code . ' fiyatı yok, atlandı';
                    $yeni = $eski;
                } else {
                    $yeni = round((float) $s->calculatePrice(), 2);
                }
            } else {
                $yeni = self::yeniTutar($eski, $a);
            }
            if ($yeni < 0 || ($yeni <= 0 && $eski > 0)) {
                $not = 'Yeni fiyat 0 veya altında, atlandı';
                $yeni = $eski;
            }
            $fatura = $faturalar->get($s->id, collect())->first();
            $hizmetler[] = [
                'id' => $s->id,
                'musteri' => trim(($s->user?->name ?? '') . ' (' . ($s->user?->email ?? '-') . ')'),
                'urun' => $s->product?->name ?? '-',
                'plan' => $s->plan?->name ?? '-',
                'para' => $s->currency_code,
                'durum' => self::DURUMLAR[$s->status] ?? $s->status,
                'bitis' => $s->expires_at ? \Illuminate\Support\Carbon::parse($s->expires_at)->format('d.m.Y') : null,
                'eski' => $eski,
                'yeni' => $yeni,
                'degisir' => $not === null && abs($yeni - $eski) >= 0.005,
                'fatura' => $fatura ? ['kalem' => $fatura->id, 'fatura' => $fatura->invoice_id, 'tutar' => round((float) $fatura->price, 2)] : null,
                'not' => $not,
            ];
        }

        // ürün plan fiyatları (yeni satışlar): yalnız yüzde yönteminde
        $fiyatlar = [];
        if ($a['yontem'] === 'yuzde' && !empty($a['urun_fiyati'])) {
            $kurOto = Kur::durum()['aktif'] && config('settings.default_currency', 'TRY') === 'TRY';
            $plan = Plan::where('priceable_type', Product::class)
                ->when($urunler !== null, fn ($q) => $q->whereIn('priceable_id', $urunler))
                ->when($donemler, fn ($q) => self::donemFiltresi($q, $donemler))
                ->where('type', '!=', 'free')->with('priceable')->get()->keyBy('id');
            $prices = Price::whereIn('plan_id', $plan->keys())
                ->when($kurOto, fn ($q) => $q->where('currency_code', 'TRY'))
                ->when(!$kurOto && !empty($a['para']), fn ($q) => $q->where('currency_code', $a['para']))
                ->orderBy('plan_id')->get();
            foreach ($prices as $p) {
                $eski = round((float) $p->price, 2);
                $yeni = self::yeniTutar($eski, $a);
                if ($yeni > 0 && abs($yeni - $eski) >= 0.005) {
                    $pl = $plan[$p->plan_id];
                    $fiyatlar[] = ['id' => $p->id, 'urun' => $pl->priceable?->name ?? '-', 'plan' => $pl->name,
                        'para' => $p->currency_code, 'eski' => $eski, 'yeni' => $yeni];
                }
            }
        }

        return ['hizmetler' => $hizmetler, 'fiyatlar' => $fiyatlar];
    }

    /** Hesaplanan değişiklikleri uygular ve geri alınabilmesi için kaydeder. */
    public static function uygula(array $a, string $ozet): array
    {
        $h = self::hesapla($a);
        $kayit = ['zaman' => now()->format('Y-m-d H:i:s'), 'kullanici' => Auth::user()?->name, 'ozet' => $ozet,
            'hizmetler' => [], 'fiyatlar' => [], 'faturalar' => [], 'geri_alindi' => null];

        DB::transaction(function () use ($h, $a, &$kayit) {
            foreach ($h['hizmetler'] as $r) {
                if (!$r['degisir']) {
                    continue;
                }
                $s = Service::lockForUpdate()->find($r['id']);
                if (!$s || abs((float) $s->price - $r['eski']) >= 0.005) {
                    continue; // önizlemeden sonra başka biri değiştirdiyse dokunma
                }
                $s->price = $r['yeni'];
                $s->save();
                $kayit['hizmetler'][] = ['id' => $r['id'], 'eski' => $r['eski'], 'yeni' => $r['yeni']];

                // ödenmemiş yenileme faturası: içinde ödeme yoksa kalem tutarı da güncellenir
                if (!empty($a['faturalar']) && $r['fatura']) {
                    $k = InvoiceItem::with('invoice.transactions')->find($r['fatura']['kalem']);
                    if ($k && $k->invoice?->status === 'pending' && $k->invoice->transactions->isEmpty()
                        && abs((float) $k->price - $r['eski']) < 0.005) {
                        $k->update(['price' => $r['yeni']]);
                        $kayit['faturalar'][] = ['id' => $k->id, 'fatura' => $k->invoice_id, 'eski' => $r['eski'], 'yeni' => $r['yeni']];
                    }
                }
            }
            foreach ($h['fiyatlar'] as $r) {
                Price::whereKey($r['id'])->update(['price' => $r['yeni']]);
                $kayit['fiyatlar'][] = ['id' => $r['id'], 'eski' => $r['eski'], 'yeni' => $r['yeni']];
            }
        });

        // TL fiyatları değiştiyse ve döviz otomatikse USD/EUR fiyatları yeniden üretilir
        if ($kayit['fiyatlar'] && Kur::durum()['aktif']) {
            try {
                Kur::guncelle(false);
            } catch (\Throwable $e) {
                report($e);
            }
        }

        if ($kayit['hizmetler'] || $kayit['fiyatlar']) {
            Storage::disk('local')->put(self::KLASOR . '/' . now()->format('Ymd-His') . '-' . substr(md5(uniqid()), 0, 6) . '.json',
                json_encode($kayit, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT));
        }

        return $kayit;
    }

    /** Son işlemler (en yenisi başta). */
    public static function gecmis(int $adet = 10): array
    {
        $disk = Storage::disk('local');

        return collect($disk->files(self::KLASOR))->filter(fn ($f) => str_ends_with($f, '.json'))
            ->sortDesc()->take($adet)
            ->map(fn ($f) => ['dosya' => basename($f)] + (json_decode($disk->get($f), true) ?: []))
            ->values()->all();
    }

    /** Bir işlemi geri alır: o işlemden sonra elle değiştirilmemiş fiyatlar eski hâline döner. */
    public static function geriAl(string $dosya): array
    {
        abort_unless(preg_match('/^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}\.json$/', $dosya), 404);
        $yol = self::KLASOR . '/' . $dosya;
        $disk = Storage::disk('local');
        abort_unless($disk->exists($yol), 404);
        $k = json_decode($disk->get($yol), true);
        if (!empty($k['geri_alindi'])) {
            return ['hizmet' => 0, 'fiyat' => 0, 'fatura' => 0, 'atlanan' => 0];
        }
        $n = ['hizmet' => 0, 'fiyat' => 0, 'fatura' => 0, 'atlanan' => 0];

        DB::transaction(function () use ($k, &$n) {
            foreach ($k['hizmetler'] ?? [] as $r) {
                $s = Service::lockForUpdate()->find($r['id']);
                if ($s && abs((float) $s->price - $r['yeni']) < 0.005) {
                    $s->price = $r['eski'];
                    $s->save();
                    $n['hizmet']++;
                } else {
                    $n['atlanan']++;
                }
            }
            foreach ($k['faturalar'] ?? [] as $r) {
                $i = InvoiceItem::with('invoice.transactions')->find($r['id']);
                if ($i && $i->invoice?->status === 'pending' && $i->invoice->transactions->isEmpty() && abs((float) $i->price - $r['yeni']) < 0.005) {
                    $i->update(['price' => $r['eski']]);
                    $n['fatura']++;
                }
            }
            foreach ($k['fiyatlar'] ?? [] as $r) {
                $p = Price::find($r['id']);
                if ($p && abs((float) $p->price - $r['yeni']) < 0.005) {
                    $p->update(['price' => $r['eski']]);
                    $n['fiyat']++;
                } else {
                    $n['atlanan']++;
                }
            }
        });
        if ($n['fiyat'] && Kur::durum()['aktif']) {
            try {
                Kur::guncelle(false);
            } catch (\Throwable $e) {
                report($e);
            }
        }
        $k['geri_alindi'] = now()->format('Y-m-d H:i:s') . ' (' . (Auth::user()?->name ?? '-') . ')';
        $disk->put($yol, json_encode($k, JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT));

        return $n;
    }
}
