<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Livewire\Auth\Register;
use App\Livewire\Cart;
use App\Livewire\Products\Checkout;
use App\Models\Setting;
use App\Providers\SettingsProvider;
use Closure;
use Illuminate\Contracts\Http\Kernel;
use Illuminate\Http\Request;

/**
 * Demo modu (Yönetim > Yapılandırma > Demo modu): site yalnızca tanıtım içindir.
 *  - Yeni üyelik ve yeni sipariş sunucu tarafında kapanır (sayfa + Livewire çağrısı)
 *  - Vitrinde demo şeridi, "örnek" fiyat notu, GitHub / kurulum rehberi bağlantıları; site dizine eklenmez
 *  - Mevcut müşterilerin girişi, faturaları, yükseltmeleri, destek talepleri ve hizmetleri etkilenmez
 * Kayıtlı sayfa içerikleri değiştirilmez; demo kapatılınca site eski haline döner.
 */
class Demo
{
    public const GITHUB = 'https://github.com/mertkulatr/hostpanel';

    private static bool $kayitli = false;

    public static function kaydet(): void
    {
        self::$kayitli = true;
        app(Kernel::class)->pushMiddleware(self::class);
        \Livewire\on('call', function ($component, $method, $params, $context, $returnEarly) {
            $kapali = ($component instanceof Register && $method === 'submit')
                || ($component instanceof Cart && $method === 'checkout')
                || ($component instanceof Checkout && in_array($method, ['checkout', 'hpSepet', 'hpKupon'], true));
            if ($kapali && self::aktif()) {
                $component->notify('Bu site tanıtım demosudur; yeni üyelik ve sipariş kapalıdır.', 'error');
                $returnEarly();
            }
        });
    }

    public static function aktif(): bool
    {
        return self::$kayitli && (string) config('settings.demo_modu', '0') === '1';
    }

    public static function github(): string
    {
        return (string) (config('settings.demo_github') ?: self::GITHUB);
    }

    /** Kurulum rehberi adresi (boşsa düğme gösterilmez). */
    public static function rehber(): string
    {
        return (string) config('settings.demo_rehber', '');
    }

    public static function ayarla(bool $aktif, string $github, string $rehber): void
    {
        foreach (['demo_modu' => $aktif ? '1' : '0', 'demo_github' => trim($github), 'demo_rehber' => trim($rehber)] as $k => $v) {
            Setting::updateOrCreate(['key' => $k, 'settingable_type' => null, 'settingable_id' => null], ['value' => $v, 'type' => 'string']);
        }
        SettingsProvider::flushCache();
    }

    /** Üyelik, sepet ve sipariş sayfaları ana sayfaya yönlenir. */
    public function handle(Request $request, Closure $next)
    {
        if (self::aktif() && $request->is('register', 'cart', 'products/*/checkout')) {
            return redirect()->to(url('/'));
        }

        return $next($request);
    }

    /** Vitrin bloklarının demo görünümü: satış vaadi içeren bloklar gizlenir, metinler demo metniyle değişir. */
    public static function bloklar(array $bloklar): array
    {
        if (!self::aktif() || request()->routeIs('dashboard')) {
            return $bloklar;
        }
        $ana = request()->routeIs('home');
        $cikti = [];
        foreach ($bloklar as $b) {
            $tur = $b['type'] ?? '';
            $d = (array) ($b['data'] ?? []);
            if (in_array($tur, ['stats', 'faq', 'cta'], true)) {
                continue;
            }
            if ($tur === 'hero' && $ana) {
                $d = array_merge($d, [
                    'badge' => 'Tanıtım demosu',
                    'title' => 'Hostpanel ile kendi hosting sitenizi kurun',
                    'subtitle' => 'Bu site, ücretsiz ve açık kaynak Hostpanel yazılımının müşteri paneli tanıtımıdır. Burada satış yapılmaz, yeni üyelik alınmaz.',
                    'primary_text' => 'GitHub’da incele', 'primary_url' => self::github(),
                    'secondary_text' => self::rehber() !== '' ? 'Kurulum rehberi' : null, 'secondary_url' => self::rehber(),
                ]);
            } elseif ($tur === 'hero') {
                // kurulumla gelen, henüz doldurulmamış "Hakkımızda" metni
                if (str_contains((string) ($d['subtitle'] ?? ''), 'Site düzenleyici')) {
                    $d['subtitle'] = 'Hostpanel, ücretsiz ve açık kaynak bir hosting yönetim panelidir.';
                }
            } elseif ($tur === 'text' && str_contains((string) ($d['content'] ?? ''), 'iletişim bilgilerinizi burada anlatın')) {
                $d['content'] = '<p>Bu site, Hostpanel ve Paymenter eklentilerinin nasıl göründüğünü göstermek için hazırlanmış bir tanıtım demosudur. '
                    . 'Satış yapılmaz ve yeni üyelik alınmaz. Kaynak kodu: <a href="' . e(self::github()) . '" target="_blank" rel="noopener">GitHub</a>.</p>';
            } elseif ($tur === 'products') {
                $d['title'] = 'Örnek hosting paketleri';
                $d['subtitle'] = 'Paketler ve fiyatlar yalnızca örnektir, satın alınamaz.';
            } elseif ($tur === 'features') {
                $d['title'] = 'Yazılımın özellikleri';
                $d['subtitle'] = 'Hostpanel’i kendi sunucunuza kurduğunuzda kullanabilecekleriniz.';
                $d['items'] = array_values(array_filter((array) ($d['items'] ?? []),
                    fn ($i) => !str_contains((string) ($i['text'] ?? ''), 'destek talebi') && !str_contains((string) ($i['text'] ?? ''), 'NVMe')));
            }
            $cikti[] = ['type' => $tur, 'data' => $d];
        }

        return $cikti;
    }
}
