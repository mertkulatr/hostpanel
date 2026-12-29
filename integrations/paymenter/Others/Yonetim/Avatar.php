<?php

namespace Paymenter\Extensions\Others\Yonetim;

/** Profil resmi: adın baş harfleri, sayfanın içinde üretilir. Çekirdeğin Gravatar'ı e-posta özetini ve ziyaretçinin IP'sini yurt dışına gönderir. */
class Avatar
{
    public static function svg(?string $ad, ?string $soyad = null): string
    {
        $harf = mb_strtoupper(strtr(mb_substr(trim((string) $ad), 0, 1) . mb_substr(trim((string) $soyad), 0, 1), ['i' => 'İ', 'ı' => 'I'])) ?: '?';
        $renk = ['#4f46e5', '#0e7490', '#15803d', '#b45309', '#be123c', '#7e22ce'][crc32($ad . ' ' . $soyad) % 6];
        $svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="' . $renk . '"/>'
            . '<text x="40" y="41" fill="#fff" font-family="sans-serif" font-size="32" font-weight="600" text-anchor="middle" dominant-baseline="central">'
            . htmlspecialchars($harf, ENT_QUOTES | ENT_XML1) . '</text></svg>';

        return 'data:image/svg+xml;base64,' . base64_encode($svg);
    }
}
