<?php

namespace Paymenter\Extensions\Servers\Hostpanel;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Server;
use App\Helpers\ExtensionHelper;
use App\Models\Product;
use App\Models\Service;
use App\Models\Setting;
use App\Rules\Domain;
use Exception;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Route;

/**
 * Hostpanel sunucu eklentisi (Paymenter 1.x).
 *
 * Hostpanel'in hizmet sağlama API'sini (/api/v1) kullanır:
 *  - Sipariş onaylanınca müşteri hesabı + web alanı (+ isteğe bağlı e-posta alan adı) açılır
 *  - Askıya alma / askıdan çıkarma, paket yükseltme/düşürme (veri korunur, kaynak kontrolüyle), hizmet bitince silme
 *  - Hesap türleri (Müşteri/Bayi × web/e-posta) yönetimden düzenlenir: Yapılandırma > Hesap türleri
 *  - Müşteri hizmet sayfasındaki "Hostpanel'e giriş" düğmesiyle şifresiz (tek kullanımlık SSO) girer
 *
 * Kurulum: bu klasörü Paymenter'da extensions/Servers/Hostpanel/ altına kopyala.
 * Hostpanel'de Müşteriler > API'den bir anahtar oluştur (IP kısıtına Paymenter sunucusunun IP'sini yaz).
 */
#[ExtensionMeta(
    name: 'Hostpanel',
    description: 'Hostpanel web ve e-posta barındırma hesaplarını otomatik açar, askıya alır, siler; tek tıkla panel girişi.',
    version: '1.0.0',
    author: 'Hostpanel',
    url: 'https://github.com/mertkulatr/hostpanel',
    icon: 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCA2NCA2NCI+PHJlY3Qgd2lkdGg9IjY0IiBoZWlnaHQ9IjY0IiByeD0iMTQiIGZpbGw9IiM0ZjQ2ZTUiLz48cGF0aCBkPSJNMjAgMTZ2MzJNNDQgMTZ2MzJNMjAgMzJoMjQiIHN0cm9rZT0iI2ZmZiIgc3Ryb2tlLXdpZHRoPSI3IiBzdHJva2UtbGluZWNhcD0icm91bmQiLz48L3N2Zz4=',
)]
class Hostpanel extends Server
{
    /** Hesap türleri (settings tablosunda JSON). Anahtarı değişmez; ürünler türü bu anahtarla seçer. */
    public const TURLER_ANAHTAR = 'hostpanel_hesap_turleri';

    public const VARSAYILAN_TURLER = [
        ['key' => 'customer', 'label' => 'Müşteri (web + e-posta)', 'role' => 'customer', 'services' => ['web', 'mail']],
        ['key' => 'customer_web', 'label' => 'Müşteri (yalnızca web)', 'role' => 'customer', 'services' => ['web']],
        ['key' => 'customer_mail', 'label' => 'Müşteri (yalnızca e-posta)', 'role' => 'customer', 'services' => ['mail']],
        ['key' => 'reseller', 'label' => 'Bayi (web + e-posta, kendi müşterilerini açar)', 'role' => 'reseller', 'services' => ['web', 'mail']],
        ['key' => 'reseller_web', 'label' => 'Bayi (yalnızca web)', 'role' => 'reseller', 'services' => ['web']],
        ['key' => 'reseller_mail', 'label' => 'Bayi (yalnızca e-posta)', 'role' => 'reseller', 'services' => ['mail']],
    ];

    /** @var array<int, array|null> istek boyunca hesap bilgisi önbelleği (hizmet id => API yanıtı) */
    private static array $hesapOnbellek = [];

    public static function turler(): array
    {
        $raw = Setting::whereNull('settingable_type')->where('key', self::TURLER_ANAHTAR)->value('value');
        $list = $raw ? json_decode((string) $raw, true) : null;

        return is_array($list) && $list ? array_values($list) : self::VARSAYILAN_TURLER;
    }

    public static function turleriKaydet(array $turler): void
    {
        Setting::updateOrCreate(
            ['key' => self::TURLER_ANAHTAR, 'settingable_type' => null, 'settingable_id' => null],
            ['value' => json_encode(array_values($turler), JSON_UNESCAPED_UNICODE), 'type' => 'string', 'encrypted' => false]
        );
    }

