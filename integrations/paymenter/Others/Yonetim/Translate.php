<?php

namespace Paymenter\Extensions\Others\Yonetim;

use Closure;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\RedirectResponse;
use Illuminate\Http\Request;
use Symfony\Component\HttpFoundation\Response;

/** Yönetim paneli yanıtlarındaki sabit İngilizce metinleri Türkçeye çevirir. */
class Translate
{
    private static ?array $dict = null;

    /** Filament'in ":label oluştur" gibi kalıplarında geçen model adları. */
    private const WORDS = [
        'Notification templates' => 'Bildirim şablonları', 'Notification template' => 'Bildirim şablonu',
        'Service cancellations' => 'Hizmet iptalleri', 'Service cancellation' => 'Hizmet iptali',
        'Config options' => 'Yapılandırma seçenekleri', 'Config option' => 'Yapılandırma seçeneği',
        'Custom properties' => 'Özel alanlar', 'Custom property' => 'Özel alan', 'Adjustment notes' => 'Düzeltme notları', 'Adjustment note' => 'Düzeltme notu',
        'Oauth clients' => 'OAuth istemcileri', 'Oauth client' => 'OAuth istemcisi', 'Api keys' => 'API anahtarları', 'Api key' => 'API anahtarı',
        'Email logs' => 'E-posta kayıtları', 'Email log' => 'E-posta kaydı', 'Debug logs' => 'Hata kayıtları', 'Debug log' => 'Hata kaydı',
        'Failed jobs' => 'Başarısız işler', 'Failed job' => 'Başarısız iş', 'Tax rates' => 'Vergi oranları', 'Tax rate' => 'Vergi oranı',
        'Invoice transactions' => 'Fatura ödemeleri', 'Invoice transaction' => 'Fatura ödemesi', 'Transactions' => 'Ödemeler', 'Transaction' => 'Ödeme',
        'Invoices' => 'Faturalar', 'Invoice' => 'Fatura', 'Orders' => 'Siparişler', 'Order' => 'Sipariş', 'Products' => 'Ürünler', 'Product' => 'Ürün',
        'Services' => 'Hizmetler', 'Service' => 'Hizmet', 'Users' => 'Kullanıcılar', 'User' => 'Kullanıcı', 'Tickets' => 'Destek talepleri', 'Ticket' => 'Destek talebi',
        'Categories' => 'Kategoriler', 'Category' => 'Kategori', 'Coupons' => 'Kuponlar', 'Coupon' => 'Kupon', 'Currencies' => 'Para birimleri', 'Currency' => 'Para birimi',
        'Servers' => 'Sunucular', 'Server' => 'Sunucu', 'Gateways' => 'Ödeme yöntemleri', 'Gateway' => 'Ödeme yöntemi', 'Roles' => 'Roller', 'Role' => 'Rol',
        'Extensions' => 'Eklentiler', 'Extension' => 'Eklenti', 'Announcements' => 'Duyurular', 'Announcement' => 'Duyuru', 'Credits' => 'Bakiye', 'Credit' => 'Bakiye',
    ];

    private static ?string $wordsRe = null;

    private static ?array $wordsMap = null;

    public function handle(Request $request, Closure $next): Response
    {
        $response = $next($request);
        $path = $request->path();
        $admin = str_starts_with($path, 'admin');
        // Livewire güncellemesi (yolu ne olursa olsun): yönetim sayfasından geldiği yönlendirenden ya da bileşen anlık görüntüsündeki yoldan anlaşılır
        $lw = $request->isMethod('post') && ($path === 'paymenter/update' || $request->hasHeader('X-Livewire'))
            && (str_contains((string) $request->headers->get('referer'), '/admin') || $this->yonetimBileseni($request));

        // /admin'e oturumsuz gelen kişi müşteri girişine değil yönetici girişine gitsin
        if ($admin && $response instanceof RedirectResponse && preg_match('#/login/?$#', $response->getTargetUrl())) {
            $response->setTargetUrl(url('/yonetim'));

            return $response;
        }
        if (!$admin && !$lw) {
            return $response;
        }
        try {
            $type = (string) $response->headers->get('Content-Type');
            if ($lw && ($response instanceof JsonResponse || str_contains($type, 'json'))) {
                $data = json_decode($response->getContent(), true);
                if (is_array($data) && isset($data['components'])) {
                    foreach ($data['components'] as &$c) {
                        if (!isset($c['effects']) || !is_array($c['effects'])) {
                            continue;
                        }
                        // html, adacık/parça (islands, partials) ve gönderilen olaylar: HTML içeren her metin çevrilir
                        array_walk_recursive($c['effects'], function (&$v, $k) {
                            if (!is_string($v) || $v === '') {
                                return;
                            }
                            if (str_contains($v, '<') && str_contains($v, '>')) {
                                $v = $this->html($v);
                            } elseif (in_array($k, ['title', 'body', 'label', 'message', 'heading', 'description'], true)) {
                                $v = $this->exact($v) ?? $v;
                            }
                        });
                    }
                    unset($c);
                    $json = json_encode($data, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE | JSON_INVALID_UTF8_SUBSTITUTE);
                    if ($json !== false) {
                        $response->setContent($json);
                    }
                }
            } elseif ($admin && str_contains($type, 'text/html')) {
                $response->setContent($this->html($response->getContent()));
            }
        } catch (\Throwable $e) {
            report($e); // çeviri hatası sayfayı bozmasın
        }

        return $response;
    }

