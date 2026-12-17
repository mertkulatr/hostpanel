<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class Tepki extends Model
{
    protected $table = 'ext_ekip_tepkiler';

    protected $guarded = ['id'];

    public const EMOJILER = ['👍', '❤️', '😂', '😮', '😢', '🎉'];

    public function user()
    {
        return $this->belongsTo(User::class);
    }

    /** Tepkiyi ekler, değiştirir ya da (aynıysa) kaldırır; kişi başına tek tepki. */
    public static function degistir(string $tur, int $id, int $uid, string $emoji): void
    {
        if (!in_array($emoji, self::EMOJILER, true)) {
            return;
        }
        // Kişi başına tek tepki: aynısına basınca kaldırılır, farklısına basınca eskisinin yerine geçer.
        $mevcut = static::where(['hedef_tur' => $tur, 'hedef_id' => $id, 'user_id' => $uid])->get();
        $ayni = $mevcut->contains('emoji', $emoji);
        static::whereIn('id', $mevcut->pluck('id'))->delete();
        if (!$ayni) {
            static::create(['hedef_tur' => $tur, 'hedef_id' => $id, 'user_id' => $uid, 'emoji' => $emoji]);
        }
    }

    /** Görünüm için özet: [emoji => ['sayi' => n, 'ben' => bool, 'kisiler' => 'Ad, Ad']]. */
    public static function ozet($tepkiler, int $uid): array
    {
        $o = [];
        foreach ($tepkiler as $t) {
            $o[$t->emoji] ??= ['sayi' => 0, 'ben' => false, 'kisiler' => []];
            $o[$t->emoji]['sayi']++;
            $o[$t->emoji]['ben'] = $o[$t->emoji]['ben'] || $t->user_id === $uid;
            $o[$t->emoji]['kisiler'][] = $t->user?->name ?? '?';
        }
        foreach ($o as &$v) {
            $v['kisiler'] = implode(', ', $v['kisiler']);
        }

        return $o;
    }
}