    /** Anahtara göre tür; bilinmeyen eski değerler (customer/reseller) web + e-posta sayılır. */
    public static function tur(?string $key): array
    {
        foreach (self::turler() as $t) {
            if (($t['key'] ?? null) === $key) {
                $t['services'] = array_values(array_intersect(['web', 'mail'], (array) ($t['services'] ?? []))) ?: ['web', 'mail'];

                return $t;
            }
        }

        return ['key' => $key ?: 'customer', 'label' => $key ?: 'customer', 'role' => $key === 'reseller' ? 'reseller' : 'customer',
            'services' => ['web', 'mail']];
    }
    private function request(string $method, string $path, array $data = [])
    {
        $host = rtrim((string) $this->config('host'), '/');
        $req = Http::withToken((string) $this->config('api_key'))
            ->acceptJson()
            ->timeout(180);
        $url = $host . '/api/v1' . $path;
        $response = match ($method) {
            'get' => $req->get($url, $data),
            'delete' => $req->delete($url . ($data ? '?' . http_build_query($data) : '')),
            default => $req->{$method}($url, $data ?: (object) []),
        };
        if (!$response->successful()) {
            $msg = $response->json('error') ?: ('HTTP ' . $response->status());
            throw new Exception('Hostpanel: ' . $msg);
        }

        return $response->json() ?? [];
    }

    public function getConfig($values = []): array
    {
        return [
            [
                'name' => 'host',
                'type' => 'text',
                'label' => 'Hostpanel adresi',
                'placeholder' => 'https://panel.ornek.com',
                'validation' => 'url:https,http',
                'required' => true,
            ],
            [
                'name' => 'api_key',
                'type' => 'text',
                'label' => 'API anahtarı',
                'placeholder' => 'hp_...',
                'description' => 'Hostpanel > Müşteriler > API ve tek tıkla giriş bölümünden oluşturulur.',
                'required' => true,
                'encrypted' => true,
            ],
        ];
    }

    public function testConfig(): bool|string
    {
        try {
            $r = $this->request('get', '/ping');

            return isset($r['account']) ? true : 'Beklenmeyen yanıt';
        } catch (Exception $e) {
            return $e->getMessage();
        }
    }

    public function getProductConfig($values = []): array
    {
        return [
            [
                'name' => 'role',
                'type' => 'select',
                'label' => 'Hesap türü',
                'options' => array_map(fn ($t) => ['value' => $t['key'], 'label' => $t['label']], self::turler()),
                'description' => 'Hesabın Müşteri mi Bayi mi olacağını ve web, e-posta ya da ikisini birden kapsayıp kapsamayacağını belirler. Yeni türleri Yapılandırma > Hesap türleri sayfasından ekleyebilirsiniz.',
                'default' => 'customer',
                'required' => true,
            ],
            [
                'name' => 'disk_mb',
                'type' => 'number',
                'label' => 'Web disk alanı (MB)',
                'description' => 'Siteler, veritabanları ve yedekler için.',
                'default' => 5120,
                'required' => true,
                'validation' => 'integer|min:100',
            ],
            [
                'name' => 'max_sites',
                'type' => 'number',
                'label' => 'Site hakkı',
                'default' => 1,
                'required' => true,
                'validation' => 'integer|min:1',
            ],
            [
                'name' => 'max_mailboxes',
                'type' => 'number',
                'label' => 'Posta kutusu hakkı',
                'default' => 10,
                'required' => true,
                'validation' => 'integer|min:0',
            ],
            [
                'name' => 'mail',
                'type' => 'checkbox',
                'label' => 'E-posta alan adını da aç',
                'description' => 'Siparişteki alan adı için e-posta da açılır. Yalnızca web türlerinde yok sayılır, yalnızca e-posta türlerinde her zaman açılır.',
                'default' => true,
            ],
            [
                'name' => 'mail_disk_mb',
                'type' => 'number',
                'label' => 'E-posta disk alanı (MB)',
                'description' => 'Web alanından ayrı hesaplanır. 0 = web ile ortak disk (yalnızca e-posta türünde web disk alanının tamamı e-postaya verilir).',
                'default' => 1024,
                'required' => false,
                'validation' => 'nullable|integer|min:0',
            ],
            [
                'name' => 'php',
                'type' => 'select',
                'label' => 'PHP sürümü',
                'options' => [
                    ['value' => '8.3', 'label' => 'PHP 8.3'],
                    ['value' => '8.2', 'label' => 'PHP 8.2'],
                    ['value' => '8.1', 'label' => 'PHP 8.1'],
                    ['value' => '8.4', 'label' => 'PHP 8.4'],
                ],
                'default' => '8.3',
                'required' => true,
            ],
        ];
    }

