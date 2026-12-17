<?php

namespace Paymenter\Extensions\Others\Ekip\Models;

use App\Models\User;
use Illuminate\Database\Eloquent\Model;

class Sohbet extends Model
{
    protected $table = 'ext_ekip_sohbetler';

    protected $guarded = ['id'];

    protected $casts = ['son_mesaj_at' => 'datetime'];

    public function uyeler()
    {
        return $this->hasMany(SohbetUye::class, 'sohbet_id');
    }

    public function kullanicilar()
    {
        return $this->belongsToMany(User::class, 'ext_ekip_sohbet_uyeleri', 'sohbet_id', 'user_id');
    }

    public function mesajlar()
    {
        return $this->hasMany(Mesaj::class, 'sohbet_id');
    }

    public function departman()
    {
        return $this->belongsTo(Departman::class, 'departman_id');
    }

    public function uyeMi(?int $uid): bool
    {
        return $uid && $this->uyeler()->where('user_id', $uid)->exists();
    }

    public function yoneticiMi(?int $uid): bool
    {
        if (!$uid) {
            return false;
        }
        if ($this->departman_id) {
            return \Paymenter\Extensions\Others\Ekip\Ekip::yetkili('admin.ekip.departmanlar', $uid)
                || $this->uyeler()->where('user_id', $uid)->where('yonetici', true)->exists();
        }

        return $this->uyeler()->where('user_id', $uid)->where('yonetici', true)->exists();
    }

    /** Görünen ad: özel sohbette karşıdaki kişinin adı. */
    public function adFor(int $uid): string
    {
        if ($this->tur === 'grup') {
            return (string) $this->ad;
        }
        $k = $this->kullanicilar->firstWhere('id', '!=', $uid);

        return $k?->name ?? 'Silinmiş kullanıcı';
    }

    public function karsiFor(int $uid): ?User
    {
        return $this->tur === 'ozel' ? $this->kullanicilar->firstWhere('id', '!=', $uid) : null;
    }

    /** İki kişi arasındaki özel sohbet (yoksa oluşturulur). */
    public static function ozel(int $a, int $b): self
    {
        $anahtar = min($a, $b) . '-' . max($a, $b);
        $s = static::firstOrCreate(['ozel_anahtar' => $anahtar], ['tur' => 'ozel', 'olusturan_id' => $a]);
        foreach ([$a, $b] as $u) {
            SohbetUye::firstOrCreate(['sohbet_id' => $s->id, 'user_id' => $u]);
        }

        return $s;
    }

    public function sistemMesaji(string $metin): Mesaj
    {
        $m = $this->mesajlar()->create(['user_id' => null, 'metin' => $metin]);
        $this->update(['son_mesaj_at' => now()]);

        return $m;
    }
}
