<?php

namespace Paymenter\Extensions\Servers\Hostpanel;

use App\Attributes\ExtensionMeta;
use App\Classes\Extension\Server;
use App\Helpers\ExtensionHelper;
use App\Models\Product;
use App\Models\Server as Server_;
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
 *  - Birden fazla Hostpanel bağlıysa yeni hesaplar yükü en az olana açılır; her hizmet kendi sunucusunda kalır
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
    /**
     * Müşterinin paket düşürme talebi (hizmet özelliği, JSON). Düşürme hemen yapılmaz, iade/kredi verilmez:
     * yenileme faturası yeni paketin fiyatıyla düzenlenir, geçiş mevcut dönem bitince otomatik yapılır.
     */
    public const PLANLI = 'hostpanel_planli_paket';

    /** Paket değişikliği uygulanınca silinecek siteler (hizmet özelliği; JSON: product_id, siteler, zaman). */
    public const SILINECEK = 'hostpanel_silinecek_siteler';

    /**
     * Hizmetin açıldığı Hostpanel sunucusunun numarası (hizmet özelliği). Açılışta yazılır; sonraki bütün işlemler
     * (askı, paket, giriş, silme) bu sunucuya gider, ürünün bağlı olduğu sunucu sonradan değişse bile.
     */
    public const SUNUCU = 'hp_sunucu';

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

    /** Hizmetin hesabının bulunduğu sunucu: hizmete yazılmış olan, yoksa ürünün sunucusu. */
    public static function sunucuNo(Service $service): ?int
    {
        $v = $service->properties()->where('key', self::SUNUCU)->value('value');

        return $v ? (int) $v : ($service->product?->server_id ? (int) $service->product->server_id : null);
    }

    private static function sunucuYaz(Service $service, int $no): void
    {
        $service->properties()->updateOrCreate(['key' => self::SUNUCU], ['name' => 'Hostpanel sunucu no', 'value' => (string) $no]);
    }

    /** Sonraki istekler hizmetin kendi sunucusuna gider. */
    private function baglan(Service $service): void
    {
        $no = self::sunucuNo($service);
        $sunucu = $no ? Server_::with('settings')->where('extension', 'Hostpanel')->find($no) : null;
        if (!$sunucu) {
            // başka sunucuya düşülmez: aynı kullanıcı adı orada başka birinin hesabı olabilir
            throw new Exception("Hizmetin Hostpanel sunucusu (no: {$no}) Paymenter'da bulunamadı");
        }
        $this->config = ExtensionHelper::settingsToArray($sunucu->settings);
    }

    /** Hesabı açılmış ama sunucusu yazılmamış hizmetlere ürünün şimdiki sunucusunu yazar; kaç hizmet yazıldığını döndürür. */
    public static function hizmetleriSabitle(?int $urunId = null, ?int $sunucuId = null): int
    {
        $n = 0;
        Service::with('product')->when($urunId, fn ($q) => $q->where('product_id', $urunId))
            ->whereHas('properties', fn ($q) => $q->where('key', 'hostpanel_username'))
            ->whereDoesntHave('properties', fn ($q) => $q->where('key', self::SUNUCU))
            ->get()->each(function (Service $s) use (&$n, $sunucuId) {
                if ($no = $sunucuId ?: $s->product?->server_id) {
                    self::sunucuYaz($s, (int) $no);
                    $n++;
                }
            });

        return $n;
    }

    /**
     * Hostpanel sunucuları ve satılmış yükleri, en boştan doluya: [['sunucu', 'hizmet', 'mb', 'acik'], ...].
     * Yük = iptal edilmemiş hizmetlerin paket diski (web + e-posta); sınırsız paket 100 GB sayılır.
     */
    public static function dagilim(): array
    {
        $out = [];
        foreach (Server_::with('settings')->where('extension', 'Hostpanel')->orderBy('id')->get() as $x) {
            $kapali = ExtensionHelper::settingsToArray($x->settings)['yeni_kapali'] ?? null;
            $out[$x->id] = ['sunucu' => $x, 'hizmet' => 0, 'mb' => 0, 'acik' => $x->enabled && !filter_var($kapali, FILTER_VALIDATE_BOOLEAN)];
        }
        Service::with(['product.settings', 'properties', 'configs.configOption', 'configs.configValue'])
            ->where('status', '!=', Service::STATUS_CANCELLED)
            ->whereHas('properties', fn ($q) => $q->whereIn('key', ['hostpanel_username', self::SUNUCU]))
            ->chunkById(200, function ($hizmetler) use (&$out) {
                foreach ($hizmetler as $s) {
                    if (!$s->product) {
                        continue;
                    }
                    $props = ExtensionHelper::getServiceProperties($s);
                    $no = (int) ($props[self::SUNUCU] ?? $s->product->server_id);
                    if (isset($out[$no])) {
                        $p = self::package(ExtensionHelper::settingsToArray($s->product->settings), $props);
                        $out[$no]['hizmet']++;
                        $out[$no]['mb'] += $p['disk_mb'] ? $p['disk_mb'] + $p['mail_mb'] : 102400;
                    }
                }
            });
        uasort($out, fn ($a, $b) => [$a['mb'], $a['hizmet'], $a['sunucu']->id] <=> [$b['mb'], $b['hizmet'], $b['sunucu']->id]);

        return array_values($out);
    }

    /**
     * Yeni hesap için sunucu seçer ve hizmete yazar: yeni hesaba açık, yanıt veren ve diskinde yer olan sunucular
     * içinde yükü en az olan. Eski sürüm paneller boş diski bildirmez; onlarda disk denetlenmez.
     * Aynı anda açılan hizmetler aynı sunucuya yığılmasın diye seçim sırayla yapılır.
     */
    private function sunucuSec(Service $service, int $gerekMb = 0): void
    {
        \Illuminate\Support\Facades\Cache::lock('hostpanel-sunucu-secimi', 90)->block(60, function () use ($service, $gerekMb) {
            // yarım kalmış deneme: hesap orada açılmış olabilir, başka sunucuya geçilmez
            if ($service->properties()->where('key', self::SUNUCU)->exists()) {
                return;
            }
            $hatalar = [];
            foreach (self::dagilim() as $d) {
                if (!$d['acik']) {
                    continue;
                }
                $this->config = ExtensionHelper::settingsToArray($d['sunucu']->settings);
                try {
                    $disk = $this->request('get', '/ping', [], 10)['disk'] ?? null;
                    if ($disk && self::diskYetersiz($disk, $gerekMb)) {
                        throw new Exception('diskte yer yok (boş ' . self::boyut($disk['free_mb']) . ', gereken ' . self::boyut($gerekMb) . ' + %10 pay)');
                    }
                } catch (\Throwable $e) {
                    $hatalar[] = $d['sunucu']->name . ': ' . $e->getMessage();
                    report(new Exception('Hostpanel sunucusu dağıtımda atlandı: ' . end($hatalar)));

                    continue;
                }
                self::sunucuYaz($service, $d['sunucu']->id);

                return;
            }
            throw new Exception($hatalar ? 'Yeni hesap için uygun Hostpanel sunucusu yok (' . implode('; ', $hatalar) . ')'
                : 'Yeni hesaba açık Hostpanel sunucusu yok (Yapılandırma > Sunucular)');
        });
    }

    /** Paket açıldıktan sonra diskin en az %10'u boş kalmalı. */
    public static function diskYetersiz(array $disk, int $gerekMb): bool
    {
        return (int) ($disk['free_mb'] ?? 0) - $gerekMb < (int) ($disk['total_mb'] ?? 0) / 10;
    }

    /** Sunucunun boş/toplam diski (MB, bir dakika önbellekli); bildirmiyorsa ya da ulaşılamıyorsa null. */
    public static function diskBilgisi(Server_ $sunucu): ?array
    {
        return \Illuminate\Support\Facades\Cache::remember('hostpanel-disk-' . $sunucu->id, 60, function () use ($sunucu) {
            try {
                return ['disk' => self::panel($sunucu)->request('get', '/ping', [], 5)['disk'] ?? null];
            } catch (\Throwable $e) {
                return ['disk' => null];
            }
        })['disk'];
    }

    private static function panel(Server_ $sunucu): self
    {
        return new self(ExtensionHelper::settingsToArray($sunucu->settings));
    }

    // ---------------- sunucu taşıma ----------------

    /**
     * Hostpanel'den Hostpanel'e aktarımdan sonra: eski sunucudaki hizmetlerin yeni sunucudaki karşılıkları.
     * Bir hizmet ancak yeni sunucudaki hesap aynı müşterininse ve eski hesaptaki bütün alan adları oradaysa 'hazir' olur.
     * Eski sunucu kapalıysa yalnızca hizmetin kendi alan adı aranır.
     *
     * @return array<int, array{hizmet: Service, eski: string, yeni: ?string, durum: string, not: string}>
     */
    public static function tasimaOnizle(Server_ $eski, Server_ $yeni, ?int $hizmetId = null): array
    {
        if ($eski->id === $yeni->id) {
            throw new Exception('Eski ve yeni sunucu aynı olamaz');
        }
        $a = self::panel($eski);
        $b = self::panel($yeni);
        $hesaplar = $b->request('get', '/accounts', [], 30)['accounts'] ?? [];
        try {
            $a->request('get', '/ping', [], 10);
            $aAcik = true;
        } catch (\Throwable $e) {
            $aAcik = false;
        }
        $hizmetler = Service::with(['product', 'user', 'properties'])->where('status', '!=', Service::STATUS_CANCELLED)
            ->when($hizmetId, fn ($q) => $q->whereKey($hizmetId))
            ->whereHas('properties', fn ($q) => $q->where('key', 'hostpanel_username'))->orderBy('id')->get();
        // yeni sunucuda başka bir hizmete bağlı hesaplar ikinci kez bağlanmaz
        $dolu = Service::whereHas('properties', fn ($q) => $q->where('key', self::SUNUCU)->where('value', (string) $yeni->id))
            ->with('properties')->get()->mapWithKeys(fn ($s) => [(string) $s->properties->firstWhere('key', 'hostpanel_username')?->value => $s->id])->all();
        // site ve e-posta ayrı ayrı aranır: sitesi gelmiş, e-postası gelmemiş hesap hazır sayılmaz
        $adlar = fn (array $h) => array_map(fn ($x) => (($x['type'] ?? '') === 'site' ? 'site ' : 'e-posta ') . strtolower((string) $x['domain']), (array) ($h['resources'] ?? []));
        $out = [];
        foreach ($hizmetler as $s) {
            if (self::sunucuNo($s) !== (int) $eski->id) {
                continue;
            }
            $ad = (string) $s->properties->firstWhere('key', 'hostpanel_username')->value;
            $satir = ['hizmet' => $s, 'eski' => $ad, 'yeni' => null, 'durum' => 'yok', 'not' => 'Yeni sunucuda bu müşterinin hesabı yok. Önce aktarımı yapın.'];
            $kaynak = null;
            if ($aAcik) {
                try {
                    $kaynak = $a->request('get', '/accounts/' . rawurlencode($ad), [], 60)['account'] ?? null;
                } catch (\Throwable $e) {
                    if (!str_contains($e->getMessage(), 'bulunamadı')) {
                        $out[] = ['durum' => 'hata', 'not' => 'Eski sunucudaki hesap okunamadı: ' . $e->getMessage()] + $satir;

                        continue;
                    }
                }
            }
            $kendi = strtolower((string) $s->properties->firstWhere('key', 'domain')?->value);
            $gerek = $kaynak ? $adlar($kaynak) : array_filter([$kendi]); // eski hesap okunamıyorsa türü bilinmez, yalnızca alan adı
            $epostalar = array_filter(array_map('strtolower', [(string) ($kaynak['email'] ?? ''), (string) $s->user?->email]));
            // aktarımda ad çakışırsa hesap "ad-2" gibi açılır
            $desen = '/^' . preg_quote(substr($ad, 0, 28), '/') . '-\d{1,3}$/';
            foreach ($hesaplar as $h) {
                $u = (string) ($h['username'] ?? '');
                if ($u !== $ad && !preg_match($desen, $u)) {
                    continue;
                }
                try {
                    $hedef = $b->request('get', '/accounts/' . rawurlencode($u), [], 60)['account'] ?? [];
                } catch (\Throwable $e) {
                    $satir = ['durum' => 'hata', 'not' => 'Yeni sunucudaki hesap okunamadı: ' . $e->getMessage()] + $satir;

                    break;
                }
                $var = $kaynak ? $adlar($hedef) : array_map(fn ($x) => strtolower((string) $x['domain']), (array) ($hedef['resources'] ?? []));
                $ayniKisi = in_array(strtolower((string) ($hedef['email'] ?? '')), $epostalar, true);
                if (!$ayniKisi && !array_intersect($gerek, $var)) {
                    continue; // aynı adlı başka bir müşteri
                }
                $eksik = array_values(array_diff($gerek, $var));
                $altlar = array_map(fn ($m) => substr((string) $m, 0, 28), (array) ($kaynak['customers'] ?? []));
                $bAlt = array_map(fn ($m) => preg_replace('/-\d{1,3}$/', '', (string) $m), (array) ($hedef['customers'] ?? []));
                $eksikAlt = array_values(array_filter($altlar, fn ($m) => !in_array($m, (array) ($hedef['customers'] ?? []), true) && !in_array($m, $bAlt, true)));
                $satir['yeni'] = $u;
                [$satir['durum'], $satir['not']] = match (true) {
                    isset($dolu[$u]) => ['hata', 'Bu hesap yeni sunucuda başka bir hizmete bağlı (#' . $dolu[$u] . ').'],
                    (bool) $eksik => ['eksik', 'Yeni sunucuda henüz yok: ' . implode(', ', $eksik)],
                    (bool) $eksikAlt => ['eksik', 'Bayinin aktarılmamış müşterileri: ' . implode(', ', $eksikAlt)],
                    default => ['hazir', ($gerek ? implode(', ', $gerek) : 'Alan adı yok, müşteri e-postası eşleşti')
                        . ($kaynak ? '' : ' (eski sunucudaki hesap okunamadı: site ve e-postanın tam geldiğini kendiniz kontrol edin)')],
                };
                if ($satir['durum'] === 'hazir') {
                    break;
                }
            }
            $out[] = $satir;
        }

        return $out;
    }

    /**
     * Hizmeti yeni sunucudaki hesabına bağlar: giriş, askı, paket ve silme işlemleri artık oraya gider. Veri taşımaz, eski
     * hesabı silmez. Eski panel müşteriyi yeni adrese yönlendirir. Yapılamayan yan işlerin uyarılarını döndürür.
     */
    public static function tasi(Service $service, Server_ $eski, Server_ $yeni): array
    {
        $yeniAd = \Illuminate\Support\Facades\DB::transaction(function () use ($service, $eski, $yeni) {
            Service::whereKey($service->id)->lockForUpdate()->first();
            $satir = self::tasimaOnizle($eski, $yeni, $service->id)[0] ?? null;
            if (!$satir || $satir['durum'] !== 'hazir') {
                throw new Exception('Hizmet #' . $service->id . ': ' . ($satir['not'] ?? 'eski sunucuda değil'));
            }
            self::sunucuYaz($service, (int) $yeni->id);
            $service->properties()->where('key', 'hostpanel_username')->first()->update(['value' => $satir['yeni']]);

            return [$satir['eski'], $satir['yeni']];
        });
        unset(self::$hesapOnbellek[$service->id]);
        [$eskiAd, $yeniAd] = $yeniAd;
        $uyari = [];
        $dene = function (string $ne, callable $is) use (&$uyari, $service) {
            try {
                $is();
            } catch (\Throwable $e) {
                $uyari[] = "Hizmet #{$service->id}: {$ne} ({$e->getMessage()})";
            }
        };
        $kok = rtrim((string) self::panel($yeni)->config('host'), '/');
        // geri taşımada kalmış olabilecek işaret temizlenir; önce yeni sunucu, müşteri hiçbir an iki panelden de geri çevrilmesin
        $dene('yeni paneldeki eski "taşındı" işareti kaldırılamadı', function () use ($yeni, $yeniAd) {
            $h = self::panel($yeni)->request('get', '/accounts/' . rawurlencode($yeniAd), [], 60)['account'] ?? [];
            if (!empty($h['moved_to'])) {
                self::panel($yeni)->request('post', '/accounts/' . rawurlencode($yeniAd) . '/moved', ['url' => ''], 30);
            }
        });
        if ($service->status === Service::STATUS_SUSPENDED) {
            $dene('yeni panelde askıya alınamadı', fn () => self::panel($yeni)->request('post', '/accounts/' . rawurlencode($yeniAd) . '/suspend',
                ['reason' => 'Paymenter hizmet #' . $service->id]));
        }
        $dene('eski panel müşteriyi yönlendirmiyor; eski panel kapalı ya da eski sürüm olabilir', fn () => self::panel($eski)
            ->request('post', '/accounts/' . rawurlencode($eskiAd) . '/moved', ['url' => $kok], 30));

        return $uyari;
    }

    /** Eski sunucuyu yeni hesaba kapatır ve ürünlerini yeni sunucuya bağlar; taşınmamış hizmetler eski sunucuda kalır. */
    public static function sunucuyuBirak(Server_ $eski, Server_ $yeni): int
    {
        self::hizmetleriSabitle();
        $eski->settings()->updateOrCreate(['key' => 'yeni_kapali'], ['value' => '1', 'type' => 'string']);
        $n = 0;
        foreach (Product::where('server_id', $eski->id)->get() as $u) {
            $u->server_id = $yeni->id;
            $u->save();
            $n++;
        }

        return $n;
    }

    /** Ödenmiş/etkin olduğu halde Hostpanel hesabı açılamamış hizmetler. */
    public static function acilmamislar()
    {
        return Service::with(['product', 'user'])->where('status', Service::STATUS_ACTIVE)
            ->whereHas('product.server', fn ($q) => $q->where('extension', 'Hostpanel'))
            ->whereDoesntHave('properties', fn ($q) => $q->where('key', 'hostpanel_username'))->orderBy('id')->get();
    }

    private function request(string $method, string $path, array $data = [], int $timeout = 180)
    {
        $host = rtrim((string) $this->config('host'), '/');
        $req = Http::withToken((string) $this->config('api_key'))
            ->acceptJson()
            ->timeout($timeout);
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
            [
                // ters soru: kaydedilmemiş onay kutusu boş gelir, boş = dağıtıma açık olmalı
                'name' => 'yeni_kapali',
                'type' => 'checkbox',
                'label' => 'Bu sunucuda yeni hesap açma',
                'description' => 'Yeni siparişler, işaretlenmemiş Hostpanel sunucuları arasında yükü en az olana otomatik açılır. İşaretlenince yeni hesap açılmaz; mevcut hesaplar çalışmaya devam eder.',
                'required' => false,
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
        // seçilen hesap türüne göre kapsam dışı alanlar pasif olur (Hesap türü değişince form yenilenir)
        $sv = self::tur($values['role'] ?? 'customer')['services'];
        $web = in_array('web', $sv, true);
        $mail = in_array('mail', $sv, true);
        $kapali = fn (string $neden) => ['disabled' => true, 'required' => false, 'hint' => $neden];

        // pasif alan zorunlu ve doğrulamalı kalmaz (dizi birleştirmede soldaki 'required' korunduğu için burada düzeltilir)
        return array_map(fn ($a) => empty($a['disabled']) ? $a : array_merge($a, ['required' => false, 'validation' => 'nullable']), [
            [
                'name' => 'role',
                'type' => 'select',
                'label' => 'Hesap türü',
                'options' => array_map(fn ($t) => ['value' => $t['key'], 'label' => $t['label']], self::turler()),
                'description' => 'Hesabın Müşteri mi Bayi mi olacağını ve web, e-posta ya da ikisini birden kapsayıp kapsamayacağını belirler. Kapsam dışı alanlar pasif olur. Yeni türleri Yapılandırma > Hesap türleri sayfasından ekleyebilirsiniz.',
                'default' => 'customer',
                'required' => true,
                'live' => true,
            ],
            [
                'name' => 'disk_mb',
                'type' => 'number',
                'label' => 'Web disk alanı (MB)',
                'description' => 'Siteler, veritabanları ve yedekler için.',
                'default' => 5120,
                'required' => true,
                'validation' => 'nullable|integer|min:100',
            ] + ($web ? [] : $kapali('Bu türde web yok')),
            [
                'name' => 'max_sites',
                'type' => 'number',
                'label' => 'Site hakkı',
                'default' => 1,
                'required' => true,
                'validation' => 'nullable|integer|min:1',
            ] + ($web ? [] : $kapali('Bu türde web yok')),
            [
                'name' => 'max_dbs',
                'type' => 'number',
                'label' => 'MySQL veritabanı hakkı',
                'description' => 'Hesabın bütün sitelerinde açılabilecek toplam veritabanı. Boş ya da 0 = sınırsız. Ürün açıklamasında yazan sayıyla aynı olmalı.',
                'required' => false,
                'validation' => 'nullable|integer|min:0|max:1000',
            ] + ($web ? [] : $kapali('Bu türde web yok')),
            [
                'name' => 'max_ftp',
                'type' => 'number',
                'label' => 'FTP hesabı hakkı',
                'description' => 'Hesabın bütün sitelerinde açılabilecek toplam FTP hesabı. Boş ya da 0 = sınırsız.',
                'required' => false,
                'validation' => 'nullable|integer|min:0|max:1000',
            ] + ($web ? [] : $kapali('Bu türde web yok')),
            [
                'name' => 'max_mailboxes',
                'type' => 'number',
                'label' => 'Posta kutusu hakkı',
                'description' => 'En az 1. Hostpanel\'de 0 sınırsız anlamına geldiği için e-postasız paket için e-posta içermeyen bir hesap türü seçin.',
                'default' => 10,
                'required' => true,
                'validation' => 'nullable|integer|min:1',
            ] + ($mail ? [] : $kapali('Bu türde e-posta yok')),
            [
                'name' => 'mailbox_mb',
                'type' => 'number',
                'label' => 'Posta kutusu başına kota (MB)',
                'description' => 'Her posta kutusu en fazla bu kadar yer kullanabilir, aşılamaz. Doluysa e-posta alanı = bu kota × posta kutusu hakkı olarak hesaplanır (web varsa web disk alanına ek olarak) ve aşağıdaki "E-posta disk alanı" kullanılmaz. Boş = kutu başı sınır yok.',
                'required' => false,
                'validation' => 'nullable|integer|min:10',
            ] + ($mail ? [] : $kapali('Bu türde e-posta yok')),
            [
                'name' => 'mail',
                'type' => 'checkbox',
                'label' => 'E-posta alan adını da aç',
                'description' => 'Siparişteki alan adı için e-posta da açılır.',
                'default' => true,
            ] + ($mail && $web ? [] : $kapali($mail ? 'Yalnızca e-posta türünde her zaman açılır' : 'Bu türde e-posta yok')),
            [
                'name' => 'mail_disk_mb',
                'type' => 'number',
                'label' => 'E-posta disk alanı (MB)',
                'description' => ($web ? 'Web alanından ayrı hesaplanır. 0 = web ile ortak disk.' : 'Posta kutularının toplam alanı.')
                    . ' Posta kutusu başına kota girildiyse kullanılmaz.',
                'default' => 1024,
                'required' => false,
                'validation' => $web ? 'nullable|integer|min:0' : 'nullable|integer|min:100',
            ] + ($mail ? [] : $kapali('Bu türde e-posta yok')),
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
        ]);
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

    /** Sayısal ayar: siparişteki seçenek sayı değilse ("Paketle gelen" gibi) ürün ayarı kullanılır. */
    private static function num(string $key, $settings, $properties, int $default): int
    {
        foreach ([$properties[$key] ?? null, $settings[$key] ?? null] as $v) {
            if ($v !== null && $v !== '' && is_numeric($v)) {
                return (int) $v;
            }
        }

        return $default;
    }

    /** Müşterinin satın aldığı ek özellik (config option: ek_disk_mb, ek_dbs, ek_ftp, ek_mailboxes); paketin hakkının üzerine eklenir. */
    private static function ek(string $key, $properties): int
    {
        $v = $properties['ek_' . $key] ?? null;

        return is_numeric($v) ? max(0, (int) $v) : 0;
    }

    private static function package($settings, $properties): array
    {
        // 0 = sınırsız olan hakka ek yapılmaz (sınırsız kalır)
        $artir = fn (int $hak, string $key) => $hak > 0 ? $hak + self::ek($key, $properties) : 0;
        $sv = self::tur(self::opt('role', $settings, $properties, 'customer'))['services'];
        $web = in_array('web', $sv, true);
        $mail = in_array('mail', $sv, true) && (!$web || (bool) self::opt('mail', $settings, $properties, false));
        // eski ürünlerdeki mail_quota_mb de ayrı e-posta alanı sayılır
        $mailMb = self::num('mail_disk_mb', $settings, $properties, self::num('mail_quota_mb', $settings, $properties, 0));
        $disk = $artir(self::num('disk_mb', $settings, $properties, 0), 'disk_mb');
        // Hostpanel'de max_mailboxes = 0 "sınırsız" demektir: e-posta kapsamındaki hesapta "e-posta da aç" kapalı olsa bile
        // müşteri sonradan e-posta ekleyebildiği için paketin kutu sınırı her zaman gönderilir (en az 1)
        $kutular = in_array('mail', $sv, true) ? $artir(max(1, self::num('max_mailboxes', $settings, $properties, 10)), 'mailboxes') : 0;
        // posta kutusu başına kota: e-posta alanı = kişi başı kota × kutu sayısı (web diskine eklenir)
        $kutuMb = in_array('mail', $sv, true) ? self::num('mailbox_mb', $settings, $properties, 0) : 0;
        if ($kutuMb > 0 && $kutular > 0) {
            $mailMb = $kutuMb * $kutular;
        }

        return [
            // yalnızca e-posta türünde hesabın diski e-posta alanıdır (eski ürünlerde web disk alanı)
            'disk_mb' => $web ? $disk : ($mailMb ?: $disk),
            'max_sites' => $web ? max(1, self::num('max_sites', $settings, $properties, 1)) : 1,
            'max_mailboxes' => $kutular,
            'max_dbs' => $web ? $artir(self::num('max_dbs', $settings, $properties, 0), 'dbs') : 0,
            'max_ftp' => $web ? $artir(self::num('max_ftp', $settings, $properties, 0), 'ftp') : 0,
            'mail_mb' => $mail && $web ? $mailMb : 0,
            'mailbox_mb' => $kutular > 0 ? $kutuMb : 0,
            'services' => $sv,
        ];
    }

    /** Ürünün sunduğu hizmetler (vitrin gruplaması için): ['web','mail'] / ['mail'] … Hostpanel ürünü değilse null. */
    public static function urunHizmetleri(Product $urun): ?array
    {
        if ($urun->server?->extension !== 'Hostpanel') {
            return null;
        }

        return self::package(ExtensionHelper::settingsToArray($urun->settings), [])['services'];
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
        $gerek = self::package($settings, $properties);
        $this->sunucuSec($service, (int) $gerek['disk_mb'] + (int) $gerek['mail_mb']);
        $this->baglan($service);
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
        try {
            self::dnsBileti($service, fn () => $this->request('post', '/accounts/' . rawurlencode($r['account']['username'] ?? $username) . '/dns'));
        } catch (\Throwable $e) {
            report($e); // DNS bileti açılamasa da hizmet açılmış sayılır
        }

        return true;
    }

    /**
     * Hizmet açılınca müşteriye "DNS kayıtları" destek talebi açar (bir hizmete bir kez).
     * Kayıtlar Hostpanel'den alınır: site için A, e-posta için MX / SPF / DMARC / DKIM / autodiscover.
     */
    public static function dnsBileti(Service $service, callable $dnsGetir): ?\App\Models\Ticket
    {
        if ($service->properties()->where('key', 'hp_dns_bileti')->exists()) {
            return null;
        }
        $dns = $dnsGetir();
        $alanlar = array_values(array_filter($dns['domains'] ?? [], fn ($d) => !empty($d['records'])));
        if (!$alanlar) {
            return null;
        }
        $yetkili = \App\Models\User::whereNotNull('role_id')->orderBy('id')->first();
        if (!$yetkili) {
            return null;
        }
        $mailVar = collect($alanlar)->contains(fn ($d) => $d['kind'] === 'mail');
        $webVar = collect($alanlar)->contains(fn ($d) => $d['kind'] === 'site');
        $bolumler = config('settings.ticket_departments', []);
        $bolumler = is_string($bolumler) ? (json_decode($bolumler, true) ?: []) : (array) $bolumler;
        $bolum = collect([$webVar ? 'Web Destek' : null, $mailVar ? 'Mail Destek' : null])->filter()
            ->first(fn ($b) => in_array($b, $bolumler, true)) ?? ($bolumler[0] ?? null);

        $ad = $service->user->first_name ?: $service->user->name;
        $satir = ['Merhaba ' . $ad . ',', '',
            '**' . $service->product->name . '** hizmetiniz açıldı. Hizmetin çalışması için alan adınızın DNS yönetim panelinde '
            . '(alan adını aldığınız firmanın panelinde) aşağıdaki kayıtları oluşturmanız gerekir.', ''];
        $tur = ['A' => 'A kaydı', 'MX' => 'MX kaydı', 'TXT' => 'TXT kaydı', 'CNAME' => 'CNAME kaydı', 'SRV' => 'SRV kaydı'];
        foreach ($alanlar as $d) {
            $satir[] = '### ' . $d['domain'] . ' — ' . ($d['kind'] === 'site' ? 'Web sitesi' : 'E-posta');
            $satir[] = '';
            foreach ($d['records'] as $k) {
                $not = match (true) {
                    $k['type'] === 'MX' => ' (öncelik: ' . strtok($k['value'], ' ') . ')',
                    $k['type'] === 'SRV' && count($srv = explode(' ', $k['value'])) === 4
                        => ' (öncelik: ' . $srv[0] . ', ağırlık: ' . $srv[1] . ', port: ' . $srv[2] . ', hedef: ' . $srv[3] . ')',
                    str_contains($k['name'], '._domainkey.') => ' (DKIM imzası)',
                    str_starts_with($k['name'], '_dmarc.') => ' (DMARC)',
                    str_starts_with($k['value'], 'v=spf1') => ' (SPF)',
                    default => '',
                };
                $deger = $k['type'] === 'MX' ? (string) substr($k['value'], strpos($k['value'], ' ') + 1) : $k['value'];
                $satir[] = '- **' . ($tur[$k['type']] ?? $k['type']) . '**' . $not;
                $satir[] = '  - Ad / Host: `' . $k['name'] . '`';
                $satir[] = '  - Değer: `' . $deger . '`';
            }
            $satir[] = '';
        }
        $satir[] = 'Bazı paneller "Ad" alanına alan adının kendisini değil yalnızca ön eki ister (ör. `www`, `_dmarc`, `dkim._domainkey`); '
            . 'alan adının kendisi için `@` yazılır.';
        $satir[] = '';
        $satir[] = 'DNS değişikliklerinin yayılması birkaç dakika ile 24 saat sürebilir. Takıldığınız bir yer olursa bu talebe yanıt yazmanız yeterli.';

        return \Illuminate\Support\Facades\DB::transaction(function () use ($service, $alanlar, $yetkili, $bolum, $satir) {
            $t = \App\Models\Ticket::create([
                'subject' => 'DNS kayıtları: ' . implode(', ', array_unique(array_column($alanlar, 'domain'))),
                'status' => 'replied',
                'priority' => 'low',
                'department' => $bolum,
                'user_id' => $service->user_id,
                'service_id' => $service->id,
            ]);
            $t->messages()->create(['user_id' => $yetkili->id, 'message' => implode("\n", $satir)]);
            $service->properties()->updateOrCreate(['key' => 'hp_dns_bileti'],
                ['name' => 'DNS destek talebi', 'value' => (string) $t->id]);

            return $t;
        });
    }

    public function suspendServer(Service $service, $settings, $properties)
    {
        $this->baglan($service);
        $this->request('post', '/accounts/' . rawurlencode($this->user($properties)) . '/suspend',
            ['reason' => 'Paymenter hizmet #' . $service->id]);

        return true;
    }

    public function unsuspendServer(Service $service, $settings, $properties)
    {
        $this->baglan($service);
        $this->request('post', '/accounts/' . rawurlencode($this->user($properties)) . '/unsuspend');

        return true;
    }

    public function terminateServer(Service $service, $settings, $properties)
    {
        $this->baglan($service);
        try {
            $this->request('delete', '/accounts/' . rawurlencode($this->user($properties)));
        } catch (Exception $e) {
            // hesap zaten yoksa hizmeti yine de kapat
            if (!str_contains($e->getMessage(), 'bulunamadı')) {
                throw $e;
            }
        }
        // yeniden açılırsa sunucu baştan seçilir
        $service->properties()->whereIn('key', ['hostpanel_username', self::SUNUCU])->delete();

        return true;
    }

    public function upgradeServer(Service $service, $settings, $properties)
    {
        $this->baglan($service);
        $pkg = self::package($settings, $properties);
        $body = $pkg;
        if (!empty($properties['domain'])) {
            // pakete yeni gelen hizmet (ör. e-posta paketinden web paketine) alan adı için açılır
            $sv = $pkg['services'];
            $body['domain'] = $properties['domain'];
            $body['php'] = (string) self::opt('php', $settings, $properties, '8.3');
            $body['ensure'] = array_values(array_filter([
                in_array('web', $sv, true) ? 'web' : null,
                in_array('mail', $sv, true) && (!in_array('web', $sv, true) || (bool) self::opt('mail', $settings, $properties, false)) ? 'mail' : null,
            ]));
        }
        // paket değişikliğiyle silinmesi onaylanan siteler: yalnızca bu paket uygulanırken ve yeni paket
        // siteleri gerçekten almıyorsa gönderilir. Hostpanel önce yeni paketin sığdığını denetler, sonra siler.
        $sil = $service->properties()->where('key', self::SILINECEK)->exists()
            ? self::silinecekler($service, $pkg, $this->hesap($service, $settings, $properties)) : [];
        if ($sil) {
            $body['delete_sites'] = $sil;
        }
        $r = $this->request('patch', '/accounts/' . rawurlencode($this->user($properties)), $body, $sil ? 900 : 180);
        $service->properties()->where('key', self::SILINECEK)->delete();
        unset(self::$hesapOnbellek[$service->id]);
        foreach ((array) ($r['warnings'] ?? []) as $w) {
            report(new Exception('Hostpanel paket değişikliği uyarısı (hizmet #' . $service->id . '): ' . $w));
        }

        return true;
    }

    /** Paket değişikliği onaylanınca silinecek siteleri kaydeder (boş liste kaydı kaldırır). */
    public static function silinecekKaydet(Service $service, Product $hedef, array $siteler): void
    {
        $siteler = array_values(array_unique(array_map('strval', $siteler)));
        if (!$siteler) {
            $service->properties()->where('key', self::SILINECEK)->delete();

            return;
        }
        $service->properties()->updateOrCreate(['key' => self::SILINECEK], [
            'name' => 'Paket değişikliğinde silinecek siteler',
            'value' => json_encode(['product_id' => $hedef->id, 'siteler' => $siteler, 'zaman' => time()]),
        ]);
    }

    /**
     * Şu an uygulanan pakette silinecek siteler. Kayıt bu pakete ait değilse, 45 günden eskiyse ya da
     * yeni paket siteleri zaten alıyorsa hiçbir site silinmez.
     */
    private static function silinecekler(Service $service, array $pkg, array $hesap): array
    {
        $v = $service->properties()->where('key', self::SILINECEK)->value('value');
        $k = $v ? json_decode($v, true) : null;
        if (!is_array($k) || (int) ($k['product_id'] ?? 0) !== (int) $service->product_id || time() - (int) ($k['zaman'] ?? 0) > 45 * 86400) {
            return [];
        }
        $mevcut = array_values(array_map(fn ($r) => (string) $r['domain'],
            array_filter((array) ($hesap['resources'] ?? []), fn ($r) => ($r['type'] ?? '') === 'site')));
        $gerek = !in_array('web', $pkg['services'], true) ? count($mevcut)
            : ($pkg['max_sites'] > 0 ? count($mevcut) - (int) $pkg['max_sites'] : 0);

        return $gerek > 0 ? array_values(array_intersect((array) ($k['siteler'] ?? []), $mevcut)) : [];
    }

    /** Bekleyen paket düşürme talebi (yoksa null): product_id, plan_id, configs, siteler, gecis, eski_fiyat, yeni_fiyat, hata */
    public static function planliTalep(Service $service): ?array
    {
        $v = $service->properties()->where('key', self::PLANLI)->value('value');
        $t = $v ? json_decode($v, true) : null;

        return is_array($t) && !empty($t['product_id']) ? $t : null;
    }

    private static function talepKaydet(Service $service, array $t): void
    {
        $service->properties()->updateOrCreate(['key' => self::PLANLI],
            ['name' => 'Planlı paket düşürme', 'value' => json_encode($t, JSON_UNESCAPED_UNICODE)]);
    }

    /** Hizmetin hedef paket ve seçeneklerle hesaplanan dönem fiyatı (kaydetmeden). */
    private static function yeniFiyat(Service $service, Product $hedef, $plan, array $configs): float
    {
        $y = $service->replicate();
        $y->product_id = $hedef->id;
        $y->plan_id = $plan->id;
        $y->setRelation('product', $hedef);
        $y->setRelation('plan', $plan);
        $y->setRelation('currency', $service->currency);
        $y->setRelation('user', $service->user);
        $y->setRelation('coupon', $service->coupon);
        $y->setRelation('configs', self::yeniConfigler($service, $hedef, $configs));

        return (float) $y->calculatePrice();
    }

    /** Geçişten sonra hizmette kalacak yapılandırma seçenekleri (kaydedilmemiş modeller). */
    private static function yeniConfigler(Service $service, Product $hedef, array $configs)
    {
        $yukseltilebilir = $hedef->upgradableConfigOptions->pluck('id')->all();
        $kalan = $service->configs()->with('configValue')->get()
            ->filter(fn ($c) => !array_key_exists($c->config_option_id, $configs) && !in_array($c->config_option_id, $yukseltilebilir));

        return $kalan->concat(collect($configs)->map(fn ($v, $k) => new \App\Models\ServiceConfig(['config_option_id' => $k, 'config_value_id' => $v]))->values());
    }

    /** Bekleyen (ödenmemiş) yenileme faturasının hizmet kalemini fiyat ve paket adıyla günceller. */
    private static function faturaGuncelle(Service $service, float $fiyat, ?string $eskiAd, ?string $yeniAd): void
    {
        $kalemler = \App\Models\InvoiceItem::where('reference_type', Service::class)->where('reference_id', $service->id)
            ->whereHas('invoice', fn ($q) => $q->where('status', \App\Models\Invoice::STATUS_PENDING))->get();
        foreach ($kalemler as $k) {
            $k->price = $fiyat;
            if ($eskiAd && $yeniAd && str_starts_with((string) $k->description, $eskiAd)) {
                $k->description = $yeniAd . substr((string) $k->description, strlen($eskiAd));
            }
            $k->save();
        }
    }

    /**
     * Müşterinin paket ekranından düşürme talebi. Hiçbir şey hemen değişmez; hizmetin yenileme fiyatı ve
     * bekleyen yenileme faturası yeni pakete göre düzenlenir, geçiş dönem sonunda (expires_at) yapılır.
     */
    public static function talepOlustur(\App\Livewire\Services\Upgrade $c, array $siteler): void
    {
        [$plan, $secim] = self::secimHazirla($c);
        if (!$plan) {
            throw new \RuntimeException(__('services.invalid_upgrade'));
        }
        \Illuminate\Support\Facades\DB::transaction(function () use ($c, $siteler, $plan, $secim) {
            $service = Service::where('id', $c->service->id)->lockForUpdate()->first();
            $hedef = $c->upgradeProduct;
            $yeni = self::yeniFiyat($service, $hedef, $plan, $secim);
            $onceki = self::planliTalep($service);
            $eskiFiyat = $onceki['eski_fiyat'] ?? (float) $service->price;
            self::talepKaydet($service, [
                'product_id' => $hedef->id, 'plan_id' => $plan->id, 'configs' => $secim, 'siteler' => array_values($siteler),
                'gecis' => \Carbon\Carbon::parse($service->expires_at)->toIso8601String(), 'talep' => now()->toIso8601String(),
                'eski_urun' => $service->product->name, 'yeni_urun' => $hedef->name, 'eski_fiyat' => $eskiFiyat, 'yeni_fiyat' => $yeni,
            ]);
            $service->price = $yeni;
            $service->save();
            self::faturaGuncelle($service, $yeni, $onceki['yeni_urun'] ?? $service->product->name, $hedef->name);
        });
    }

    /** Talebi iptal eder: yenileme fiyatı ve bekleyen fatura eski pakete döner. */
    public static function talepIptal(Service $service): bool
    {
        return \Illuminate\Support\Facades\DB::transaction(function () use ($service) {
            $service = Service::where('id', $service->id)->lockForUpdate()->first();
            $t = self::planliTalep($service);
            if (!$t) {
                return false;
            }
            $service->price = (float) $t['eski_fiyat'];
            $service->save();
            self::faturaGuncelle($service, (float) $t['eski_fiyat'], $t['yeni_urun'] ?? null, $service->product->name);
            $service->properties()->where('key', self::PLANLI)->delete();

            return true;
        });
    }

    /** Zamanlayıcı (saatlik): süresi dolan hizmetlerde talep edilen pakete geçer. */
    public static function planliGecisler(): int
    {
        $n = 0;
        foreach (Service::whereHas('properties', fn ($q) => $q->where('key', self::PLANLI))->whereIn('status', [Service::STATUS_ACTIVE, Service::STATUS_SUSPENDED])->get() as $s) {
            $t = self::planliTalep($s);
            if ($t && now()->gte(\Carbon\Carbon::parse($t['gecis']))) {
                $n += self::talepUygula($s, $t) ? 1 : 0;
            }
        }

        return $n;
    }

    /** Talebi uygular; Hostpanel reddederse Paymenter kaydı geri alınır, talep hata notuyla bekler (saatlik yeniden denenir). */
    public static function talepUygula(Service $service, array $t): bool
    {
        $hedef = Product::with(['plans', 'server'])->find($t['product_id']);
        $plan = $hedef?->plans->firstWhere('id', $t['plan_id']);
        $hata = null;
        if (!$hedef || !$plan || $hedef->server_id !== $service->product->server_id) {
            $hata = 'Talep edilen paket artık yok.';
        } else {
            $k = self::paketKontrol($service, $hedef, (array) ($t['configs'] ?? []), (array) ($t['siteler'] ?? []));
            if (!$k['uygun']) {
                $hata = implode(' ', $k['sorunlar']);
            }
        }
        if (!$hata) {
            try {
                \Illuminate\Support\Facades\DB::transaction(function () use ($service, $hedef, $plan, $t) {
                    $configs = (array) ($t['configs'] ?? []);
                    $service->product_id = $hedef->id;
                    $service->plan_id = $plan->id;
                    $service->save();
                    $yukseltilebilir = $hedef->upgradableConfigOptions->pluck('id')->all();
                    $service->configs()->whereIn('config_option_id', $yukseltilebilir)->whereNotIn('config_option_id', array_keys($configs))->delete();
                    foreach ($configs as $k => $v) {
                        $service->configs()->updateOrCreate(['config_option_id' => $k], ['config_value_id' => $v]);
                    }
                    $service->refresh();
                    $service->price = $service->calculatePrice();
                    $service->save();
                    self::faturaGuncelle($service, (float) $service->price, $t['eski_urun'] ?? null, $hedef->name);
                    self::silinecekKaydet($service, $hedef, (array) ($t['siteler'] ?? []));
                    $service->properties()->where('key', self::PLANLI)->delete();
                    // Hostpanel reddederse istisna fırlar, Paymenter'daki değişiklik geri alınır
                    ExtensionHelper::upgradeServer($service);
                });

                return true;
            } catch (\Throwable $e) {
                report($e);
                $hata = $e->getMessage();
            }
        }
        self::talepKaydet($service, array_merge($t, ['hata' => $hata, 'deneme' => now()->toIso8601String()]));

        return false;
    }

    /** Hizmetin Hostpanel hesabındaki siteler (alan adları); okunamazsa boş. */
    public static function siteler(Service $service): array
    {
        $h = self::hesapBilgisi($service);

        return array_values(array_map(fn ($r) => (string) $r['domain'],
            array_filter((array) ($h['resources'] ?? []), fn ($r) => ($r['type'] ?? '') === 'site')));
    }

    /** Hostpanel'deki hesabın paketi ve gerçek kullanımı (GET /accounts/{kullanıcı}). */
    public function hesap(Service $service, $settings, $properties): array
    {
        $this->baglan($service);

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
    public static function paketKontrol(Service $service, Product $hedef, array $secim = [], array $silinecek = []): array
    {
        // siteler: pakete geçmek için silinmesi gereken siteler (site_sil > 0 ise en az o kadarı silinmeli)
        $out = ['uygun' => true, 'sorunlar' => [], 'kullanim' => null, 'paket' => null, 'yon' => null, 'siteler' => [], 'site_sil' => 0];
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
        $simdiProps = $props;
        $props = array_merge($props, self::secimOzellikleri($secim));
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
        $tumSiteler = array_values(array_filter($res, fn ($r) => ($r['type'] ?? '') === 'site'));
        // paket değişikliğiyle silinecek siteler yokmuş gibi denetlenir
        $siteler = array_values(array_filter($tumSiteler, fn ($r) => !in_array((string) $r['domain'], $silinecek, true)));
        $postalar = array_values(array_filter($res, fn ($r) => ($r['type'] ?? '') !== 'site'));
        $mb = fn ($b) => (float) $b / 1048576;
        $web = $mb(array_sum(array_map(fn ($r) => $r['used_bytes'] ?? 0, $siteler)));
        $posta = $mb(array_sum(array_map(fn ($r) => $r['used_bytes'] ?? 0, $postalar)));
        $kutu = (int) array_sum(array_map(fn ($r) => $r['mailboxes_used'] ?? 0, $postalar));
        $db = (int) array_sum(array_map(fn ($r) => $r['databases'] ?? 0, $siteler));
        $ftp = (int) array_sum(array_map(fn ($r) => $r['ftp'] ?? 0, $siteler));
        $out['kullanim'] = ['web_mb' => $web, 'posta_mb' => $posta, 'toplam_mb' => $mb($h['used_bytes'] ?? 0),
            'site' => count($siteler), 'kutu' => $kutu, 'db' => $db, 'ftp' => $ftp, 'role' => $h['role'] ?? 'customer', 'services' => (array) ($h['services'] ?? ['mail', 'web'])];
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
            $out['siteler'] = array_column($tumSiteler, 'domain');
            $out['site_sil'] = count($tumSiteler);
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
            if (!$out['site_sil']) {
                $out['siteler'] = array_column($tumSiteler, 'domain');
                $out['site_sil'] = count($tumSiteler) - $p['max_sites'];
            }
        }
        if (($p['max_dbs'] ?? 0) > 0 && $db > $p['max_dbs']) {
            $sorun($db . ' veritabanınız var, bu paket ' . $p['max_dbs'] . ' veritabanı veriyor. '
                . 'Bu pakete geçmek için en az ' . ($db - $p['max_dbs']) . ' veritabanını silmelisiniz.');
        }
        if (($p['max_ftp'] ?? 0) > 0 && $ftp > $p['max_ftp']) {
            $sorun($ftp . ' FTP hesabınız var, bu paket ' . $p['max_ftp'] . ' FTP hesabı veriyor. '
                . 'Bu pakete geçmek için en az ' . ($ftp - $p['max_ftp']) . ' FTP hesabını silmelisiniz.');
        }
        $enBuyukKutu = $mb(max(array_map(fn ($r) => $r['mailbox_max_used_bytes'] ?? 0, $postalar) ?: [0]));
        if (($p['mailbox_mb'] ?? 0) > 0 && $enBuyukKutu > $p['mailbox_mb']) {
            $sorun('En dolu posta kutunuz ' . self::boyut($enBuyukKutu) . ' kullanıyor, bu paket posta kutusu başına '
                . self::boyut($p['mailbox_mb']) . ' veriyor. Bu pakete geçmek için o kutudan en az '
                . self::boyut($enBuyukKutu - $p['mailbox_mb']) . ' e-posta silmelisiniz.');
        }
        if ($p['max_mailboxes'] > 0 && $kutu > $p['max_mailboxes']) {
            $sorun($kutu . ' posta kutunuz var, bu paket ' . $p['max_mailboxes'] . ' posta kutusu veriyor. '
                . 'Bu pakete geçmek için en az ' . ($kutu - $p['max_mailboxes']) . ' posta kutusunu silmelisiniz.');
        }
        $out['yon'] = self::paketYonu($service, $hedef, $secim);

        return $out;
    }

    /** Hedef paket mevcut pakete göre büyük mü küçük mü (kullanım okunmadan): yukselt | dusur | ayni */
    public static function paketYonu(Service $service, Product $hedef, array $secim = []): string
    {
        if ($hedef->id === $service->product_id && $secim) {
            // yalnızca ek özellikler değişiyor: ucuzlayan seçim azaltmadır, paket düşürme gibi dönem sonunda uygulanır
            $fark = self::yeniFiyat($service, $hedef, $service->plan, self::gecerliSecim($hedef, $secim)) - (float) $service->calculatePrice();

            return abs($fark) < 0.005 ? 'ayni' : ($fark < 0 ? 'dusur' : 'yukselt');
        }
        $props = ExtensionHelper::getServiceProperties($service);
        $simdi = self::package(ExtensionHelper::settingsToArray($service->product->settings), $props);
        $p = self::package(ExtensionHelper::settingsToArray($hedef->settings), array_merge($props, self::secimOzellikleri($secim)));
        $top = fn ($x) => $x['disk_mb'] ? $x['disk_mb'] + $x['mail_mb'] : PHP_INT_MAX; // 0 = sınırsız
        if ($top($p) === $top($simdi)) {
            $fiyat = fn ($u) => (float) ($u->price(null, $service->plan->billing_period, $service->plan->billing_unit, $service->currency_code)->price ?? 0);
            $a = $fiyat($hedef);
            $b = $fiyat($service->product);

            return $a == $b ? 'ayni' : ($a < $b ? 'dusur' : 'yukselt');
        }

        return $top($p) < $top($simdi) ? 'dusur' : 'yukselt';
    }

    /** Yükseltme ekranında seçilen yapılandırma seçenekleri (seçenek id => değer id) -> özellik anahtarları. */
    public static function secimOzellikleri(array $secim): array
    {
        $out = [];
        foreach ($secim as $optionId => $valueId) {
            $o = \App\Models\ConfigOption::with('children')->find($optionId);
            if (!$o || !$o->env_variable) {
                continue;
            }
            if ($o->type === 'checkbox') {
                $valueId = $valueId ? $o->children->first()?->id : null;
            }
            $v = $valueId ? $o->children->firstWhere('id', (int) $valueId) : null;
            $out[$o->env_variable] = $v ? ($v->env_variable ?? $v->name) : null;
        }

        return $out;
    }

    /** Müşteri yükseltme ekranının modu: yukselt | dusur | ozellik | null (hepsi). */
    public static function yukseltmeModu(Service $service): ?string
    {
        $m = session('hp_yukseltme_modu.' . $service->id);

        return in_array($m, ['yukselt', 'dusur', 'ozellik'], true) ? $m : null;
    }

    /**
     * Paket/özellik değişikliğinin ücretini hizmetin ödenmemiş faturasına (proforma) ekler; bekleyen fatura yoksa
     * false döner ve Paymenter yeni fatura keser. Fatura ödenince değişiklik Hostpanel'e uygulanır.
     */
    public static function proformayaEkle(\App\Livewire\Services\Upgrade $c): bool
    {
        $service = Service::where('id', $c->service->id)->lockForUpdate()->first();
        $bekleyen = \App\Models\Invoice::where('status', \App\Models\Invoice::STATUS_PENDING)
            ->where('user_id', $service->user_id)->where('currency_code', $service->currency_code)
            ->whereHas('items', fn ($q) => $q->where('reference_type', Service::class)->where('reference_id', $service->id))
            ->latest('id')->first();
        if (!$bekleyen || $service->upgrade()->where('status', \App\Models\ServiceUpgrade::STATUS_PENDING)->exists()) {
            return false;
        }
        [$plan, $secim] = self::secimHazirla($c);
        if (!$plan) {
            return false;
        }
        $simdiki = $service->configs->pluck('config_value_id', 'config_option_id')
            ->filter(fn ($v, $k) => $c->upgradeProduct->upgradableConfigOptions->contains('id', $k))->toArray();
        if ($c->upgradeProduct->id === $service->product_id && $secim == $simdiki) {
            return false; // değişiklik yok: Paymenter kendi uyarısını gösterir
        }
        $upg = new \App\Models\ServiceUpgrade(['service_id' => $service->id, 'product_id' => $c->upgradeProduct->id, 'plan_id' => $plan->id]);
        $upg->setRelation('service', $service);
        $upg->setRelation('product', $c->upgradeProduct);
        $upg->setRelation('configs', collect(array_map(fn ($v, $k) => new \App\Models\ServiceConfig(['config_option_id' => $k, 'config_value_id' => $v]), $secim, array_keys($secim))));
        $fark = $upg->calculatePrice();
        if ($fark->price <= 0) {
            return false; // ücretsiz/iade: Paymenter hemen uygular
        }
        \Illuminate\Support\Facades\DB::transaction(function () use ($upg, $secim, $bekleyen, $service, $c, $fark) {
            $upg->unsetRelation('configs');
            $upg->invoice_id = $bekleyen->id;
            $upg->save();
            foreach ($secim as $k => $v) {
                $upg->configs()->create(['config_option_id' => $k, 'config_value_id' => $v]);
            }
            $bekleyen->items()->create([
                'description' => self::degisiklikAciklamasi($upg->fresh(['configs.configOption', 'configs.configValue', 'service.product', 'product'])),
                'price' => $fark->price,
                'quantity' => 1,
                'reference_id' => $upg->id,
                'reference_type' => \App\Models\ServiceUpgrade::class,
            ]);
            // yenileme kalemi yeni paketin fiyatıyla (ödenince sonraki dönem de yeni paketle başlar)
            $yeni = $service->replicate();
            $yeni->setRelation('plan', $upg->plan);
            $yeni->setRelation('currency', $service->currency);
            $yeni->setRelation('user', $service->user);
            $yeni->setRelation('coupon', $service->coupon);
            $yeni->setRelation('configs', $upg->configs()->with('configValue')->get()->concat(
                $service->configs()->with('configValue')->whereNotIn('config_option_id', array_keys($secim))
                    ->whereNotIn('config_option_id', $c->upgradeProduct->upgradableConfigOptions->pluck('id'))->get()));
            $bekleyen->items()->where('reference_type', Service::class)->where('reference_id', $service->id)
                ->update(['price' => $yeni->calculatePrice()]);
        });
        $c->notify('Değişiklik ücreti ödenmemiş faturanıza eklendi. Fatura ödenince paketiniz güncellenir.', 'success', true);
        $c->redirect(route('invoices.show', $bekleyen), true);

        return true;
    }

    /** Yükseltme ekranındaki hedef plan ve geçerli seçenek seçimi [plan|null, [seçenek id => değer id]]. */
    private static function secimHazirla(\App\Livewire\Services\Upgrade $c): array
    {
        $plan = $c->upgradeProduct->availablePlans()
            ->where('billing_period', $c->service->plan->billing_period)
            ->where('billing_unit', $c->service->plan->billing_unit)->first();

        return [$plan, self::gecerliSecim($c->upgradeProduct, (array) $c->configOptions)];
    }

    /** Seçim hizmettekinden farklı mı? Daha önce seçilmemiş seçenekte "Paketle gelen" (boş değer) değişiklik sayılmaz. */
    private static function secimDegisti(Service $service, array $gelen): bool
    {
        $simdi = $service->configs()->pluck('config_value_id', 'config_option_id')->all();
        $yeni = self::gecerliSecim($service->product, $gelen);
        foreach ($service->product->upgradableConfigOptions as $o) {
            $v = $yeni[$o->id] ?? null;
            $eski = $simdi[$o->id] ?? null;
            if ($v == $eski || ($eski === null && ($o->children->firstWhere('id', $v)?->env_variable ?? '') === '')) {
                continue;
            }

            return true;
        }

        return false;
    }

    /** Ekrandan gelen seçimin ürüne ait ve geçerli olanları [seçenek id => değer id]. */
    private static function gecerliSecim(Product $urun, array $gelen): array
    {
        $secim = [];
        foreach ($urun->upgradableConfigOptions as $option) {
            $v = $gelen[$option->id] ?? null;
            if ($option->type === 'checkbox') {
                $v = $v ? $option->children->first()?->id : null;
            }
            if ($v !== null && $option->children->contains('id', $v)) {
                $secim[$option->id] = (int) $v;
            }
        }

        return $secim;
    }

    /** Fatura kalemi için Türkçe açıklama: "Paket değişikliği: A → B (Web disk: 10 GB, ...)" */
    public static function degisiklikAciklamasi(\App\Models\ServiceUpgrade $u): string
    {
        $eski = $u->service?->product?->name;
        $yeni = $u->product?->name;
        $t = $eski === $yeni ? 'Paket özellikleri değişikliği: ' . $yeni : 'Paket değişikliği: ' . $eski . ' → ' . $yeni;
        $oz = [];
        foreach ($u->configs as $cfg) {
            $onceki = $u->service?->configs->firstWhere('config_option_id', $cfg->config_option_id)?->config_value_id;
            // önceden seçilmemiş seçenekte "Paketle gelen" (boş değer) değişiklik sayılmaz
            $varsayilan = $onceki === null && ($cfg->configValue?->env_variable ?? '') === '';
            if ($cfg->configOption && $cfg->configValue && $onceki != $cfg->config_value_id && !$varsayilan) {
                $oz[] = $cfg->configOption->name . ': ' . $cfg->configValue->name;
            }
        }

        return $oz ? $t . ' (' . implode(', ', $oz) . ')' : $t;
    }

    public function boot()
    {
        \Illuminate\Support\Facades\View::addNamespace('hostpanel', __DIR__ . '/resources/views');
        \Livewire\Livewire::component('hostpanel.paket-degistir', Livewire\PaketDegistir::class);
        // ürün başka sunucuya bağlanınca açılmış hizmetler eski sunucusunda kalır
        Product::updating(function (Product $u) {
            if ($u->isDirty('server_id') && $u->getOriginal('server_id')
                && Server_::where('extension', 'Hostpanel')->whereKey($u->getOriginal('server_id'))->exists()) {
                self::hizmetleriSabitle($u->id, (int) $u->getOriginal('server_id'));
            }
        });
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
            if (!$component instanceof \App\Livewire\Services\Upgrade || !in_array($method, ['nextStep', 'doUpgrade'], true)
                || $component->upgradeProduct?->server?->extension !== 'Hostpanel') {
                return;
            }
            $service = $component->service;
            $secim = $method === 'doUpgrade' ? (array) $component->configOptions : [];
            // "Web sitesini sil ve paketi değiştir": seçilen siteler düğmeden gelir (çok adımlıda oturumda tutulur)
            $anahtar = 'hp_silinecek.' . $service->id;
            if (array_key_exists(0, $params)) {
                session([$anahtar => array_values(array_intersect(array_map('strval', (array) $params[0]), self::siteler($service)))]);
            }
            $sil = (array) session($anahtar, []);
            if (self::planliTalep($service)) {
                $component->notify('Bekleyen bir paket düşürme talebiniz var. Başka bir değişiklik için önce hizmet sayfasından talebi iptal edin.', 'error');
                $returnEarly();

                return;
            }
            if ($method === 'doUpgrade' && $component->upgradeProduct->id === $service->product_id && !self::secimDegisti($service, $secim)) {
                $component->notify(__('services.upgrade_no_changes'), 'error');
                $returnEarly();

                return;
            }
            $k = self::paketKontrol($service, $component->upgradeProduct, $secim, $sil);
            if (!$k['uygun']) {
                $component->notify(implode(' ', $k['sorunlar']), 'error');
                $returnEarly();

                return;
            }
            // paket düşürme: hemen yapılmaz, iade yok; talep kaydedilir, geçiş dönem sonunda otomatik
            if ($method === 'doUpgrade' && self::paketYonu($service, $component->upgradeProduct, $secim) === 'dusur') {
                $component->validate();
                try {
                    self::talepOlustur($component, $sil);
                } catch (\Throwable $e) {
                    report($e);
                    $component->notify('Talep oluşturulamadı: ' . $e->getMessage(), 'error');
                    $returnEarly();

                    return;
                }
                session()->forget($anahtar);
                $component->notify(($component->upgradeProduct->id === $service->product_id ? 'Özellik azaltma talebiniz alındı. Değişiklik '
                    : 'Paket düşürme talebiniz alındı. ' . $component->upgradeProduct->name . ' paketine geçiş ')
                    . \Carbon\Carbon::parse($service->expires_at)->translatedFormat('d F Y') . ' tarihinde otomatik yapılır.', 'success', true);
                $component->redirect(route('services.show', $service), true);
                $returnEarly();

                return;
            }
            if ($method === 'doUpgrade' && $service->upgradable) {
                $component->validate();
                // siteler şimdi silinmez: paket değişikliği uygulanırken (ödeme gerekiyorsa ödeme sonrası) silinir
                self::silinecekKaydet($service, $component->upgradeProduct, $sil);
                try {
                    if (self::proformayaEkle($component)) {
                        $returnEarly();
                    }
                } catch (\Throwable $e) {
                    report($e); // proformaya eklenemezse Paymenter ayrı fatura keser
                }
            }
        });
        // Paket değiştir / yükselt / düşür / özellikleri değiştir: mod bağlantıdan gelir (?tur=...)
        \Livewire\on('mount', function ($component) {
            if (!$component instanceof \App\Livewire\Services\Upgrade || request()->header('X-Livewire')) {
                return;
            }
            $m = request()->query('tur');
            session()->forget('hp_silinecek.' . $component->service->id);
            session(['hp_yukseltme_modu.' . $component->service->id => in_array($m, ['yukselt', 'dusur', 'ozellik'], true) ? $m : null]);
            if ($m === 'ozellik' && $component->step === 1 && $component->service->product->upgradableConfigOptions()->count() > 0) {
                $component->upgrade = $component->service->product_id;
                $component->upgradeProduct = $component->service->product;
                $component->nextStep();
            }
        });
        // Paymenter'ın İngilizce yükseltme kalemi açıklaması
        \App\Models\InvoiceItem::creating(function ($item) {
            if ($item->reference_type === \App\Models\ServiceUpgrade::class && str_starts_with((string) $item->description, 'Upgrade ')) {
                $u = \App\Models\ServiceUpgrade::with(['configs.configOption', 'configs.configValue', 'service.product', 'service.configs', 'product'])->find($item->reference_id);
                if ($u) {
                    $item->description = self::degisiklikAciklamasi($u);
                }
            }
        });

        // dönem sonu gelen paket düşürme talepleri (schedule:run her dakika çalışır)
        if (app()->runningInConsole()) {
            \Illuminate\Support\Facades\Schedule::call(fn () => self::planliGecisler())->hourly()
                ->name('hostpanel-planli-paket-gecisi')->withoutOverlapping(30)->onOneServer();
        }
        // müşteri: bekleyen paket düşürme talebini iptal et
        Route::middleware(['web', 'auth'])->post('/hizmet/{service}/paket-talebi/iptal', function (Service $service) {
            abort_unless($service->user_id === auth()->id(), 403);
            $ok = self::talepIptal($service);
            session()->put('notification', ['message' => $ok ? 'Paket düşürme talebiniz iptal edildi; yenileme faturanız mevcut paketinize göre düzenlendi.' : 'Bekleyen talep bulunamadı.', 'type' => $ok ? 'success' : 'error']);

            return redirect()->route('services.show', $service);
        })->name('hostpanel.talep-iptal');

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
        $this->baglan($service);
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
