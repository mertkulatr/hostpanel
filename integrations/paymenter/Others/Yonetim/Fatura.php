<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Classes\Settings;
use App\Models\CustomProperty;
use App\Models\Invoice;
use App\Models\Property;
use App\Models\User;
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
        'fatura_not' => 'Bu belge bilgilendirme amaçlıdır; 213 sayılı Vergi Usul Kanunu uyarınca düzenlenen fatura (e-Fatura / e-Arşiv Fatura) yerine geçmez.',
        'fatura_imza' => '',
        'fatura_imza_ad' => '',
        'fatura_damga' => '1',
    ];

    /** Müşteri bilgisi alanları: vergi dairesi / vergi no yoksa eklenir (isteğe bağlı, faturada görünür). */
    public const VERGI_ALANLARI = [
        'tax_office' => 'Vergi dairesi',
        'tax_number' => 'Vergi no / TC kimlik no',
    ];

    public static function kaydet(): void
    {
        // Müşteri adresini, vergi bilgisini ya da adını değiştirince ödenmemiş faturalarındaki "Fatura sahibi" de güncellenir.
        // (Paymenter faturayı keserken müşteri bilgisinin kopyasını alır; ödenmiş faturalar o anki bilgiyle kalır.)
        $yenile = function ($p) {
            if ($p->model_type === User::class && $p->model_id) {
                self::bekleyenleriYenile((int) $p->model_id);
            }
        };
        Property::saved($yenile);
        Property::deleted($yenile);
        User::updated(function (User $u) {
            if ($u->wasChanged(['first_name', 'last_name'])) {
                self::bekleyenleriYenile($u->id);
            }
        });
    }

    /** Faturada görünen müşteri alanları (anahtar => değer), güncel hâliyle. */
    public static function musteriAlanlari(?User $u): array
    {
        if (!$u) {
            return [];
        }

        return $u->properties()->with('parent_property')
            ->whereHas('parent_property', fn ($q) => $q->where('show_on_invoice', true))
            ->pluck('value', 'key')->toArray();
    }

    /** Müşterinin ödenmemiş faturalarının kopyasını (ad, adres, vergi) güncel bilgiyle yeniler. */
    public static function bekleyenleriYenile(int $userId): int
    {
        if (!config('settings.invoice_snapshot', true)) {
            return 0;
        }
        $u = User::find($userId);
        if (!$u) {
            return 0;
        }
        $n = 0;
        $alan = self::musteriAlanlari($u);
        $vergi = Settings::tax($u);
        foreach (Invoice::with('snapshot')->where('user_id', $userId)->where('status', 'pending')->get() as $inv) {
            if (!$inv->snapshot) {
                continue;
            }
            $inv->snapshot->update([
                'name' => $u->name,
                'properties' => $alan,
                'tax_name' => $vergi?->name,
                'tax_rate' => $vergi?->rate,
                'tax_country' => $vergi?->country,
            ]);
            $n++;
        }

        return $n;
    }

    /** "Fatura sahibi" satırları: ödenmemiş faturada müşterinin güncel bilgisi, diğerlerinde fatura anındaki kopya. */
    public static function alici(Invoice $invoice): array
    {
        $guncel = $invoice->status === 'pending';
        $ad = $guncel ? ($invoice->user?->name ?? $invoice->user_name) : $invoice->user_name;
        $p = array_filter(array_map(fn ($v) => trim((string) $v), $guncel ? self::musteriAlanlari($invoice->user) : (array) $invoice->user_properties), fn ($v) => $v !== '');
        if ($guncel && $invoice->user && !isset($p['address2'])) {
            $ek = trim((string) $invoice->user->properties()->where('key', 'address2')->value('value'));
            if ($ek !== '') {
                $p['address2'] = $ek;
            }
        }
        $etiket = CustomProperty::where('model', User::class)->pluck('name', 'key')->all();

        $satir = [$ad];
        if (!empty($p['company_name'])) {
            $satir[] = $p['company_name'];
        }
        $adres = trim(($p['address'] ?? '') . ' ' . ($p['address2'] ?? ''));
        if ($adres !== '') {
            $satir[] = $adres;
        }
        $yer = implode(', ', array_filter([$p['city'] ?? '', $p['state'] ?? '', $p['zip'] ?? '']));
        if ($yer !== '') {
            $satir[] = $yer;
        }
        if (!empty($p['country'])) {
            $satir[] = self::ulke($p['country']);
        }
        if (!empty($p['tax_office'])) {
            $satir[] = 'Vergi Dairesi: ' . $p['tax_office'];
        }
        if (!empty($p['tax_number'])) {
            $satir[] = (strlen(preg_replace('/\D/', '', $p['tax_number'])) === 11 ? 'TC Kimlik No: ' : 'Vergi No: ') . $p['tax_number'];
        }
        $bilinen = ['company_name', 'address', 'address2', 'city', 'state', 'zip', 'country', 'tax_office', 'tax_number'];
        foreach ($p as $k => $v) {
            if (!in_array($k, $bilinen, true)) {
                $satir[] = ($etiket[$k] ?? $k) . ': ' . $v;
            }
        }
        if ($invoice->user?->email) {
            $satir[] = $invoice->user->email;
        }

        return $satir;
    }

    public static function ulke(string $v): string
    {
        if (preg_match('/^[A-Z]{2}$/', $v) && class_exists(\Symfony\Component\Intl\Countries::class)) {
            try {
                return \Symfony\Component\Intl\Countries::getName($v, 'tr');
            } catch (\Throwable) {
            }
        }

        return $v;
    }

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