    public function getCheckoutConfig()
    {
        return [
            [
                'name' => 'domain',
                'type' => 'text',
                'label' => 'Alan adı',
                'required' => true,
                'validation' => [new Domain, 'required'],
                'placeholder' => 'ornek.com',
            ],
        ];
    }

    /** Ayar: önce siparişteki seçenek (config option), yoksa ürün ayarı. */
    private static function opt(string $key, $settings, $properties, $default = null)
    {
        $v = $properties[$key] ?? $settings[$key] ?? null;

        return ($v === null || $v === '') ? $default : $v;
    }

    private static function package($settings, $properties): array
    {
        $sv = self::tur(self::opt('role', $settings, $properties, 'customer'))['services'];
        $mail = in_array('mail', $sv, true) && (!in_array('web', $sv, true) || (bool) self::opt('mail', $settings, $properties, false));

        return [
            'disk_mb' => (int) self::opt('disk_mb', $settings, $properties, 0),
            'max_sites' => (int) self::opt('max_sites', $settings, $properties, 1),
            'max_mailboxes' => (int) self::opt('max_mailboxes', $settings, $properties, 10),
            // eski ürünlerdeki mail_quota_mb de ayrı e-posta alanı sayılır; yalnızca e-posta türünde web diski e-postaya gider
            'mail_mb' => $mail && in_array('web', $sv, true)
                ? (int) self::opt('mail_disk_mb', $settings, $properties, self::opt('mail_quota_mb', $settings, $properties, 0))
                : 0,
            'services' => $sv,
        ];
    }

    /** Alan adından okunur, benzersiz bir kullanıcı adı: selinkula.com.tr + hizmet 12 -> selinkula12 */
    private function username(Service $service, string $domain): string
    {
        $base = strtolower(preg_replace('/[^a-z0-9]/i', '', explode('.', $domain)[0] ?? ''));
        if ($base === '' || !ctype_alpha($base[0])) {
            $base = 'hp' . $base;
        }

        return substr($base, 0, 24) . $service->id;
    }

    private function user($properties): string
    {
        if (empty($properties['hostpanel_username'])) {
            throw new Exception('Hizmet henüz Hostpanel\'de oluşturulmadı');
        }

        return $properties['hostpanel_username'];
    }

    public function createServer(Service $service, $settings, $properties)
    {
        if (!empty($properties['hostpanel_username'])) {
            return true; // zaten açılmış (yeniden deneme)
        }
        $domain = strtolower(trim((string) ($properties['domain'] ?? '')));
        $username = $this->username($service, $domain ?: 'hp');
        $u = $service->user;
        $pkg = self::package($settings, $properties);
        $body = array_merge($pkg, [
            'username' => $username,
            'email' => $u->email,
            'name' => trim(($u->first_name ?? '') . ' ' . ($u->last_name ?? '')),
            'role' => self::tur(self::opt('role', $settings, $properties, 'customer'))['role'],
            'php' => (string) self::opt('php', $settings, $properties, '8.3'),
            'note' => 'Paymenter hizmet #' . $service->id,
        ]);
        if ($domain !== '') {
            $body['domain'] = $domain;
            $sv = $pkg['services'];
            $body['mail'] = in_array('mail', $sv, true) && (!in_array('web', $sv, true) || (bool) self::opt('mail', $settings, $properties, false));
        }
        $r = $this->request('post', '/accounts', $body);

        $service->properties()->updateOrCreate(
            ['key' => 'hostpanel_username'],
            ['name' => 'Hostpanel kullanıcı adı', 'value' => $r['account']['username'] ?? $username]
        );
        if ($domain !== '') {
            $service->properties()->updateOrCreate(
                ['key' => 'domain'],
                ['name' => 'Alan adı', 'value' => $domain]
            );
        }

        return true;
    }

