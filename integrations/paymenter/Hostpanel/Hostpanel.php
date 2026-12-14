<?php

namespace Paymenter\Extensions\Servers\Hostpanel;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Server;
use App\Helpers\ExtensionHelper;
use App\Models\Service;
use App\Rules\Domain;
use Exception;
use Illuminate\Support\Facades\Http;
use Illuminate\Support\Facades\Route;

/**
 * Hostpanel sunucu eklentisi (Paymenter 1.x).
 *
 * Hostpanel'in hizmet sağlama API'sini (/api/v1) kullanır:
 *  - Sipariş onaylanınca müşteri hesabı + web alanı (+ isteğe bağlı e-posta alan adı) açılır
 *  - Askıya alma / askıdan çıkarma, paket yükseltme, hizmet bitince silme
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
                'options' => [
                    ['value' => 'customer', 'label' => 'Müşteri (web + e-posta)'],
                    ['value' => 'reseller', 'label' => 'Bayi (kendi müşterilerini açar)'],
                ],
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
                'description' => 'Siparişteki alan adı için e-posta da açılır.',
                'default' => true,
            ],
            [
                'name' => 'mail_disk_mb',
                'type' => 'number',
                'label' => 'E-posta disk alanı (MB)',
                'description' => 'Web alanından ayrı hesaplanır. 0 = web ile ortak disk.',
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
    private function opt(string $key, $settings, $properties, $default = null)
    {
        $v = $properties[$key] ?? $settings[$key] ?? null;

        return ($v === null || $v === '') ? $default : $v;
    }

    private function package($settings, $properties): array
    {
        return [
            'disk_mb' => (int) $this->opt('disk_mb', $settings, $properties, 0),
            'max_sites' => (int) $this->opt('max_sites', $settings, $properties, 1),
            'max_mailboxes' => (int) $this->opt('max_mailboxes', $settings, $properties, 10),
            // eski ürünlerdeki mail_quota_mb de ayrı e-posta alanı sayılır
            'mail_mb' => (bool) $this->opt('mail', $settings, $properties, false)
                ? (int) $this->opt('mail_disk_mb', $settings, $properties, $this->opt('mail_quota_mb', $settings, $properties, 0))
                : 0,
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
        $body = array_merge($this->package($settings, $properties), [
            'username' => $username,
            'email' => $u->email,
            'name' => trim(($u->first_name ?? '') . ' ' . ($u->last_name ?? '')),
            'role' => $this->opt('role', $settings, $properties, 'customer'),
            'php' => (string) $this->opt('php', $settings, $properties, '8.3'),
            'note' => 'Paymenter hizmet #' . $service->id,
        ]);
        if ($domain !== '') {
            $body['domain'] = $domain;
            $body['mail'] = (bool) $this->opt('mail', $settings, $properties, false);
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
            $this->package($settings, $properties));

        return true;
    }

    public function boot()
    {
        Route::middleware(['web', 'auth'])->get('/hizmet/{service}/hostpanel', function (Service $service) {
            // yalnızca hizmetin sahibi, hizmet aktifken
            abort_unless($service->user_id === auth()->id() && $service->status === Service::STATUS_ACTIVE, 403);
            try {
                return redirect()->away(ExtensionHelper::callService($service, 'getLoginUrl', mayFail: true));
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
