<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Models\Category;
use App\Models\Product;
use Illuminate\Support\Facades\Route;
use Illuminate\Support\Facades\Storage;
use Illuminate\Support\Str;
use Throwable;

/**
 * Arama motoru uyumu: sayfa başına başlık, açıklama, kanonik adres, robots, Open Graph / Twitter kartı,
 * yapılandırılmış veri (Organization, WebSite, BreadcrumbList, Product) ve /sitemap.xml, /robots.txt.
 * Yalnızca vitrin sayfaları (ana sayfa, kategori, ürün, site sayfaları) dizine eklenir; müşteri paneli,
 * sepet, ödeme ve yönetim sayfaları noindex'tir.
 */
class Seo
{
    /** Dizine eklenen (herkese açık vitrin) rotalar. */
    public const ACIK = ['home', 'category.show', 'products.show', 'site.page'];

    /** Bağlantıları izlenen ama dizine eklenmeyen rotalar (giriş, kayıt). */
    public const IZLE = ['login', 'register', 'password.request'];

    /** robots.txt içinde taranması engellenen yollar. */
    public const KAPALI = ['/admin', '/yonetim', '/dashboard', '/account', '/invoices', '/services', '/tickets', '/cart',
        '/checkout', '/livewire', '/hizmet/', '/destek/', '/para-birimi/', '/email/', '/2fa', '/password/reset', '/oauth/',
        '/products/*/*/checkout', '/*?*currency='];

    public const ROTA_BASLIK = ['login' => 'Giriş yap', 'register' => 'Kayıt ol', 'password.request' => 'Şifremi unuttum',
        'password.reset' => 'Şifre sıfırlama', '2fa' => 'İki adımlı doğrulama', 'cart' => 'Sepet', 'dashboard' => 'Müşteri paneli',
        'invoices' => 'Faturalar', 'services' => 'Hizmetler', 'tickets' => 'Destek talepleri', 'tickets.create' => 'Yeni destek talebi',
        'account' => 'Hesabım', 'account.security' => 'Güvenlik', 'account.credits' => 'Bakiye', 'account.payment-methods' => 'Ödeme yöntemleri',
        'account.notifications' => 'Bildirimler', 'verification.notice' => 'E-posta doğrulama'];

    public static function kaydet(): void
    {
        Route::middleware('web')->group(function () {
            Route::get('/sitemap.xml', fn () => response(self::sitemap(), 200, ['Content-Type' => 'application/xml; charset=UTF-8']))
                ->name('seo.sitemap');
            Route::get('/robots.txt', fn () => response(self::robots(), 200, ['Content-Type' => 'text/plain; charset=UTF-8']))
                ->name('seo.robots');
        });
    }

    public static function marka(): string
    {
        return (string) (config('settings.company_name') ?: config('app.name', 'HostPanel'));
    }

    /** Paketle gelen marka dosyası (public/marka). */
    public static function dosya(string $ad): string
    {
        return asset('marka/' . $ad);
    }

    public static function logoUrl(): string
    {
        $l = config('settings.logo');

        return $l ? Storage::url($l) : self::dosya('icon-512.png');
    }

    private static function temiz(?string $s, int $n = 160): string
    {
        $s = str_ireplace(['<br>', '<br/>', '<br />', '</li>', '</p>', '</h1>', '</h2>', '</h3>', '</h4>'], [', ', ', ', ', ', ', ', '. ', '. ', '. ', '. ', '. '], (string) $s);
        $s = html_entity_decode(strip_tags($s), ENT_QUOTES | ENT_HTML5, 'UTF-8');
        $s = preg_replace('/[#*_`>|]+/u', ' ', $s); // markdown işaretleri
        $s = preg_replace('/\s+/u', ' ', $s);
        $s = preg_replace('/\s*([,.])(\s*[,.])+/u', '$1', $s); // ", ." / ", ," tekrarları
        $s = trim(preg_replace('/\s+([,.])/u', '$1', $s), " ,");

        return Str::limit($s, $n, '…');
    }

