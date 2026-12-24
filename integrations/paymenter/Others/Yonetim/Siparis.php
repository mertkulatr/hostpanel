<?php

namespace Paymenter\Extensions\Others\Yonetim;

use App\Classes\Cart;
use App\Classes\Price;
use App\Exceptions\DisplayException;
use App\Livewire\Products\Checkout;
use App\Models\Coupon;
use Illuminate\Support\Facades\Auth;
use Illuminate\Support\Facades\RateLimiter;
use Illuminate\Validation\ValidationException;

/**
 * Sipariş (ürün yapılandırma) sayfası eklemeleri — Paymenter'ın kaynak koduna dokunmaz:
 *  - hpKupon(kod): promosyon kodunu bu ürün için dener, indirimli tutarı gösterir
 *  - hpSepet(kod, hedef): ürünü sepete ekler; kod varsa sepete uygular.
 *    hedef 'sepet' → sepete (ödeme) gider, 'devam' → kategoriye döner (alışverişe devam)
 * Livewire'ın 'call' kancasıyla Checkout bileşenine bağlanır.
 */
class Siparis
{
    public static function kaydet(): void
    {
        \Livewire\on('call', function ($component, $method, $params, $context, $returnEarly) {
            if (!$component instanceof Checkout || !in_array($method, ['hpKupon', 'hpSepet'], true) || Demo::aktif()) {
                return;
            }
            $kod = trim((string) ($params[0] ?? ''));
            if ($method === 'hpKupon') {
                $returnEarly(self::kupon($component, $kod));

                return;
            }
            self::sepet($component, $kod, ($params[1] ?? 'sepet') === 'devam' ? 'devam' : 'sepet');
            $returnEarly();
        });
    }

    /** Kuponu bu ürün ve seçili dönem için dener; sepete dokunmaz. */
    private static function kupon(Checkout $c, string $kod): array
    {
        if ($kod === '') {
            return ['ok' => false, 'mesaj' => 'Promosyon kodunu yazın.'];
        }
        $anahtar = 'apply_coupon_' . request()->ip();
        if (RateLimiter::tooManyAttempts($anahtar, 5)) {
            return ['ok' => false, 'mesaj' => __('passwords.throttled')];
        }
        RateLimiter::hit($anahtar);

        $k = Coupon::where('code', $kod)->first();
        $hata = match (true) {
            !$k => __('product.coupon_not_found'),
            $k->expires_at && $k->expires_at->copy()->endOfDay()->isPast() => __('product.coupon_expired'),
            $k->starts_at && $k->starts_at->isFuture() => __('product.coupon_not_active'),
            $k->max_uses && $k->services()->count() >= $k->max_uses => __('product.coupon_max_uses'),
            Auth::check() && $k->hasExceededMaxUsesPerUser(Auth::id()) => __('product.coupon_user_max_uses'),
            $k->products->isNotEmpty() && !$k->products->contains($c->product->id) => __('product.coupon_not_applicable'),
            default => null,
        };
        if ($hata) {
            return ['ok' => false, 'mesaj' => $hata];
        }

        $t = $c->total;
        // Kupon vergisiz tutara uygulanır (Paymenter sepetiyle aynı)
        $taban = (float) $t->price - (float) $t->tax;
        $tabanKurulum = (float) $t->setup_fee - (float) $t->setup_fee_tax;
        $ind = (float) $k->calculateDiscount($taban, 'price');
        $indKurulum = (float) $k->calculateDiscount($tabanKurulum, 'setup_fee');
        if ($ind <= 0 && $indKurulum <= 0) {
            return ['ok' => false, 'mesaj' => __('product.coupon_not_applicable')];
        }
        $yeni = new Price([
            'price' => $taban - $ind,
            'setup_fee' => $tabanKurulum - $indKurulum,
            'currency' => $t->currency,
        ], apply_exclusive_tax: true);

        return [
            'ok' => true,
            'kod' => $k->code,
            'mesaj' => 'Promosyon kodu geçerli. İndirim sepette uygulanacak.',
            'indirim' => $yeni->format($ind + $indKurulum),
            'ara' => $yeni->format($yeni->subtotal),
            'vergi' => $yeni->formatted->total_tax,
            'toplam' => (string) $yeni,
        ];
    }

    private static function sepet(Checkout $c, string $kod, string $hedef): void
    {
        try {
            $c->checkout();
        } catch (ValidationException $e) {
            $c->setErrorBag($e->validator->errors());

            return;
        }
        if (!\Livewire\store($c)->get('redirect')) {
            return; // sepete eklenmedi (ör. bu ürün sepette zaten var); bileşen bildirimi gösterdi
        }
        // tam sayfa geçişi: wire:navigate, sökülen sipariş kutusundaki Alpine ifadelerini yeniden değerlendirip hata yazıyor
        \Livewire\store($c)->set('redirectUsingNavigate', false);
        // Sepet bu istekte yeni açıldıysa çerezi henüz istekte yok: kupon başka (boş) bir sepete gitmesin
        $kuyruk = \Illuminate\Support\Facades\Cookie::queued('cart');
        if ($kuyruk && !request()->cookies->has('cart')) {
            request()->cookies->set('cart', $kuyruk->getValue());
        }
        $bildirim = null;
        if ($kod !== '' && strcasecmp((string) Cart::getOnce()->coupon?->code, $kod) !== 0) {
            try {
                Cart::applyCoupon($kod);
                $bildirim = [__('product.coupon_applied'), 'success'];
            } catch (DisplayException $e) {
                $bildirim = [$e->getMessage(), 'error'];
            }
        }
        if ($hedef === 'devam') {
            $c->notify($bildirim && $bildirim[1] === 'error' ? 'Ürün sepete eklendi; ' . $bildirim[0] : $c->product->name . ' sepete eklendi.',
                $bildirim[1] ?? 'success', true);
            $c->redirect(route('category.show', ['category' => $c->category->slug]));
        } elseif ($bildirim) {
            $c->notify($bildirim[0], $bildirim[1], true);
        }
    }
}
