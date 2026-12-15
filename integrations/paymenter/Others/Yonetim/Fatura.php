<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Models\Invoice;
use Illuminate\Support\Facades\Storage;

/**
 * Fatura tasarımı: PDF ve müşteri panelindeki fatura aynı şablonla (yonetim::fatura-belge) çizilir.
 * Ayarlar Yönetim > Fatura tasarımı sayfasından düzenlenir, settings tablosunda "fatura_" önekiyle durur.
 */
class Fatura
{
    public const ALANLAR = [
        'fatura_renk' => '#1f2a5c',
        'fatura_vurgu' => '#f28b7d',
        'fatura_logo' => '',
        'fatura_marka' => '',
        'fatura_slogan' => '',
        'fatura_saglayan' => '',
        'fatura_odeme' => '',
        'fatura_proforma_baslik' => 'PROFORMA FATURA',
        'fatura_baslik' => 'FATURA',
        'fatura_proforma_not' => "Bu belge, sadece teklif amaçlı düzenlenmiş olup, resmi bir fatura yerine geçmez. Hizmet tamamlandıktan sonra resmi fatura düzenlenecektir.",
        'fatura_not' => '',
        'fatura_imza' => '',
        'fatura_imza_ad' => '',
        'fatura_damga' => '1',
    ];

    public static function ayarlar(): array
    {
        $out = [];
        foreach (self::ALANLAR as $k => $v) {
            $c = config('settings.' . $k);
            $out[$k] = ($c === null || $c === '') ? $v : $c;
        }
        if ($out['fatura_marka'] === '') {
            $out['fatura_marka'] = (string) config('settings.company_name', config('app.name'));
        }
        foreach (['fatura_renk', 'fatura_vurgu'] as $k) {
            if (!preg_match('/^#[0-9a-fA-F]{3,8}$/', (string) $out[$k])) {
                $out[$k] = self::ALANLAR[$k];
            }
        }

        return $out;
    }

    /** Yüklenen görseli (public disk) PDF ve sayfada çalışan data URI olarak verir. */
    public static function gorsel(?string $yol): ?string
    {
        if (!$yol) {
            return null;
        }
        $disk = Storage::disk('public');
        if (!$disk->exists($yol)) {
            return null;
        }
        $mime = $disk->mimeType($yol) ?: 'image/png';
        if (!str_starts_with($mime, 'image/') || $disk->size($yol) > 2 * 1024 * 1024) {
            return null;
        }

        return 'data:' . $mime . ';base64,' . base64_encode($disk->get($yol));
    }

    public static function logo(array $a): ?string
    {
        return self::gorsel($a['fatura_logo'] ?: null) ?? self::gorsel(config('settings.logo'));
    }

    /** Satırları ayırır; ilk satır kalın yazılır. */
    public static function satirlar(?string $metin): array
    {
        return array_values(array_filter(array_map('trim', preg_split('/\R/', (string) $metin)), fn ($s) => $s !== ''));
    }

    public static function proforma(Invoice $invoice): bool
    {
        return !$invoice->number && config('settings.invoice_proforma', false);
    }

    /** Tutar: "2.500,00 ₺" (para biriminin biçimine göre, sembolsüz yalın sayı da verilebilir) */
    public static function tutar(Invoice $invoice, float $deger): string
    {
        return (string) (new \App\Classes\Price(['price' => $deger, 'currency' => $invoice->currency]));
    }
}
