<?php

namespace Paymenter\Extensions\Others\Yasal\Models;

use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\Eloquent\Relations\HasMany;
use Paymenter\Extensions\Others\Yasal\Yasal;
use Throwable;

/**
 * Yasal metin. İçerik her değiştiğinde sürüm numarası artar ve o anki hali ext_yasal_surumler'e yazılır;
 * böylece müşterinin sepette onayladığı sürüm sonradan da gösterilebilir.
 */
class Metin extends Model
{
    protected $table = 'ext_yasal_metinler';

    protected $guarded = [];

    protected $casts = ['yayinda' => 'boolean', 'siparis_onay' => 'boolean', 'siparis_bilgi' => 'boolean', 'altbilgi' => 'boolean', 'surum' => 'integer'];

    protected static function booted(): void
    {
        static::saving(function (Metin $m) {
            // düzenleyici HTML'i yeniden biçimlendirir: yalnızca metin gerçekten değiştiyse yeni sürüm
            if ($m->exists && $m->isDirty('icerik') && self::duzMetin($m->icerik) !== self::duzMetin((string) $m->getOriginal('icerik'))) {
                $m->surum = (int) $m->getOriginal('surum') + 1;
            }
        });
        static::saved(function (Metin $m) {
            if ($m->wasRecentlyCreated || $m->wasChanged('icerik')) {
                $s = Surum::firstOrNew(['metin_id' => $m->id, 'surum' => $m->surum]);
                $s->fill(['baslik' => $m->baslik, 'icerik' => $m->icerik]);
                $s->created_at ??= now();
                $s->save();
            }
        });
    }

    /** Karşılaştırma için etiketsiz, boşlukları sadeleştirilmiş metin. */
    public static function duzMetin(string $html): string
    {
        $t = html_entity_decode(strip_tags(preg_replace('/<(br|\/p|\/li|\/h\d|\/td|\/th)\b[^>]*>/i', ' ', $html)), ENT_QUOTES | ENT_HTML5, 'UTF-8');

        return trim(preg_replace('/\s+/u', ' ', str_replace("\u{00A0}", ' ', $t)));
    }

    public function surumler(): HasMany
    {
        return $this->hasMany(Surum::class, 'metin_id')->orderByDesc('surum');
    }

    public function onaylar(): HasMany
    {
        return $this->hasMany(Onay::class, 'metin_id');
    }

    /** Firma bilgileri işlenmiş HTML. */
    public function html(): string
    {
        return Yasal::isle($this->icerik);
    }

    public function url(): string
    {
        return route('yasal.goster', $this->slug);
    }

    /** Sepette okunup onaylanması gereken yayındaki metinler. */
    public static function siparisMetinleri(): \Illuminate\Support\Collection
    {
        return once(function () {
            try {
                return self::where('yayinda', true)->where('siparis_onay', true)->orderBy('sira')->get();
            } catch (Throwable) {
                return collect();
            }
        });
    }

    /** Sepette yalnızca bilgilendirme olarak gösterilen metinler (ör. KVKK aydınlatma metni): kabul istenmez. */
    public static function bilgiMetinleri(): \Illuminate\Support\Collection
    {
        return once(function () {
            try {
                return self::where('yayinda', true)->where('siparis_bilgi', true)->where('siparis_onay', false)->orderBy('sira')->get();
            } catch (Throwable) {
                return collect();
            }
        });
    }

    public static function yayinda(?string $alan = null): \Illuminate\Support\Collection
    {
        try {
            return self::where('yayinda', true)->when($alan, fn ($q) => $q->where($alan, true))->orderBy('sira')->get(['id', 'baslik', 'slug', 'ozet', 'surum', 'updated_at']);
        } catch (Throwable) {
            return collect();
        }
    }
}