    public function suspendServer(Service $service, $settings, $properties)
    {
        $this->request('post', '/accounts/' . rawurlencode($this->user($properties)) . '/suspend',
            ['reason' => 'Paymenter hizmet #' . $service->id]);

        return true;
    }

    public function unsuspendServer(Service $service, $settings, $properties)
    {
        $this->request('post', '/accounts/' . rawurlencode($this->user($properties)) . '/unsuspend');

        return true;
    }

    public function terminateServer(Service $service, $settings, $properties)
    {
        try {
            $this->request('delete', '/accounts/' . rawurlencode($this->user($properties)));
        } catch (Exception $e) {
            // hesap zaten yoksa hizmeti yine de kapat
            if (!str_contains($e->getMessage(), 'bulunamadı')) {
                throw $e;
            }
        }
        $service->properties()->where('key', 'hostpanel_username')->delete();

        return true;
    }

    public function upgradeServer(Service $service, $settings, $properties)
    {
        $this->request('patch', '/accounts/' . rawurlencode($this->user($properties)),
            self::package($settings, $properties));

        return true;
    }

    /** Hostpanel'deki hesabın paketi ve gerçek kullanımı (GET /accounts/{kullanıcı}). */
    public function hesap(Service $service, $settings, $properties): array
    {
        return $this->request('get', '/accounts/' . rawurlencode($this->user($properties)))['account'] ?? [];
    }

    /** Hesap bilgisini istek boyunca bir kez çeker; alınamazsa null. */
    public static function hesapBilgisi(Service $service): ?array
    {
        if (!array_key_exists($service->id, self::$hesapOnbellek)) {
            try {
                $r = ExtensionHelper::callService($service, 'hesap');
                self::$hesapOnbellek[$service->id] = is_array($r) && $r ? $r : null;
            } catch (\Throwable $e) {
                report($e);
                self::$hesapOnbellek[$service->id] = null;
            }
        }

        return self::$hesapOnbellek[$service->id];
    }

    public static function boyut(float $mb): string
    {
        return $mb >= 1024
            ? rtrim(rtrim(number_format($mb / 1024, 1, ',', '.'), '0'), ',') . ' GB'
            : number_format(max(0, round($mb)), 0, ',', '.') . ' MB';
    }