    private static function tam(string $u): string
    {
        return Str::startsWith($u, ['http://', 'https://']) ? $u : url($u);
    }

    private static function sayfa(string $kind, ?string $slug = null)
    {
        $c = \Paymenter\Extensions\Others\SiteEditor\Models\Page::class;
        if (!class_exists($c) || !$c::active()) {
            return null;
        }
        try {
            return $slug === null ? $c::forKind($kind) : $c::where('kind', 'page')->where('slug', $slug)->first();
        } catch (Throwable) {
            return null;
        }
    }

    /** Sayfanın bloklarından açıklama olarak kullanılabilecek ilk metin. */
    private static function blokMetni($page): string
    {
        foreach ((array) ($page?->blocks ?? []) as $b) {
            $d = (array) ($b['data'] ?? []);
            foreach (['subtitle', 'text', 'body', 'content'] as $k) {
                if (!empty($d[$k]) && is_string($d[$k])) {
                    return self::temiz($d[$k]);
                }
            }
        }

        return '';
    }

    private static function varsayilanAciklama(): string
    {
        return self::temiz(theme('seo_aciklama', '') ?: theme('footer_about', '')
            ?: 'Hızlı, güvenli ve kolay yönetilen web hosting ve kurumsal e-posta paketleri. DDoS korumalı altyapı, ücretsiz SSL ve Türkçe destek.');
    }

