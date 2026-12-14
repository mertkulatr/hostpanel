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
        $lw = $path === 'paymenter/update' && str_contains((string) $request->headers->get('referer'), '/admin');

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
                        if (isset($c['effects']['html'])) {
                            $c['effects']['html'] = $this->html($c['effects']['html']);
                        }
                        if (isset($c['effects']['dispatches'])) {
                            array_walk_recursive($c['effects']['dispatches'], function (&$v, $k) {
                                if (is_string($v) && in_array($k, ['title', 'body', 'label'], true)) {
                                    $v = $this->exact($v) ?? $v;
                                }
                            });
                        }
                    }
                    unset($c);
                    $response->setContent(json_encode($data, JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE));
                }
            } elseif ($admin && str_contains($type, 'text/html')) {
                $response->setContent($this->html($response->getContent()));
            }
        } catch (\Throwable $e) {
            report($e); // çeviri hatası sayfayı bozmasın
        }

        return $response;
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