    /**
     * Hizmet, hedef pakete veri kaybı olmadan geçebilir mi? Hostpanel'deki gerçek kullanım hedef paketin
     * sınırlarıyla karşılaştırılır. ['uygun' => bool, 'sorunlar' => [...], 'kullanim' => [...]|null, 'paket' => [...]]
     */
    public static function paketKontrol(Service $service, Product $hedef): array
    {
        $out = ['uygun' => true, 'sorunlar' => [], 'kullanim' => null, 'paket' => null, 'yon' => null];
        $server = $hedef->server;
        if (!$server || $server->extension !== 'Hostpanel') {
            return $out;
        }
        if ($service->product?->server_id !== $hedef->server_id) {
            $out['sorunlar'][] = 'Bu paket farklı bir sunucuda; geçiş için destek talebi açın.';
            $out['uygun'] = false;

            return $out;
        }
        $props = ExtensionHelper::getServiceProperties($service);
        $ayar = ExtensionHelper::settingsToArray($hedef->settings);
        $p = self::package($ayar, $props);
        $tur = self::tur(self::opt('role', $ayar, $props, 'customer'));
        $out['paket'] = $p + ['tur' => $tur['label']];
        if (empty($props['hostpanel_username'])) {
            return $out; // henüz açılmamış hizmet: kontrol edilecek veri yok
        }
        $h = self::hesapBilgisi($service);
        if (!$h) {
            $out['sorunlar'][] = 'Kaynak kullanımınız şu an okunamadı. Birkaç dakika sonra tekrar deneyin.';
            $out['uygun'] = false;

            return $out;
        }
        $res = (array) ($h['resources'] ?? []);
        $siteler = array_values(array_filter($res, fn ($r) => ($r['type'] ?? '') === 'site'));
        $postalar = array_values(array_filter($res, fn ($r) => ($r['type'] ?? '') !== 'site'));
        $mb = fn ($b) => (float) $b / 1048576;
        $web = $mb(array_sum(array_map(fn ($r) => $r['used_bytes'] ?? 0, $siteler)));
        $posta = $mb(array_sum(array_map(fn ($r) => $r['used_bytes'] ?? 0, $postalar)));
        $kutu = (int) array_sum(array_map(fn ($r) => $r['mailboxes_used'] ?? 0, $postalar));
        $out['kullanim'] = ['web_mb' => $web, 'posta_mb' => $posta, 'toplam_mb' => $mb($h['used_bytes'] ?? 0),
            'site' => count($siteler), 'kutu' => $kutu, 'role' => $h['role'] ?? 'customer', 'services' => (array) ($h['services'] ?? ['mail', 'web'])];
        $sorun = function (string $m) use (&$out) {
            $out['sorunlar'][] = $m;
            $out['uygun'] = false;
        };

        if (($h['role'] ?? 'customer') !== $tur['role']) {
            $sorun('Bu paket farklı bir hesap türünde (' . ($tur['role'] === 'reseller' ? 'Bayi' : 'Müşteri')
                . '). Müşteri ile Bayi arasındaki geçiş otomatik yapılamaz; destek talebi açın.');
        }
        if (!in_array('web', $p['services'], true) && $siteler) {
            $sorun('Hesabınızda ' . count($siteler) . ' web sitesi var (' . implode(', ', array_column($siteler, 'domain'))
                . '). Seçtiğiniz paket yalnızca e-posta içeriyor; geçmek için önce sitelerinizi kaldırmanız gerekir.');
        }
        if (!in_array('mail', $p['services'], true) && $postalar) {
            $sorun('Hesabınızda e-posta alan adı var (' . implode(', ', array_column($postalar, 'domain'))
                . '). Seçtiğiniz paket yalnızca web içeriyor; geçmek için önce e-posta hesaplarınızı kaldırmanız gerekir.');
        }
        $disk = (int) $p['disk_mb'];
        if ($p['mail_mb'] > 0) {
            if ($disk > 0 && $web > $disk) {
                $sorun('Web diskinde ' . self::boyut($web) . ' kullanıyorsunuz, bu paket ' . self::boyut($disk) . ' veriyor. '
                    . 'Bu pakete geçmek için web alanınızda en az ' . self::boyut($web - $disk) . ' yer açmalısınız (dosyalar, veritabanları, eski yedekler).');
            }
            if ($posta > $p['mail_mb']) {
                $sorun('E-posta alanında ' . self::boyut($posta) . ' kullanıyorsunuz, bu paket ' . self::boyut($p['mail_mb']) . ' veriyor. '
                    . 'Bu pakete geçmek için e-postalarınızdan en az ' . self::boyut($posta - $p['mail_mb']) . ' silmelisiniz.');
            }
        } elseif ($disk > 0 && $web + $posta > $disk) {
            $sorun('Toplam ' . self::boyut($web + $posta) . ' disk kullanıyorsunuz (web ' . self::boyut($web) . ', e-posta ' . self::boyut($posta) . '), '
                . 'bu paket ' . self::boyut($disk) . ' veriyor. Bu pakete geçmek için en az ' . self::boyut($web + $posta - $disk) . ' yer açmalısınız.');
        }
        if ($p['max_sites'] > 0 && count($siteler) > $p['max_sites']) {
            $sorun(count($siteler) . ' siteniz var, bu paket ' . $p['max_sites'] . ' site hakkı veriyor. '
                . 'Bu pakete geçmek için en az ' . (count($siteler) - $p['max_sites']) . ' siteyi kaldırmalısınız.');
        }
        if ($p['max_mailboxes'] > 0 && $kutu > $p['max_mailboxes']) {
            $sorun($kutu . ' posta kutunuz var, bu paket ' . $p['max_mailboxes'] . ' posta kutusu veriyor. '
                . 'Bu pakete geçmek için en az ' . ($kutu - $p['max_mailboxes']) . ' posta kutusunu silmelisiniz.');
        }
        $simdi = self::package(ExtensionHelper::settingsToArray($service->product->settings), $props);
        $top = fn ($x) => $x['disk_mb'] ? $x['disk_mb'] + $x['mail_mb'] : PHP_INT_MAX; // 0 = sınırsız
        $out['yon'] = $top($p) === $top($simdi) ? 'ayni' : ($top($p) < $top($simdi) ? 'dusur' : 'yukselt');

        return $out;
    }