    /** Livewire isteğindeki bileşenlerden biri yönetim sayfasına mı ait (snapshot memo.path "admin..." ile başlar)? */
    private function yonetimBileseni(Request $request): bool
    {
        foreach ((array) $request->input('components', []) as $c) {
            $snap = is_array($c) ? ($c['snapshot'] ?? null) : null;
            $snap = is_string($snap) ? json_decode($snap, true) : $snap;
            $yol = (string) ($snap['memo']['path'] ?? '');
            if ($yol === 'admin' || str_starts_with($yol, 'admin/')) {
                return true;
            }
        }

        return false;
    }

    private function dict(): array
    {
        if (self::$dict === null) {
            self::$dict = require __DIR__ . '/dict.php';
            $map = [];
            foreach (self::WORDS as $en => $tr) {
                $map[$en] = $tr;
                $map[mb_strtolower($en)] = mb_strtolower($tr);
            }
            self::$wordsMap = $map;
            $keys = array_keys($map);
            usort($keys, fn ($a, $b) => strlen($b) <=> strlen($a));
            self::$wordsRe = '/\b(' . implode('|', array_map(fn ($k) => preg_quote($k, '/'), $keys)) . ')\b/u';
        }

        return self::$dict;
    }

    private function exact(string $s): ?string
    {
        $t = trim($s);

        return $t !== '' && isset($this->dict()[$t]) ? str_replace($t, $this->dict()[$t], $s) : null;
    }

    private function html(string $html): string
    {
        $this->dict();
        // script/style bloklarına dokunma
        $parts = preg_split('#(<script\b.*?</script>|<style\b.*?</style>)#is', $html, -1, PREG_SPLIT_DELIM_CAPTURE);
        foreach ($parts as $i => &$p) {
            if ($i % 2 === 1) {
                continue;
            }
            $p = preg_replace_callback('/>([^<>]+)</u', function ($m) {
                $raw = $m[1];
                if (trim($raw) === '') {
                    return $m[0];
                }
                $text = html_entity_decode($raw, ENT_QUOTES | ENT_HTML5, 'UTF-8');
                $t = trim($text);
                if (isset(self::$dict[$t])) {
                    return '>' . str_replace(trim($raw), e(self::$dict[$t]), $raw) . '<';
                }
                // kontrol paneli kutuları: "Increased by 12.50% (last 30 days)"
                if (preg_match('/^(Increased|Decreased) by ([\d.,]+)% \(last (24 hours|7 days|30 days|365 days)\)$/', $t, $d)) {
                    $sure = ['24 hours' => '24 saatte', '7 days' => '7 günde', '30 days' => '30 günde', '365 days' => '365 günde'][$d[3]];

                    return '>' . str_replace(trim($raw), 'Son ' . $sure . ' %' . $d[2] . ($d[1] === 'Increased' ? ' artış' : ' düşüş'), $raw) . '<';
                }
                // Filament kalıpları: "Invoice oluştur", "Product düzenle" (Türkçe harf içerenler)
                if (!str_contains($raw, '=') && !str_contains($raw, '"') && preg_match('/[çğıöşüÇĞİÖŞÜ]/u', $t)) {
                    $new = preg_replace_callback(self::$wordsRe, fn ($w) => self::$wordsMap[$w[1]], $raw);
                    if ($new !== null) {
                        return '>' . $new . '<';
                    }
                }

                return $m[0];
            }, $p) ?? $p;
            $p = preg_replace_callback('/\b(placeholder|title|aria-label)="([^"]+)"/u', function ($m) {
                $t = trim(html_entity_decode($m[2], ENT_QUOTES | ENT_HTML5, 'UTF-8'));

                return isset(self::$dict[$t]) ? $m[1] . '="' . e(self::$dict[$t]) . '"' : $m[0];
            }, $p) ?? $p;
        }
        unset($p);

        return implode('', $parts);
    }
}