    /**
     * Sayfanın SEO bilgisi. $title/$description/$image düzenin (layout) değişkenleridir.
     *
     * @return array{title:string,description:string,robots:string,canonical:?string,image:string,type:string,jsonld:array}
     */
    public static function bilgi($title = null, $description = null, $image = null): array
    {
        $marka = self::marka();
        $r = request()->route();
        $ad = $r?->getName();
        $title = is_string($title) ? trim($title) : null;
        $out = ['title' => '', 'description' => '', 'robots' => 'noindex, nofollow', 'canonical' => null,
            'image' => '', 'type' => 'website', 'jsonld' => []];

        $sayfa = null;
        $urun = null;
        $kategori = null;
        try {
            if ($ad === 'site.page') {
                $sayfa = self::sayfa('page', (string) $r->parameter('slug'));
            } elseif ($ad === 'home') {
                $sayfa = self::sayfa('home');
            } elseif ($ad === 'category.show' || $ad === 'products.show') {
                $kategori = $r->parameter('category');
                $kategori = $kategori instanceof Category ? $kategori : Category::where('slug', (string) $kategori)->first();
                if ($ad === 'products.show' && $kategori) {
                    $p = $r->parameter('product');
                    $urun = $p instanceof Product ? $p : $kategori->products()->where('slug', (string) $p)->where('hidden', false)->first();
                }
            }
        } catch (Throwable) {
        }

        // başlık (düzene başlık gelmeyen sayfalar rota adından)
        $title = $title ?: (self::ROTA_BASLIK[$ad] ?? null);
        if ($ad === 'home') {
            $out['title'] = theme('seo_baslik', '') ?: $marka . ' | Hızlı ve Güvenli Web Hosting, Kurumsal E-posta';
        } elseif ($title && !in_array($title, ['Home', 'Ana sayfa', $marka], true)) {
            $out['title'] = Str::limit($title, 60, '') . ' | ' . $marka;
        } else {
            $out['title'] = $marka;
        }

        // açıklama
        $acik = null;
        if (is_string($description) && trim($description) !== '') {
            $acik = self::temiz($description);
        } elseif ($urun) {
            $acik = self::temiz($urun->description) ?: ($urun->name . ' paketi: ' . ($kategori?->name ?? '') . ' – ' . $marka);
        } elseif ($kategori) {
            $acik = self::temiz($kategori->description) ?: ($kategori->name . ' paketleri ve fiyatları. ' . self::varsayilanAciklama());
        } elseif ($sayfa) {
            $acik = self::temiz($sayfa->meta_description) ?: self::blokMetni($sayfa);
        }
        $out['description'] = self::temiz($acik ?: self::varsayilanAciklama());

        // dizinleme
        $yayinda = !($ad === 'site.page' && $sayfa && !$sayfa->is_published);
        if (in_array($ad, self::ACIK, true) && $yayinda && !request()->query()) {
            $out['robots'] = 'index, follow, max-image-preview:large, max-snippet:-1';
        } elseif (in_array($ad, self::ACIK, true) && $yayinda) {
            $out['robots'] = 'noindex, follow'; // sorgu parametreli kopya (ör. ?currency=)
        } elseif (in_array($ad, self::IZLE, true)) {
            $out['robots'] = 'noindex, follow';
        }
        if (in_array($ad, self::ACIK, true)) {
            $out['canonical'] = $ad === 'home' ? route('home') : url()->current();
        }

        // görsel
        $img = is_string($image) && $image !== '' ? $image : null;
        if (!$img && $urun?->image) {
            $img = Storage::url($urun->image);
        }
        if (!$img && $kategori?->image) {
            $img = Storage::url($kategori->image);
        }
        $out['image'] = self::tam($img ?: (theme('seo_gorsel', '') ?: self::dosya('og.png')));

        // yapılandırılmış veri
        if (in_array($ad, self::ACIK, true)) {
            $out['jsonld'][] = self::kurum();
        }
        if ($ad === 'home') {
            $out['jsonld'][] = ['@context' => 'https://schema.org', '@type' => 'WebSite', 'name' => $marka,
                'url' => route('home'), 'inLanguage' => 'tr-TR', 'description' => $out['description']];
        }
        $sss = [];
        foreach ((array) ($sayfa?->blocks ?? []) as $b) {
            if (($b['type'] ?? '') === 'faq') {
                foreach ((array) ($b['data']['items'] ?? []) as $q) {
                    if (!empty($q['q']) && !empty($q['a'])) {
                        $sss[] = ['@type' => 'Question', 'name' => self::temiz($q['q'], 300),
                            'acceptedAnswer' => ['@type' => 'Answer', 'text' => self::temiz($q['a'], 2000)]];
                    }
                }
            }
        }
        if ($sss && in_array($ad, self::ACIK, true)) {
            $out['jsonld'][] = ['@context' => 'https://schema.org', '@type' => 'FAQPage', 'mainEntity' => $sss];
        }
        if ($kategori) {
            $yol = [['@type' => 'ListItem', 'position' => 1, 'name' => 'Ana sayfa', 'item' => route('home')],
                ['@type' => 'ListItem', 'position' => 2, 'name' => $kategori->name, 'item' => route('category.show', ['category' => $kategori->slug])]];
            if ($urun) {
                $yol[] = ['@type' => 'ListItem', 'position' => 3, 'name' => $urun->name, 'item' => url()->current()];
            }
            $out['jsonld'][] = ['@context' => 'https://schema.org', '@type' => 'BreadcrumbList', 'itemListElement' => $yol];
        }
        if ($urun) {
            $out['type'] = 'product';
            $u = ['@context' => 'https://schema.org', '@type' => 'Product', 'name' => $urun->name,
                'description' => $out['description'], 'image' => $out['image'], 'sku' => 'HP-' . $urun->id,
                'brand' => ['@type' => 'Brand', 'name' => $marka], 'category' => $kategori?->name];
            try {
                $f = $urun->price();
                if ($f && $f->currency && (float) $f->price > 0) {
                    $u['offers'] = ['@type' => 'Offer', 'url' => url()->current(), 'price' => number_format((float) $f->price, 2, '.', ''),
                        'priceCurrency' => (string) ($f->currency->code ?? $f->currency),
                        'availability' => $urun->stock === 0 ? 'https://schema.org/OutOfStock' : 'https://schema.org/InStock',
                        'seller' => ['@type' => 'Organization', 'name' => $marka]];
                }
            } catch (Throwable) {
            }
            $out['jsonld'][] = array_filter($u, fn ($v) => $v !== null && $v !== '');
        }

        // Demo modunda site dizine eklenmez; ürün/fiyat ve iletişim verisi arama motorlarına verilmez
        if (Demo::aktif()) {
            $out['robots'] = 'noindex, nofollow';
            $out['jsonld'] = [];
            if ($ad === 'home') {
                $out['title'] = $marka . ' | Tanıtım demosu';
                $out['description'] = 'Ücretsiz ve açık kaynak Hostpanel yazılımının tanıtım demosu. Satış yapılmaz, yeni üyelik alınmaz.';
            }
        }

        return $out;
    }