    public function boot()
    {
        \Illuminate\Support\Facades\View::addNamespace('hostpanel', __DIR__ . '/resources/views');
        \Livewire\Livewire::component('hostpanel.paket-degistir', Livewire\PaketDegistir::class);
        // Yönetim > Hizmetler > Düzenle: başlıkta "Paketi değiştir" (yalnızca Hostpanel ürünlerinde)
        \Filament\Support\Facades\FilamentView::registerRenderHook(
            \Filament\View\PanelsRenderHook::PAGE_HEADER_ACTIONS_BEFORE,
            function () {
                // kayıt, o an çizilen sayfa bileşeninden alınır (Livewire güncellemelerinde rota parametresi yoktur)
                $c = \Livewire\Livewire::current();
                $id = $c instanceof \App\Admin\Resources\ServiceResource\Pages\EditService ? $c->getRecord()?->getKey() : request()->route('record');
                $s = $id ? Service::with('product.server')->find(is_object($id) ? $id->getKey() : $id) : null;
                if (!$s || $s->product?->server?->extension !== 'Hostpanel' || !Livewire\PaketDegistir::yetkili()) {
                    return '';
                }

                return \Livewire\Livewire::mount('hostpanel.paket-degistir', ['serviceId' => $s->id], 'hp-paket-' . $s->id);
            },
            scopes: \App\Admin\Resources\ServiceResource\Pages\EditService::class,
        );
        // Müşterinin paket değiştirme ekranı: hedef pakete sığmayan kullanımda ilerlemeyi durdur
        \Livewire\on('call', function ($component, $method, $params, $context, $returnEarly) {
            if (!$component instanceof \App\Livewire\Services\Upgrade || !in_array($method, ['nextStep', 'doUpgrade'], true)) {
                return;
            }
            $k = self::paketKontrol($component->service, $component->upgradeProduct);
            if (!$k['uygun']) {
                $component->notify(implode(' ', $k['sorunlar']), 'error');
                $returnEarly();
            }
        });

        Route::middleware(['web', 'auth'])->get('/hizmet/{service}/hostpanel', function (Service $service) {
            // yalnızca hizmetin sahibi, hizmet aktifken
            abort_unless($service->user_id === auth()->id() && $service->status === Service::STATUS_ACTIVE, 403);
            try {
                $url = ExtensionHelper::callService($service, 'getLoginUrl');
                if (!is_string($url) || $url === '') {
                    throw new Exception('Hostpanel giriş bağlantısı boş döndü');
                }

                return redirect()->away($url);
            } catch (\Throwable $e) {
                report($e);

                abort(502, 'Hostpanel bağlantısı şu an alınamadı, biraz sonra tekrar deneyin.');
            }
        })->name('hostpanel.sso');
    }

    public function getLoginUrl(Service $service, $settings, $properties): string
    {
        $r = $this->request('post', '/accounts/' . rawurlencode($this->user($properties)) . '/sso');
        if (empty($r['login_url'])) {
            throw new Exception('Hostpanel giriş bağlantısı alınamadı');
        }

        return $r['login_url'];
    }

    public function getActions(Service $service, $settings, $properties): array
    {
        if (empty($properties['hostpanel_username'])) {
            return [];
        }
        $out = [
            [
                // ayrı sekmede açılır; müşteri sayfası bu sekmede kalır
                'label' => 'Hostpanel\'e giriş',
                'type' => 'button',
                'url' => route('hostpanel.sso', $service),
                'target' => '_blank',
            ],
            ['type' => 'text', 'label' => 'Kullanıcı adı', 'text' => $properties['hostpanel_username']],
        ];
        if (!empty($properties['domain'])) {
            $out[] = ['type' => 'text', 'label' => 'Alan adı', 'text' => $properties['domain']];
        }

        return $out;
    }
}
