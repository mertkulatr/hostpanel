<?php

namespace Paymenter\Extensions\Others\Yasal;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Extension;
use App\Helpers\ExtensionHelper;
use App\Livewire\Cart;
use App\Models\Order;
use App\Models\Setting;
use App\Providers\SettingsProvider;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\Event;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\View;
use Illuminate\Support\HtmlString;
use Livewire\Livewire;
use Paymenter\Extensions\Others\Yasal\Livewire\Goster;
use Paymenter\Extensions\Others\Yasal\Livewire\Liste;
use Paymenter\Extensions\Others\Yasal\Models\Metin;
use Paymenter\Extensions\Others\Yasal\Models\Onay;
use Throwable;

/**
 * Yasal metinler: hizmet sözleşmesi, kullanım politikası, KVKK metinleri ve çerez politikası.
 *  - /yasal ve /yasal/{slug} sayfaları, alt bilgide bağlantılar
 *  - Sepette "siparişte onay" işaretli metinler okunup kabul edilmeden sipariş tamamlanamaz
 *  - Her onay; kullanıcı, sipariş, metin sürümü, IP ve tarayıcı bilgisiyle kaydedilir
 *  - Yönetim > Yasal metinler: metinleri ve metinlerde kullanılan firma bilgilerini düzenleme, onay kayıtları
 */
#[ExtensionMeta(
    name: 'Yasal metinler',
    description: 'Hizmet sözleşmesi, KVKK metinleri ve siparişte sözleşme onayı.',
    version: '1.0.0',
    author: 'Hostpanel',
)]
class Yasal extends Extension
{
    /** Firma bilgisi alanları: ayar anahtarı (yasal_ öneki ile saklanır) => [etiket, yardım]. */
    public const FIRMA = [
        'firma_unvan' => ['Firma unvanı', 'Ticaret sicilindeki tam unvan (ör. Örnek Bilişim Ltd. Şti.) veya şahıs şirketinde ad soyad'],
        'adres' => ['Adres', 'Tebligat adresi'],
        'vergi_dairesi' => ['Vergi dairesi', null],
        'vergi_no' => ['Vergi / T.C. kimlik no', null],
        'mersis_no' => ['MERSİS no', 'Yoksa boş bırakın'],
        'telefon' => ['Telefon', null],
        'eposta' => ['Genel e-posta', null],
        'kvkk_eposta' => ['KVKK başvuru e-postası', 'Kişisel veri başvurularının gönderileceği adres'],
        'abuse_eposta' => ['Kötüye kullanım (abuse) e-postası', 'SPAM, phishing vb. bildirimlerin gönderileceği adres'],
        'kep' => ['KEP adresi', 'Yoksa boş bırakın'],
        'mahkeme' => ['Yetkili mahkeme', 'Tacir müşterilerle uyuşmazlıkta (ör. İstanbul Anadolu)'],
    ];

    /** Sepette onaylandı mı: Order oluşturulurken onay kayıtları yazılır. */
    public static bool $sepetOnayi = false;

    public function getConfig($values = [])
    {
        return [[
            'name' => 'Notice',
            'type' => 'placeholder',
            'label' => new HtmlString('Metinleri ve firma bilgilerini <strong>Yasal metinler</strong> menüsünden düzenleyin. Herkese açık sayfa: <a class="text-primary-600" href="' . url('/yasal') . '">' . url('/yasal') . '</a>'),
        ]];
    }

    public function installed()
    {
        ExtensionHelper::runMigrations('extensions/Others/Yasal/database/migrations');
    }

    public function enabled($extension = null)
    {
        $this->installed();
    }

    public function uninstalled()
    {
        ExtensionHelper::rollbackMigrations('extensions/Others/Yasal/database/migrations');
    }

    public function boot()
    {
        View::addNamespace('yasal', __DIR__ . '/resources/views');
        Livewire::component('yasal.liste', Liste::class);
        Livewire::component('yasal.goster', Goster::class);
        Route::middleware('web')->group(function () {
            Route::get('/yasal', Liste::class)->name('yasal.index');
            Route::get('/yasal/{slug}', Goster::class)->where('slug', '[a-z0-9-]+')->name('yasal.goster');
        });

        Event::listen('permissions', fn () => [
            'admin.yasal.view' => 'Yasal metinleri görüntüle',
            'admin.yasal.update' => 'Yasal metinleri düzenle',
        ]);

        // Sepet: onaylanması gereken metin varsa "tos" işaretlenmeden sipariş tamamlanmaz
        \Livewire\on('call', function ($component, $method, $params, $context, $returnEarly) {
            if (!$component instanceof Cart || $method !== 'checkout') {
                return;
            }
            self::$sepetOnayi = false;
            if (Metin::siparisMetinleri()->isEmpty()) {
                return;
            }
            if (!$component->tos) {
                $component->dispatch('yasal-onay-ac');
                $component->notify('Siparişi tamamlamak için sözleşmeleri okuyup onaylamalısınız.', 'error');
                $returnEarly();

                return;
            }
            self::$sepetOnayi = true;
        });

        // Siparişin oluştuğu anda (sepet işlemiyle aynı veritabanı işlemi içinde) onaylar kaydedilir
        Order::created(function (Order $order) {
            if (!self::$sepetOnayi || !Auth::check()) {
                return;
            }
            self::onaylariKaydet((int) $order->user_id, (int) $order->id);
        });
    }