    public static function kurum(): array
    {
        $o = ['@context' => 'https://schema.org', '@type' => 'Organization', 'name' => self::marka(), 'url' => route('home'),
            'logo' => self::tam(self::logoUrl())];
        $sosyal = array_values(array_filter(array_map(fn ($k) => trim((string) theme($k, '')),
            ['social_instagram', 'social_x', 'social_facebook', 'social_linkedin', 'social_youtube'])));
        if ($sosyal) {
            $o['sameAs'] = $sosyal;
        }
        $e = trim((string) theme('contact_email', ''));
        $t = trim((string) theme('contact_phone', ''));
        if ($e || $t) {
            $o['contactPoint'] = array_filter(['@type' => 'ContactPoint', 'contactType' => 'customer support',
                'email' => $e ?: null, 'telephone' => $t ?: null, 'availableLanguage' => ['Turkish']]);
        }
        if ($a = trim((string) theme('contact_address', ''))) {
            $o['address'] = ['@type' => 'PostalAddress', 'streetAddress' => self::temiz($a, 300), 'addressCountry' => 'TR'];
        }

        return $o;
    }

    public static function robots(): string
    {
        $s = "User-agent: *\nAllow: /\n";
        foreach (self::KAPALI as $y) {
            $s .= "Disallow: {$y}\n";
        }

        return $s . "\nSitemap: " . url('/sitemap.xml') . "\n";
    }

    public static function sitemap(): string
    {
        $u = [];
        $ekle = function (string $loc, $tarih = null, string $siklik = 'weekly', string $oncelik = '0.6') use (&$u) {
            $u[$loc] = [$loc, $tarih ? \Illuminate\Support\Carbon::parse($tarih)->toAtomString() : null, $siklik, $oncelik];
        };
        $ekle(route('home'), null, 'daily', '1.0');
        try {
            $kategoriler = Category::whereHas('products', fn ($q) => $q->where('hidden', false))
                ->with(['products' => fn ($q) => $q->where('hidden', false)])->get();
            foreach ($kategoriler as $k) {
                $ekle(route('category.show', ['category' => $k->slug]), $k->updated_at, 'weekly', '0.8');
                foreach ($k->products as $p) {
                    $ekle(route('products.show', ['category' => $k->slug, 'product' => $p->slug]), $p->updated_at, 'weekly', '0.7');
                }
            }
        } catch (Throwable) {
        }
        $c = \Paymenter\Extensions\Others\SiteEditor\Models\Page::class;
        if (class_exists($c) && $c::active()) {
            try {
                foreach ($c::where('kind', 'page')->where('is_published', true)->get() as $p) {
                    $ekle(route('site.page', $p->slug), $p->updated_at, 'monthly', '0.5');
                }
            } catch (Throwable) {
            }
        }
        $x = '<?xml version="1.0" encoding="UTF-8"?>' . "\n" . '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' . "\n";
        foreach ($u as [$loc, $tarih, $siklik, $oncelik]) {
            $x .= '  <url><loc>' . e($loc) . '</loc>' . ($tarih ? '<lastmod>' . $tarih . '</lastmod>' : '')
                . '<changefreq>' . $siklik . '</changefreq><priority>' . $oncelik . '</priority></url>' . "\n";
        }

        return $x . '</urlset>' . "\n";
    }
}