    public static function onaylariKaydet(int $userId, ?int $orderId): void
    {
        $now = now();
        // 'onay': kabul edilen sözleşme, 'bilgi': siparişte gösterilen bilgilendirme (kabul sayılmaz, gösterildiğinin kaydıdır)
        foreach (Metin::siparisMetinleri()->concat(Metin::bilgiMetinleri()) as $m) {
            Onay::create([
                'tur' => $m->siparis_onay ? 'onay' : 'bilgi',
                'user_id' => $userId,
                'order_id' => $orderId,
                'metin_id' => $m->id,
                'slug' => $m->slug,
                'baslik' => $m->baslik,
                'surum' => $m->surum,
                'ozet_hash' => hash('sha256', $m->html()),
                'ip' => request()->ip(),
                'user_agent' => mb_substr((string) request()->userAgent(), 0, 500),
                'created_at' => $now,
            ]);
        }
    }

    public static function firma(string $alan): string
    {
        $v = trim((string) config('settings.yasal_' . $alan, ''));
        if ($v !== '') {
            return $v;
        }

        // Tema ayarlarındaki iletişim bilgileri yedek olarak kullanılır
        return match ($alan) {
            'telefon' => (string) (theme('contact_phone') ?? ''),
            'eposta' => (string) (theme('contact_email') ?? ''),
            'kvkk_eposta', 'abuse_eposta' => self::firma('eposta'),
            'adres' => (string) (theme('contact_address') ?? ''),
            default => '',
        };
    }

    /** Eksik firma bilgileri (yönetim uyarısı için). */
    public static function eksikler(): array
    {
        return array_values(array_map(fn ($k) => self::FIRMA[$k][0],
            array_filter(array_keys(self::FIRMA), fn ($k) => !in_array($k, ['mersis_no', 'kep'], true) && self::firma($k) === '')));
    }

    public static function firmaKaydet(array $veri): void
    {
        foreach (array_keys(self::FIRMA) as $k) {
            Setting::updateOrCreate(['key' => 'yasal_' . $k, 'settingable_type' => null, 'settingable_id' => null],
                ['value' => trim((string) ($veri[$k] ?? '')), 'type' => 'string']);
        }
        SettingsProvider::flushCache();
    }

    /** Metindeki {degisken} yer tutucularını firma bilgileri ve sistem ayarlarıyla değiştirir. */
    public static function isle(string $html): string
    {
        $marka = (string) (config('settings.company_name') ?: config('app.name', 'Hostpanel'));
        $gun = fn (string $ayar, int $vars) => (int) config('settings.' . $ayar, $vars);
        $askiya = $gun('cronjob_order_suspend', 0);
        $sil = $gun('cronjob_order_terminate', 14);
        $d = [
            'marka' => $marka,
            'site' => preg_replace('#^https?://#', '', rtrim((string) config('app.url'), '/')),
            'fatura_gun' => (string) $gun('cronjob_invoice', 14),
            'askiya_alma' => $askiya > 0 ? "vade tarihinden {$askiya} gün sonra" : 'vade tarihinde',
            'silme' => "vade tarihinden {$sil} gün sonra",
        ];
        foreach (self::FIRMA as $k => [$etiket]) {
            $v = self::firma($k);
            $d[$k] = $v !== '' ? e($v) : ($k === 'kep' || $k === 'mersis_no' ? '—' : '<mark>[' . e($etiket) . ']</mark>');
        }
        $d['adres'] = nl2br($d['adres']);
        $d['marka'] = e($d['marka']);
        $d['site'] = e($d['site']);

        return preg_replace_callback('/\{([a-z_]+)\}/', fn ($m) => $d[$m[1]] ?? $m[0], $html);
    }

    /** Yönetimde gösterilen yer tutucu listesi. */
    public static function degiskenler(): array
    {
        $l = ['marka' => 'Firma adı (Ayarlar > Genel)', 'site' => 'Site adresi', 'fatura_gun' => 'Yenileme faturasının kaç gün önce kesildiği',
            'askiya_alma' => 'Ödenmeyen hizmetin askıya alınma zamanı (Ayarlar > Cron)', 'silme' => 'Ödenmeyen hizmetin silinme zamanı (Ayarlar > Cron)'];
        foreach (self::FIRMA as $k => [$etiket]) {
            $l[$k] = $etiket;
        }

        return $l;
    }

    public static function aktif(): bool
    {
        return once(function () {
            try {
                return \App\Models\Extension::where('extension', 'Yasal')->where('enabled', true)->exists();
            } catch (Throwable) {
                return false;
            }
        });
    }
}
